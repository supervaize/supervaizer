# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import base64
import json
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

import supervaizer.workspace_authorization as authorization
from supervaizer.workspace_authorization import (
    WorkspaceAuthorizationError,
    _expected_agent_id,
)


@pytest.mark.parametrize(
    ("token", "message"),
    [
        ("a.b", "Workspace authorization token must be a compact JWT"),
        ("a.b.c.d", "Workspace authorization token must be a compact JWT"),
        ("e30.bm90LWpzb24.c2ln", "Workspace authorization token is malformed"),
        (
            "W10.e30.c2ln",
            "Workspace authorization token header and claims must be JSON objects",
        ),
        (
            "e30.W10.c2ln",
            "Workspace authorization token header and claims must be JSON objects",
        ),
    ],
)
def test_signed_token_rejects_malformed_structure(token: str, message: str) -> None:
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        authorization._verify_signed_token(
            token=token,
            settings=authorization.WorkspaceAuthorizationSettings(),
            expected_audience="server",
        )

    assert raised.value.code == "workspace_authorization_malformed"
    assert str(raised.value) == message


@pytest.mark.parametrize(
    "agent", [SimpleNamespace(), SimpleNamespace(server_agent_id=None)]
)
def test_unregistered_agent_reports_authorization_error(agent: SimpleNamespace) -> None:
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        _expected_agent_id(agent)

    assert raised.value.code == "workspace_authorization_agent_not_registered"


def test_registered_agent_uses_its_server_identifier() -> None:
    agent = SimpleNamespace(server_agent_id="server-agent-1")

    assert _expected_agent_id(agent) == "server-agent-1"


def test_unregistered_agent_error_explains_missing_studio_link() -> None:
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        _expected_agent_id(SimpleNamespace(server_agent_id=None))

    assert str(raised.value) == (
        "Workspace authorization requires the Studio agent id from registration, "
        "but this agent has not been linked to Studio"
    )


def test_missing_scopes_error_lists_each_missing_scope_in_request_order() -> None:
    claims = authorization.WorkspaceAuthorizationClaims(
        iss="issuer",
        aud="audience",
        grant_id="grant",
        workspace_id="workspace",
        agent_id="agent-id",
        agent_slug="agent",
        server_id="server",
        scopes=["read"],
        exp=2000000000,
    )

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._validate_claim_scopes(claims, ["write", "read", "admin"])

    assert raised.value.code == "workspace_authorization_missing_scope"
    assert str(raised.value) == (
        "Workspace authorization token is missing scope(s): write, admin"
    )


def test_wrong_agent_slug_error_identifies_the_mismatched_claim() -> None:
    claims = authorization.WorkspaceAuthorizationClaims(
        iss="issuer",
        aud="audience",
        grant_id="grant",
        workspace_id="workspace",
        agent_id="agent-id",
        agent_slug="other-agent",
        server_id="server",
        scopes=["read"],
        exp=2000000000,
    )

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._validate_claim_agent(
            claims, "agent", SimpleNamespace(server_agent_id="agent-id")
        )

    assert raised.value.code == "workspace_authorization_wrong_agent"
    assert str(raised.value) == (
        "Workspace authorization token agent_slug does not match the request"
    )


def test_wrong_server_error_identifies_the_mismatched_claim() -> None:
    claims = authorization.WorkspaceAuthorizationClaims(
        iss="issuer",
        aud="audience",
        grant_id="grant",
        workspace_id="workspace",
        agent_id="agent-id",
        agent_slug="agent",
        server_id="other-server",
        scopes=["read"],
        exp=2000000000,
    )

    with pytest.raises(authorization.WorkspaceAuthorizationError) as raised:
        authorization._validate_claim_server_id(claims, "server")

    assert raised.value.code == "workspace_authorization_wrong_server"
    assert str(raised.value) == (
        "Workspace authorization token server_id does not match this server"
    )


def test_unsupported_token_algorithm_explains_the_required_algorithm() -> None:
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        authorization._verify_signed_token(
            token="eyJhbGciOiJIUzI1NiJ9.e30.c2ln",
            settings=authorization.WorkspaceAuthorizationSettings(),
            expected_audience="audience",
        )

    assert raised.value.code == "workspace_authorization_unsupported_alg"
    assert (
        str(raised.value) == "Workspace authorization token must be signed with EdDSA"
    )


def test_invalid_signature_explains_why_token_was_rejected() -> None:
    public_key = ed25519.Ed25519PrivateKey.generate().public_key()
    pem = public_key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")
    settings = authorization.WorkspaceAuthorizationSettings(public_key_pem=pem)

    with pytest.raises(WorkspaceAuthorizationError) as raised:
        authorization._verify_signed_token(
            token="eyJhbGciOiJFZERTQSJ9.e30.c2ln",
            settings=settings,
            expected_audience="audience",
        )

    assert raised.value.code == "workspace_authorization_bad_signature"
    assert str(raised.value) == "Workspace authorization token signature is invalid"


@pytest.mark.parametrize(
    ("issuer", "audience", "error_code"),
    [
        ("studio", "server", None),
        ("other", "server", "workspace_authorization_wrong_issuer"),
        ("studio", "other", "workspace_authorization_wrong_audience"),
    ],
)
def test_signed_token_requires_matching_issuer_and_audience(
    issuer: str, audience: str, error_code: str | None
) -> None:
    key = ed25519.Ed25519PrivateKey.generate()
    pem = (
        key
        .public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode("ascii")
    )
    settings = authorization.WorkspaceAuthorizationSettings(
        issuer="studio", public_key_pem=pem
    )
    claims = {
        "iss": issuer,
        "aud": audience,
        "grant_id": "grant",
        "workspace_id": "workspace",
        "agent_id": "agent-id",
        "agent_slug": "agent",
        "server_id": "server",
        "scopes": ["read"],
        "exp": 2000000000,
    }

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    header = encode(json.dumps({"alg": "EdDSA"}).encode())
    payload = encode(json.dumps(claims).encode())
    signed_data = f"{header}.{payload}".encode("ascii")
    token = f"{header}.{payload}.{encode(key.sign(signed_data))}"

    if error_code is None:
        verified = authorization._verify_signed_token(
            token=token, settings=settings, expected_audience="server"
        )
        assert verified.grant_id == "grant"
        assert verified.scopes == ["read"]
    else:
        with pytest.raises(WorkspaceAuthorizationError) as raised:
            authorization._verify_signed_token(
                token=token, settings=settings, expected_audience="server"
            )
        assert raised.value.code == error_code


def test_signed_token_rejects_invalid_claims() -> None:
    key = ed25519.Ed25519PrivateKey.generate()
    pem = (
        key
        .public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode("ascii")
    )

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    header = encode(json.dumps({"alg": "EdDSA"}).encode())
    payload = encode(json.dumps({"iss": "studio"}).encode())
    signed_data = f"{header}.{payload}".encode("ascii")
    token = f"{header}.{payload}.{encode(key.sign(signed_data))}"

    with pytest.raises(WorkspaceAuthorizationError) as raised:
        authorization._verify_signed_token(
            token=token,
            settings=authorization.WorkspaceAuthorizationSettings(public_key_pem=pem),
            expected_audience="server",
        )

    assert raised.value.code == "workspace_authorization_invalid_claims"
    assert str(raised.value).startswith(
        "Workspace authorization token claims are invalid:"
    )
    assert "workspace_id" in str(raised.value)


def test_signed_token_selects_jwks_key_from_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = ed25519.Ed25519PrivateKey.generate()

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    public_key = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )

    class Response:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, object]:
            return {
                "keys": [
                    {
                        "kid": "signing-key",
                        "kty": "OKP",
                        "crv": "Ed25519",
                        "x": encode(public_key),
                    }
                ]
            }

    monkeypatch.setattr(authorization.httpx, "get", lambda *args, **kwargs: Response())
    header = encode(json.dumps({"alg": "EdDSA", "kid": "signing-key"}).encode())
    payload = encode(
        json.dumps({
            "iss": "studio",
            "aud": "server",
            "grant_id": "grant",
            "workspace_id": "workspace",
            "agent_id": "agent-id",
            "agent_slug": "agent",
            "server_id": "server",
            "scopes": ["read"],
            "exp": 2000000000,
        }).encode()
    )
    signed_data = f"{header}.{payload}".encode("ascii")
    token = f"{header}.{payload}.{encode(key.sign(signed_data))}"

    claims = authorization._verify_signed_token(
        token=token,
        settings=authorization.WorkspaceAuthorizationSettings(
            issuer="studio", jwks_url="https://token-key-selection.example.test/jwks"
        ),
        expected_audience="server",
    )

    assert claims.grant_id == "grant"


@pytest.mark.parametrize(
    ("audiences", "accepted"),
    [(["other", "server"], True), (["other", "another"], False)],
)
def test_signed_token_checks_each_audience(
    audiences: list[str], accepted: bool
) -> None:
    key = ed25519.Ed25519PrivateKey.generate()
    pem = (
        key
        .public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode("ascii")
    )

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    header = encode(json.dumps({"alg": "EdDSA"}).encode())
    payload = encode(
        json.dumps({
            "iss": "studio",
            "aud": audiences,
            "grant_id": "grant",
            "workspace_id": "workspace",
            "agent_id": "agent-id",
            "agent_slug": "agent",
            "server_id": "server",
            "scopes": ["read"],
            "exp": 2000000000,
        }).encode()
    )
    signed_data = f"{header}.{payload}".encode("ascii")
    token = f"{header}.{payload}.{encode(key.sign(signed_data))}"
    settings = authorization.WorkspaceAuthorizationSettings(
        issuer="studio", public_key_pem=pem
    )

    if accepted:
        claims = authorization._verify_signed_token(
            token=token, settings=settings, expected_audience="server"
        )
        assert claims.aud == audiences
    else:
        with pytest.raises(WorkspaceAuthorizationError) as raised:
            authorization._verify_signed_token(
                token=token, settings=settings, expected_audience="server"
            )
        assert raised.value.code == "workspace_authorization_wrong_audience"


@pytest.mark.parametrize("key_id", [None, "", 1, ["key"]])
def test_jwks_rejects_missing_or_non_string_key_id(key_id: object) -> None:
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_from_jwks(
            header={"kid": key_id}, jwks_url="https://invalid-kid.example.test/jwks"
        )

    assert raised.value.code == "workspace_authorization_missing_kid"


def test_jwks_fetch_has_a_five_second_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[tuple[str, int]] = []

    def fail_fetch(url: str, *, timeout: int) -> None:
        requests.append((url, timeout))
        raise authorization.httpx.ConnectError("unavailable")

    monkeypatch.setattr(authorization.httpx, "get", fail_fetch)
    url = "https://fetch-timeout.example.test/jwks"
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        authorization._load_public_key_from_jwks(header={"kid": "key"}, jwks_url=url)

    assert raised.value.code == "workspace_authorization_jwks_unavailable"
    assert requests == [(url, 5)]
