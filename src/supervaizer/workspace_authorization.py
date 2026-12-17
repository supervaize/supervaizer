# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Stateless Studio-signed workspace authorization for Supervaizer v2."""

from __future__ import annotations

import asyncio
import base64
import binascii
import itertools
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, TypeAlias

import httpx
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from pydantic import Field, ValidationError, field_validator

from .common import is_local_mode, log
from .contracts import (
    ContractModel,
    VerifiedWorkspaceContext,
    WorkspaceAuthorizationSettings,
    WorkspaceContext,
)

WORKSPACE_AUTHORIZATION_HEADER = "X-Supervaize-Workspace-Authorization"
WORKSPACE_AUTHORIZATION_ALGORITHM = "EdDSA"
JWKS_KEY_CACHE_MAX_SIZE = 16
# A cached JWKS key is fetched again after this age, so a key that Studio removes
# stops working without a restart. Tokens live 5 to 15 minutes.
JWKS_KEY_MAX_AGE_SECONDS = 300.0
# While the fetch fails or its answer cannot be read, the old key serves this
# much longer. Then it is refused.
JWKS_KEY_STALE_GRACE_SECONDS = 900.0
# While the old key can serve, a fetch after a failed one waits this long. It is
# also the minimum time between fetches for unknown key ids.
JWKS_RETRY_SECONDS = 30.0
LOCAL_MODE_WORKSPACE_GRANT_ID = "local-mode"

WorkspaceAuthorizationPublicKey: TypeAlias = ed25519.Ed25519PublicKey
_JwksKeyCacheKey: TypeAlias = tuple[str, str]
_JWKS_KEY_CACHE_LOCK = threading.Lock()
_clock = time.monotonic
# Answers can arrive out of order. This number gives the order of the fetches.
_JWKS_FETCH_ORDER = itertools.count(1)


@dataclass
class _CachedKey:
    public_key: WorkspaceAuthorizationPublicKey
    fetched_at: float  # the start of the fetch, not the time of the answer
    fetch_order: int
    retry_at: float = 0.0  # while the key can serve, no fetch before this time
    refusal_log_at: float = 0.0  # no log line for a refusal before this time


_JWKS_KEY_CACHE: OrderedDict[_JwksKeyCacheKey, _CachedKey] = OrderedDict()
# Per JWKS URL, the time and the key ids of the last answer that did not have the
# asked id. It can only refuse: a key always comes from a new fetch.
_JWKS_UNKNOWN_ID: dict[str, tuple[float, tuple[Any, ...]]] = {}
# Per JWKS URL, the order of the latest fetch whose answer did not have the asked
# id. An answer from an earlier fetch is not stored: it can hold a removed key.
_JWKS_LAST_REMOVAL: dict[str, int] = {}


class WorkspaceAuthorizationError(ValueError):
    """Raised when a workspace authorization token cannot authorize a request."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class WorkspaceAuthorizationClaims(ContractModel):
    iss: str
    aud: str | list[str]
    sub: str | None = None
    grant_id: str
    workspace_id: str
    workspace_slug: str | None = None
    agent_id: str
    agent_slug: str
    server_id: str
    scopes: list[str] = Field(default_factory=list)
    agent_workspace_ref: str | None = None
    iat: int | None = None
    exp: int
    jti: str | None = None

    @field_validator("scopes")
    @classmethod
    def scopes_must_not_be_empty(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("workspace authorization token must include scopes")
        return value


def workspace_authorization_enabled(server: Any) -> bool:
    settings = get_workspace_authorization_settings(server)
    return settings.enabled


def get_workspace_authorization_settings(
    server: Any,
) -> WorkspaceAuthorizationSettings:
    value = getattr(server, "workspace_authorization", None)
    if isinstance(value, WorkspaceAuthorizationSettings):
        return value
    if value is None:
        return WorkspaceAuthorizationSettings()
    return WorkspaceAuthorizationSettings.model_validate(value)


def validate_workspace_authorization_settings(
    settings: WorkspaceAuthorizationSettings,
) -> None:
    if not settings.enabled:
        return
    if not settings.issuer:
        raise ValueError(
            "Workspace authorization is enabled but issuer is not configured"
        )
    if not settings.public_key_pem and not settings.jwks_url:
        raise ValueError(
            "Workspace authorization is enabled but no public_key_pem or jwks_url "
            "is configured"
        )


def local_mode_workspace_authorization_bypassed(server: Any) -> bool:
    """True when A2A dispatch skips workspace tokens for local testing.

    All three conditions are required: ``SUPERVAIZER_LOCAL_MODE=true``, no
    Studio ``supervisor_account``, and no workspace authorization settings.
    Any trust setting counts as configured even when ``enabled`` is false, so a
    forgotten ``SUPERVAIZER_WORKSPACE_AUTH_REQUIRED`` fails closed instead of
    bypassing. A Studio account always takes the production path. Evaluated
    per request, like the loopback check in ``access.tailscale``.
    """
    settings = get_workspace_authorization_settings(server)
    configured = settings.enabled or any((
        settings.issuer,
        settings.audience,
        settings.public_key_pem,
        settings.jwks_url,
    ))
    return (
        is_local_mode()
        and getattr(server, "supervisor_account", None) is None
        and not configured
    )


def build_local_mode_workspace_context(
    *,
    server: Any,
    required_scopes: Iterable[str],
    request_workspace: WorkspaceContext,
    agent_slug: str,
) -> VerifiedWorkspaceContext:
    """Return an unverified workspace context labelled with the local-mode grant.

    Nothing here comes from Studio: the workspace is whatever the caller sent,
    and the scopes are exactly the ones this request needs. Handlers can detect
    it with ``grant_id == LOCAL_MODE_WORKSPACE_GRANT_ID``.
    """
    agent = _get_agent_by_slug(server, agent_slug)
    return VerifiedWorkspaceContext(
        grant_id=LOCAL_MODE_WORKSPACE_GRANT_ID,
        workspace_id=request_workspace.id,
        workspace_slug=request_workspace.slug,
        agent_id=str(agent.id),
        agent_slug=agent_slug,
        server_id=_server_id(server),
        scopes=list(required_scopes),
    )


def extract_workspace_authorization_token(headers: Mapping[str, str]) -> str | None:
    raw_value = _get_header(headers, WORKSPACE_AUTHORIZATION_HEADER)
    if raw_value is None:
        return None
    value = raw_value.strip()
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    return value or None


def verify_workspace_authorization_for_request(
    *,
    server: Any,
    token: str | None,
    required_scopes: Iterable[str],
    request_workspace: WorkspaceContext,
    agent_slug: str,
    require_configured: bool = True,
) -> VerifiedWorkspaceContext | None:
    settings = get_workspace_authorization_settings(server)
    if not settings.enabled:
        if require_configured:
            raise WorkspaceAuthorizationError(
                "workspace_authorization_not_configured",
                "Workspace authorization is required but is not configured for this Supervaizer server",
            )
        return None
    validate_workspace_authorization_settings(settings)
    if not token:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_missing",
            f"Missing {WORKSPACE_AUTHORIZATION_HEADER} header",
        )

    claims = _verify_signed_token(
        token=token,
        settings=settings,
        expected_audience=settings.audience
        or f"supervaizer-server:{_server_id(server)}",
    )
    _validate_claims_against_request(
        claims=claims,
        server=server,
        agent_slug=agent_slug,
        request_workspace=request_workspace,
        required_scopes=list(required_scopes),
        leeway_seconds=settings.leeway_seconds,
        expected_server_id=_expected_server_id(server, settings),
    )
    return VerifiedWorkspaceContext(
        grant_id=claims.grant_id,
        workspace_id=claims.workspace_id,
        workspace_slug=claims.workspace_slug,
        agent_id=claims.agent_id,
        agent_slug=claims.agent_slug,
        server_id=claims.server_id,
        scopes=claims.scopes,
        agent_workspace_ref=claims.agent_workspace_ref,
    )


async def verify_workspace_authorization_for_request_async(
    *,
    server: Any,
    token: str | None,
    required_scopes: Iterable[str],
    request_workspace: WorkspaceContext,
    agent_slug: str,
    require_configured: bool = True,
) -> VerifiedWorkspaceContext | None:
    return await asyncio.to_thread(
        verify_workspace_authorization_for_request,
        server=server,
        token=token,
        required_scopes=required_scopes,
        request_workspace=request_workspace,
        agent_slug=agent_slug,
        require_configured=require_configured,
    )


def _verify_signed_token(
    *,
    token: str,
    settings: WorkspaceAuthorizationSettings,
    expected_audience: str,
) -> WorkspaceAuthorizationClaims:
    header, payload, signature, signed_data = _split_jwt(token)
    algorithm = header.get("alg")
    if algorithm != WORKSPACE_AUTHORIZATION_ALGORITHM:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_unsupported_alg",
            "Workspace authorization token must be signed with EdDSA",
        )

    public_key = _load_public_key(
        header=header,
        settings=settings,
    )
    try:
        _verify_signature(
            public_key=public_key,
            signature=signature,
            signed_data=signed_data,
        )
    except InvalidSignature as exc:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_bad_signature",
            "Workspace authorization token signature is invalid",
        ) from exc

    try:
        claims = WorkspaceAuthorizationClaims.model_validate(payload)
    except ValidationError as exc:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_invalid_claims",
            f"Workspace authorization token claims are invalid: {exc.errors()}",
        ) from exc

    if claims.iss != settings.issuer:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_wrong_issuer",
            "Workspace authorization token issuer does not match this server "
            "configuration",
        )
    if not _audience_matches(claims.aud, expected_audience):
        raise WorkspaceAuthorizationError(
            "workspace_authorization_wrong_audience",
            "Workspace authorization token audience does not match this server",
        )
    return claims


def _validate_claims_against_request(
    *,
    claims: WorkspaceAuthorizationClaims,
    server: Any,
    agent_slug: str,
    request_workspace: WorkspaceContext,
    required_scopes: list[str],
    leeway_seconds: int,
    expected_server_id: str,
) -> None:
    now = int(time.time())
    _validate_claim_times(claims, leeway_seconds, now)
    _validate_claim_server_id(claims, expected_server_id)
    agent = _get_agent_by_slug(server, agent_slug)
    _validate_claim_agent(claims, agent_slug, agent)
    _validate_claim_workspace(claims, request_workspace)
    _validate_claim_scopes(claims, required_scopes)


def _validate_claim_times(
    claims: WorkspaceAuthorizationClaims,
    leeway_seconds: int,
    now: int,
) -> None:
    if claims.exp + leeway_seconds <= now:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_expired",
            "Workspace authorization token is expired",
        )
    if claims.iat is not None and claims.iat - leeway_seconds > now:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_not_yet_valid",
            "Workspace authorization token was issued in the future",
        )


def _validate_claim_server_id(
    claims: WorkspaceAuthorizationClaims,
    expected_server_id: str,
) -> None:
    if claims.server_id != expected_server_id:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_wrong_server",
            "Workspace authorization token server_id does not match this server",
        )


def _validate_claim_agent(
    claims: WorkspaceAuthorizationClaims,
    agent_slug: str,
    agent: Any,
) -> None:
    if claims.agent_slug != agent_slug:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_wrong_agent",
            "Workspace authorization token agent_slug does not match the request",
        )
    if claims.agent_id != _expected_agent_id(agent):
        raise WorkspaceAuthorizationError(
            "workspace_authorization_wrong_agent",
            "Workspace authorization token agent_id does not match the request",
        )


def _validate_claim_workspace(
    claims: WorkspaceAuthorizationClaims,
    request_workspace: WorkspaceContext,
) -> None:
    if claims.workspace_id != request_workspace.id:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_wrong_workspace",
            "Workspace authorization token workspace_id does not match the request",
        )
    if (
        request_workspace.slug
        and claims.workspace_slug
        and claims.workspace_slug != request_workspace.slug
    ):
        raise WorkspaceAuthorizationError(
            "workspace_authorization_wrong_workspace",
            "Workspace authorization token workspace_slug does not match the request",
        )


def _validate_claim_scopes(
    claims: WorkspaceAuthorizationClaims,
    required_scopes: list[str],
) -> None:
    missing_scopes = [
        scope for scope in required_scopes if scope not in set(claims.scopes)
    ]
    if missing_scopes:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_missing_scope",
            f"Workspace authorization token is missing scope(s): "
            f"{', '.join(missing_scopes)}",
        )


def _expected_server_id(server: Any, settings: WorkspaceAuthorizationSettings) -> str:
    audience_prefix = "supervaizer-server:"
    if settings.audience and settings.audience.startswith(audience_prefix):
        return settings.audience[len(audience_prefix) :]
    return _server_id(server)


def _server_id(server: Any) -> str:
    server_id = server.server_id
    if server_id is None:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_server_id_missing",
            "Workspace authorization needs a server_id: pass server_id= to "
            "Controller, or set the audience to 'supervaizer-server:<server_id>'",
        )
    return str(server_id)


def _expected_agent_id(agent: Any) -> str:
    server_agent_id = getattr(agent, "server_agent_id", None)
    if not server_agent_id:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_agent_not_registered",
            "Workspace authorization requires the Studio agent id from registration, "
            "but this agent has not been linked to Studio",
        )
    return str(server_agent_id)


def _get_agent_by_slug(server: Any, agent_slug: str) -> Any:
    for agent in server.agents:
        if agent.slug == agent_slug:
            return agent
    raise WorkspaceAuthorizationError(
        "workspace_authorization_unknown_agent",
        f"Unknown agent_slug for workspace authorization: {agent_slug}",
    )


def _split_jwt(
    token: str,
) -> tuple[dict[str, Any], dict[str, Any], bytes, bytes]:
    parts = token.split(".")
    if len(parts) != 3:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_malformed",
            "Workspace authorization token must be a compact JWT",
        )
    encoded_header, encoded_payload, encoded_signature = parts
    try:
        header = json.loads(_base64url_decode(encoded_header))
        payload = json.loads(_base64url_decode(encoded_payload))
        signature = _base64url_decode(encoded_signature)
    except (binascii.Error, json.JSONDecodeError, ValueError) as exc:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_malformed",
            "Workspace authorization token is malformed",
        ) from exc
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise WorkspaceAuthorizationError(
            "workspace_authorization_malformed",
            "Workspace authorization token header and claims must be JSON objects",
        )
    return (
        header,
        payload,
        signature,
        f"{encoded_header}.{encoded_payload}".encode("ascii"),
    )


def _load_public_key(
    *,
    header: dict[str, Any],
    settings: WorkspaceAuthorizationSettings,
) -> WorkspaceAuthorizationPublicKey:
    if settings.public_key_pem:
        return _load_public_key_pem(settings.public_key_pem)
    if settings.jwks_url:
        return _load_public_key_from_jwks(
            header=header,
            jwks_url=settings.jwks_url,
        )
    raise WorkspaceAuthorizationError(
        "workspace_authorization_not_configured",
        "Workspace authorization public key is not configured",
    )


def _load_public_key_pem(public_key_pem: str) -> WorkspaceAuthorizationPublicKey:
    try:
        key = serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_invalid_key",
            "Workspace authorization EdDSA public key could not be loaded",
        ) from exc
    if not isinstance(key, ed25519.Ed25519PublicKey):
        raise WorkspaceAuthorizationError(
            "workspace_authorization_invalid_key",
            "Workspace authorization EdDSA public key must be an Ed25519 public key",
        )
    return key


def _verify_signature(
    *,
    public_key: WorkspaceAuthorizationPublicKey,
    signature: bytes,
    signed_data: bytes,
) -> None:
    public_key.verify(signature, signed_data)


def _load_public_key_from_jwks(
    *, header: dict[str, Any], jwks_url: str
) -> WorkspaceAuthorizationPublicKey:
    key_id = header.get("kid")
    if not isinstance(key_id, str) or not key_id:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_missing_kid",
            "Workspace authorization token header must include kid for JWKS",
        )
    cached = _get_cached_jwks_key(jwks_url, key_id)
    if cached is not None:
        now = _clock()
        if now - cached.fetched_at < JWKS_KEY_MAX_AGE_SECONDS:
            return cached.public_key
        if not _claim_fetch(cached, now):
            return cached.public_key
    elif _refused_by_last_answer(jwks_url, key_id):
        raise _unknown_key_id()
    order, started_at = next(_JWKS_FETCH_ORDER), _clock()
    try:
        jwks = _fetch_jwks(jwks_url)
        found = _find_jwks_key(jwks, key_id)
    except WorkspaceAuthorizationError:
        # No answer, or one that cannot be read: it says nothing about the key.
        if cached is None:
            raise
        now = _clock()
        cached.retry_at = now + JWKS_RETRY_SECONDS
        _log_failed_refresh(cached, now)
        return _stale_jwks_key(cached, now)
    if found is None:
        if cached is None:
            ids = tuple(key.get("kid") for key in jwks["keys"])
            _JWKS_UNKNOWN_ID[jwks_url] = (_clock(), ids)
        _drop_jwks_key(jwks_url, key_id, order)
        raise _unknown_key_id()
    _cache_jwks_key(jwks_url, key_id, found, fetched_at=started_at, order=order)
    return found


def _refused_by_last_answer(jwks_url: str, key_id: str) -> bool:
    """Say whether a recent answer lets this unknown id be refused with no fetch."""
    last = _JWKS_UNKNOWN_ID.get(jwks_url)
    if last is None or _clock() - last[0] >= JWKS_RETRY_SECONDS:
        return False
    return key_id not in last[1]


def _unknown_key_id() -> WorkspaceAuthorizationError:
    return WorkspaceAuthorizationError(
        "workspace_authorization_unknown_kid",
        "Workspace authorization JWKS has no key matching token kid",
    )


def _claim_fetch(cached: _CachedKey, now: float) -> bool:
    """Say whether this request fetches an aged key.

    While the old key can serve, one request fetches and the others use it, and a
    failed fetch is not tried again at once. Past that, each request asks Studio.
    """
    limit = JWKS_KEY_MAX_AGE_SECONDS + JWKS_KEY_STALE_GRACE_SECONDS
    with _JWKS_KEY_CACHE_LOCK:
        if now < cached.retry_at and now - cached.fetched_at < limit:
            return False
        cached.retry_at = now + JWKS_RETRY_SECONDS
        return True


def _log_failed_refresh(cached: _CachedKey, now: float) -> None:
    """Log a failed refresh. Once requests are refused, at most one line in 30 s."""
    age = now - cached.fetched_at
    limit = JWKS_KEY_MAX_AGE_SECONDS + JWKS_KEY_STALE_GRACE_SECONDS
    if age < limit:
        log.warning(
            "[Workspace authorization] JWKS fetch failed. The cached key is {} "
            "seconds old. Requests are refused when it is {} seconds old.",
            int(age),
            int(limit),
        )
        return
    with _JWKS_KEY_CACHE_LOCK:
        if now < cached.refusal_log_at:
            return
        cached.refusal_log_at = now + JWKS_RETRY_SECONDS
    log.warning(
        "[Workspace authorization] Requests are refused: the JWKS fetch fails and "
        "the cached key is {} seconds old. The limit is {} seconds.",
        int(age),
        int(limit),
    )


def _stale_jwks_key(cached: _CachedKey, now: float) -> WorkspaceAuthorizationPublicKey:
    """Return a key past its max age, only inside the grace time."""
    limit = JWKS_KEY_MAX_AGE_SECONDS + JWKS_KEY_STALE_GRACE_SECONDS
    if now - cached.fetched_at >= limit:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_jwks_unavailable",
            "Workspace authorization JWKS could not be loaded, and the cached "
            "key is too old to use",
        )
    return cached.public_key


def _fetch_jwks(jwks_url: str) -> Any:
    try:
        response = httpx.get(jwks_url, timeout=5)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_jwks_unavailable",
            "Workspace authorization JWKS could not be loaded",
        ) from exc


def _find_jwks_key(jwks: Any, key_id: str) -> WorkspaceAuthorizationPublicKey | None:
    if not isinstance(jwks, dict):
        raise WorkspaceAuthorizationError(
            "workspace_authorization_invalid_jwks",
            "Workspace authorization JWKS payload must be a JSON object",
        )
    keys = jwks.get("keys")
    if not isinstance(keys, list):
        raise WorkspaceAuthorizationError(
            "workspace_authorization_invalid_jwks",
            "Workspace authorization JWKS payload has no keys list",
        )
    for key_data in keys:
        if not isinstance(key_data, dict):
            raise WorkspaceAuthorizationError(
                "workspace_authorization_invalid_jwks",
                "Workspace authorization JWKS keys must be JSON objects",
            )
        if key_data.get("kid") == key_id:
            return _ed25519_public_key_from_jwk(key_data)
    return None


def _ed25519_public_key_from_jwk(jwk: dict[str, Any]) -> ed25519.Ed25519PublicKey:
    if jwk.get("kty") != "OKP" or jwk.get("crv") != "Ed25519":
        raise WorkspaceAuthorizationError(
            "workspace_authorization_invalid_jwk",
            "Workspace authorization EdDSA JWK must be OKP/Ed25519",
        )
    key_material = jwk.get("x")
    if not isinstance(key_material, str) or not key_material:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_invalid_jwk",
            "Workspace authorization Ed25519 JWK must include x",
        )
    try:
        public_bytes = _base64url_decode(key_material)
        if len(public_bytes) != 32:
            raise ValueError("Ed25519 public key material must be 32 bytes")
        return ed25519.Ed25519PublicKey.from_public_bytes(public_bytes)
    except (binascii.Error, TypeError, ValueError) as exc:
        raise WorkspaceAuthorizationError(
            "workspace_authorization_invalid_jwk",
            "Workspace authorization Ed25519 JWK x is invalid",
        ) from exc


def _get_cached_jwks_key(jwks_url: str, key_id: str) -> _CachedKey | None:
    cache_key = (jwks_url, key_id)
    with _JWKS_KEY_CACHE_LOCK:
        cached = _JWKS_KEY_CACHE.get(cache_key)
        if cached is None:
            return None
        _JWKS_KEY_CACHE.move_to_end(cache_key)
        return cached


def _cache_jwks_key(
    jwks_url: str,
    key_id: str,
    public_key: WorkspaceAuthorizationPublicKey,
    *,
    fetched_at: float,
    order: int,
) -> None:
    """Store a key, unless a later fetch removed or replaced it."""
    cache_key = (jwks_url, key_id)
    with _JWKS_KEY_CACHE_LOCK:
        held = _JWKS_KEY_CACHE.get(cache_key)
        if order < _JWKS_LAST_REMOVAL.get(jwks_url, 0):
            return
        if held is not None and order < held.fetch_order:
            return
        _JWKS_KEY_CACHE[cache_key] = _CachedKey(public_key, fetched_at, order)
        _JWKS_KEY_CACHE.move_to_end(cache_key)
        while len(_JWKS_KEY_CACHE) > JWKS_KEY_CACHE_MAX_SIZE:
            _JWKS_KEY_CACHE.popitem(last=False)


def _drop_jwks_key(jwks_url: str, key_id: str, order: int) -> None:
    """Remove a key, unless the answer of a later fetch holds it."""
    with _JWKS_KEY_CACHE_LOCK:
        held = _JWKS_KEY_CACHE.get((jwks_url, key_id))
        if held is not None and order < held.fetch_order:
            return
        _JWKS_KEY_CACHE.pop((jwks_url, key_id), None)
        last = _JWKS_LAST_REMOVAL.get(jwks_url, 0)
        _JWKS_LAST_REMOVAL[jwks_url] = max(order, last)


def _audience_matches(audience: str | list[str], expected: str) -> bool:
    if isinstance(audience, str):
        return audience == expected
    return expected in audience


def _base64url_decode(value: str) -> bytes:
    padding_length = (-len(value)) % 4
    return base64.b64decode(
        value + ("=" * padding_length),
        altchars=b"-_",
        validate=True,
    )


def _get_header(headers: Mapping[str, str], name: str) -> str | None:
    lower_name = name.lower()
    for key, value in headers.items():
        if key.lower() == lower_name:
            return value
    return None
