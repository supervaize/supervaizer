# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import base64
from collections import OrderedDict

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519

import supervaizer.workspace_authorization as authorization


@pytest.mark.parametrize(
    ("expiry", "issued_at", "error_code"),
    [
        (94, None, "workspace_authorization_expired"),
        (95, None, "workspace_authorization_expired"),
        (96, None, None),
        (200, 104, None),
        (200, 105, None),
        (200, 106, "workspace_authorization_not_yet_valid"),
    ],
)
def test_token_time_boundaries_allow_configured_leeway(
    expiry: int, issued_at: int | None, error_code: str | None
) -> None:
    claims = authorization.WorkspaceAuthorizationClaims(
        iss="studio",
        aud="server",
        grant_id="grant-1",
        workspace_id="workspace-1",
        agent_id="agent-1",
        agent_slug="agent",
        server_id="server-1",
        scopes=["read"],
        iat=issued_at,
        exp=expiry,
    )

    if error_code is None:
        authorization._validate_claim_times(claims, leeway_seconds=5, now=100)
    else:
        with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
            authorization._validate_claim_times(claims, leeway_seconds=5, now=100)
        assert raised.value.code == error_code


def test_expired_token_reports_the_reason() -> None:
    claims = authorization.WorkspaceAuthorizationClaims(
        iss="studio",
        aud="server",
        grant_id="grant-1",
        workspace_id="workspace-1",
        agent_id="agent-1",
        agent_slug="agent",
        server_id="server-1",
        scopes=["read"],
        exp=94,
    )

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._validate_claim_times(claims, leeway_seconds=5, now=100)

    assert str(raised.value) == "Workspace authorization token is expired"


def test_future_issued_token_reports_the_reason() -> None:
    claims = authorization.WorkspaceAuthorizationClaims(
        iss="studio",
        aud="server",
        grant_id="grant-1",
        workspace_id="workspace-1",
        agent_id="agent-1",
        agent_slug="agent",
        server_id="server-1",
        scopes=["read"],
        iat=106,
        exp=200,
    )

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._validate_claim_times(claims, leeway_seconds=5, now=100)

    assert raised.value.code == "workspace_authorization_not_yet_valid"
    assert str(raised.value) == "Workspace authorization token was issued in the future"


def test_load_public_key_reports_missing_configuration() -> None:
    settings = authorization.WorkspaceAuthorizationSettings()

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._load_public_key(header={}, settings=settings)

    assert raised.value.code == "workspace_authorization_not_configured"
    assert str(raised.value) == "Workspace authorization public key is not configured"


def test_jwks_cache_evicts_the_least_recently_used_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache: OrderedDict[tuple[str, str], authorization._CachedKey] = OrderedDict()
    monkeypatch.setattr(authorization, "_JWKS_KEY_CACHE", cache)
    monkeypatch.setattr(authorization, "JWKS_KEY_CACHE_MAX_SIZE", 2)
    url = "https://studio.example.test/jwks"
    first = ed25519.Ed25519PrivateKey.generate().public_key()
    second = ed25519.Ed25519PrivateKey.generate().public_key()
    third = ed25519.Ed25519PrivateKey.generate().public_key()

    authorization._cache_jwks_key(url, "first", first, fetched_at=0.0, order=0)
    authorization._cache_jwks_key(url, "second", second, fetched_at=0.0, order=0)

    def cached(key_id: str) -> object:
        entry = authorization._get_cached_jwks_key(url, key_id)
        return None if entry is None else entry.public_key

    assert cached("first") is first
    authorization._cache_jwks_key(url, "third", third, fetched_at=0.0, order=0)

    assert len(cache) == 2
    assert cached("second") is None
    assert cached("first") is first
    assert cached("third") is third


@pytest.mark.parametrize("key_material", [None, "", 42])
def test_ed25519_jwk_rejects_missing_or_non_string_key_material(
    key_material: object,
) -> None:
    jwk = {"kty": "OKP", "crv": "Ed25519", "x": key_material}

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._ed25519_public_key_from_jwk(jwk)

    assert raised.value.code == "workspace_authorization_invalid_jwk"
    assert str(raised.value) == "Workspace authorization Ed25519 JWK must include x"


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({}, "workspace_authorization_invalid_jwks"),
        ({"keys": []}, "workspace_authorization_unknown_kid"),
    ],
)
def test_jwks_without_matching_keys_reports_unknown_key(
    monkeypatch: pytest.MonkeyPatch, payload: dict[str, object], code: str
) -> None:
    class Response:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, object]:
            return payload

    monkeypatch.setattr(authorization.httpx, "get", lambda *args, **kwargs: Response())

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_from_jwks(
            header={"kid": "unknown"}, jwks_url="https://empty.example.test/jwks"
        )

    assert raised.value.code == code


@pytest.mark.parametrize("key_type,curve", [("RSA", "Ed25519"), ("OKP", "X25519")])
def test_ed25519_jwk_reports_invalid_key_type_or_curve(
    key_type: str, curve: str
) -> None:
    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._ed25519_public_key_from_jwk({"kty": key_type, "crv": curve})

    assert raised.value.code == "workspace_authorization_invalid_jwk"
    assert str(raised.value) == "Workspace authorization EdDSA JWK must be OKP/Ed25519"


def test_ed25519_jwk_reports_invalid_encoded_key() -> None:
    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._ed25519_public_key_from_jwk({
            "kty": "OKP",
            "crv": "Ed25519",
            "x": "YQ",
        })

    assert raised.value.code == "workspace_authorization_invalid_jwk"
    assert str(raised.value) == "Workspace authorization Ed25519 JWK x is invalid"


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ([], "Workspace authorization JWKS payload must be a JSON object"),
        ({"keys": None}, "Workspace authorization JWKS payload has no keys list"),
        ({"keys": [None]}, "Workspace authorization JWKS keys must be JSON objects"),
    ],
)
def test_jwks_invalid_payload_explains_configuration_error(
    monkeypatch: pytest.MonkeyPatch, payload: object, message: str
) -> None:
    class Response:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> object:
            return payload

    monkeypatch.setattr(authorization.httpx, "get", lambda *args, **kwargs: Response())

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_from_jwks(
            header={"kid": "missing"}, jwks_url="https://invalid.example.test/jwks"
        )

    assert raised.value.code == "workspace_authorization_invalid_jwks"
    assert str(raised.value) == message


@pytest.mark.parametrize("key_id", [None, ""])
def test_jwks_requires_a_key_id(key_id: str | None) -> None:
    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_from_jwks(
            header={"kid": key_id}, jwks_url="https://studio.example.test/jwks"
        )

    assert raised.value.code == "workspace_authorization_missing_kid"
    assert str(raised.value) == (
        "Workspace authorization token header must include kid for JWKS"
    )


def test_jwks_fetch_failure_explains_the_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_fetch(*args: object, **kwargs: object) -> None:
        raise ValueError("invalid response")

    monkeypatch.setattr(authorization.httpx, "get", fail_fetch)
    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_from_jwks(
            header={"kid": "missing"}, jwks_url="https://unavailable.example.test/jwks"
        )

    assert raised.value.code == "workspace_authorization_jwks_unavailable"
    assert str(raised.value) == "Workspace authorization JWKS could not be loaded"


def test_jwks_unknown_key_explains_the_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, object]:
            return {"keys": []}

    monkeypatch.setattr(authorization.httpx, "get", lambda *args, **kwargs: Response())
    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_from_jwks(
            header={"kid": "missing"}, jwks_url="https://empty.example.test/jwks"
        )

    assert raised.value.code == "workspace_authorization_unknown_kid"
    assert (
        str(raised.value)
        == "Workspace authorization JWKS has no key matching token kid"
    )


def test_invalid_pem_explains_the_key_loading_error() -> None:
    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_pem("not a public key")

    assert raised.value.code == "workspace_authorization_invalid_key"
    assert str(raised.value) == (
        "Workspace authorization EdDSA public key could not be loaded"
    )


def test_wrong_pem_key_type_explains_the_required_key() -> None:
    key = x25519.X25519PrivateKey.generate().public_key()
    pem = key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_pem(pem)

    assert raised.value.code == "workspace_authorization_invalid_key"
    assert str(raised.value) == (
        "Workspace authorization EdDSA public key must be an Ed25519 public key"
    )


def test_jwks_selects_and_caches_matching_public_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(authorization, "_JWKS_KEY_CACHE", OrderedDict())
    private_key = ed25519.Ed25519PrivateKey.generate()
    public_bytes = private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    encoded = base64.urlsafe_b64encode(public_bytes).rstrip(b"=").decode("ascii")
    url = "https://keys.example.test/jwks"
    calls: list[tuple[str, int]] = []

    class Response:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, object]:
            return {
                "keys": [
                    {"kid": "other", "kty": "RSA"},
                    {"kid": "wanted", "kty": "OKP", "crv": "Ed25519", "x": encoded},
                ]
            }

    def fetch(request_url: str, *, timeout: int) -> Response:
        calls.append((request_url, timeout))
        return Response()

    monkeypatch.setattr(authorization.httpx, "get", fetch)
    first = authorization._load_public_key_from_jwks(
        header={"kid": "wanted"}, jwks_url=url
    )
    second = authorization._load_public_key_from_jwks(
        header={"kid": "wanted"}, jwks_url=url
    )

    first.verify(private_key.sign(b"signed payload"), b"signed payload")
    assert second is first
    assert calls == [(url, 5)]
