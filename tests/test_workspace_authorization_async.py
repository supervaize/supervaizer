# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import asyncio
import base64
import json
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from supervaizer.contracts import WorkspaceAuthorizationSettings, WorkspaceContext
from supervaizer.workspace_authorization import (
    WorkspaceAuthorizationClaims,
    WorkspaceAuthorizationError,
    _validate_claim_workspace,
    verify_workspace_authorization_for_request,
    verify_workspace_authorization_for_request_async,
)


@pytest.mark.parametrize(
    ("claim_id", "claim_slug", "request_slug", "error"),
    [
        ("other", "team", "team", "workspace_id"),
        ("workspace-1", "other", "team", "workspace_slug"),
        ("workspace-1", "team", "team", None),
        ("workspace-1", None, "team", None),
        ("workspace-1", "team", None, None),
    ],
)
def test_workspace_claim_must_match_request(
    claim_id: str, claim_slug: str | None, request_slug: str | None, error: str | None
) -> None:
    claims = WorkspaceAuthorizationClaims(
        iss="studio",
        aud="server",
        grant_id="grant",
        workspace_id=claim_id,
        workspace_slug=claim_slug,
        agent_id="agent-id",
        agent_slug="agent",
        server_id="server",
        scopes=["read"],
        exp=4102444800,
    )
    workspace = WorkspaceContext(id="workspace-1", slug=request_slug)

    if error is None:
        _validate_claim_workspace(claims, workspace)
    else:
        with pytest.raises(WorkspaceAuthorizationError) as raised:
            _validate_claim_workspace(claims, workspace)
        assert raised.value.code == "workspace_authorization_wrong_workspace"
        assert error in str(raised.value)


def test_async_workspace_verification_honors_optional_configuration() -> None:
    server = SimpleNamespace(workspace_authorization=None)
    workspace = WorkspaceContext(id="workspace-1")

    assert (
        asyncio.run(
            verify_workspace_authorization_for_request_async(
                server=server,
                token=None,
                required_scopes=["read"],
                request_workspace=workspace,
                agent_slug="agent",
                require_configured=False,
            )
        )
        is None
    )
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        asyncio.run(
            verify_workspace_authorization_for_request_async(
                server=server,
                token=None,
                required_scopes=["read"],
                request_workspace=workspace,
                agent_slug="agent",
            )
        )
    assert raised.value.code == "workspace_authorization_not_configured"


def test_sync_workspace_verification_requires_configuration_by_default() -> None:
    server = SimpleNamespace(workspace_authorization=None)

    with pytest.raises(WorkspaceAuthorizationError) as raised:
        verify_workspace_authorization_for_request(
            server=server,
            token=None,
            required_scopes=["read"],
            request_workspace=WorkspaceContext(id="workspace-1"),
            agent_slug="agent",
        )

    assert raised.value.code == "workspace_authorization_not_configured"


def test_async_verification_checks_signed_token_and_request() -> None:
    key = ed25519.Ed25519PrivateKey.generate()
    pem = (
        key
        .public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode("ascii")
    )
    server = SimpleNamespace(
        server_id="server-1",
        agents=[SimpleNamespace(slug="agent", server_agent_id="agent-1")],
        workspace_authorization=WorkspaceAuthorizationSettings(
            enabled=True, issuer="studio", public_key_pem=pem
        ),
    )
    claims = {
        "iss": "studio",
        "aud": "supervaizer-server:server-1",
        "grant_id": "grant-1",
        "workspace_id": "workspace-1",
        "agent_id": "agent-1",
        "agent_slug": "agent",
        "server_id": "server-1",
        "scopes": ["read"],
        "exp": 4102444800,
    }

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    header = encode(json.dumps({"alg": "EdDSA"}).encode())
    payload = encode(json.dumps(claims).encode())
    signed_data = f"{header}.{payload}".encode("ascii")
    token = f"{header}.{payload}.{encode(key.sign(signed_data))}"
    verified = asyncio.run(
        verify_workspace_authorization_for_request_async(
            server=server,
            token=token,
            required_scopes=["read"],
            request_workspace=WorkspaceContext(id="workspace-1"),
            agent_slug="agent",
        )
    )

    assert verified is not None
    assert verified.grant_id == "grant-1"
    assert verified.scopes == ["read"]


def test_signed_token_rejects_missing_required_scope() -> None:
    key = ed25519.Ed25519PrivateKey.generate()
    pem = (
        key
        .public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode("ascii")
    )
    server = SimpleNamespace(
        server_id="server-1",
        agents=[SimpleNamespace(slug="agent", server_agent_id="agent-1")],
        workspace_authorization=WorkspaceAuthorizationSettings(
            enabled=True, issuer="studio", public_key_pem=pem
        ),
    )
    claims = {
        "iss": "studio",
        "aud": "supervaizer-server:server-1",
        "grant_id": "grant-1",
        "workspace_id": "workspace-1",
        "agent_id": "agent-1",
        "agent_slug": "agent",
        "server_id": "server-1",
        "scopes": ["read"],
        "exp": 4102444800,
    }

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    header = encode(json.dumps({"alg": "EdDSA"}).encode())
    payload = encode(json.dumps(claims).encode())
    signed_data = f"{header}.{payload}".encode("ascii")
    token = f"{header}.{payload}.{encode(key.sign(signed_data))}"

    with pytest.raises(WorkspaceAuthorizationError) as raised:
        verify_workspace_authorization_for_request(
            server=server,
            token=token,
            required_scopes=["read", "write"],
            request_workspace=WorkspaceContext(id="workspace-1"),
            agent_slug="agent",
        )

    assert raised.value.code == "workspace_authorization_missing_scope"
    assert (
        str(raised.value) == "Workspace authorization token is missing scope(s): write"
    )


@pytest.mark.parametrize(
    ("algorithm", "issuer", "audience", "tamper_signature", "expected_code"),
    [
        (
            "none",
            "studio",
            "supervaizer-server:server-1",
            False,
            "workspace_authorization_unsupported_alg",
        ),
        (
            "EdDSA",
            "other",
            "supervaizer-server:server-1",
            False,
            "workspace_authorization_wrong_issuer",
        ),
        (
            "EdDSA",
            "studio",
            "supervaizer-server:other",
            False,
            "workspace_authorization_wrong_audience",
        ),
        (
            "EdDSA",
            "studio",
            "supervaizer-server:server-1",
            True,
            "workspace_authorization_bad_signature",
        ),
    ],
)
def test_signed_token_rejects_untrusted_identity(
    algorithm: str,
    issuer: str,
    audience: str,
    tamper_signature: bool,
    expected_code: str,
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
    server = SimpleNamespace(
        server_id="server-1",
        agents=[SimpleNamespace(slug="agent", server_agent_id="agent-1")],
        workspace_authorization=WorkspaceAuthorizationSettings(
            enabled=True, issuer="studio", public_key_pem=pem
        ),
    )
    claims = {
        "iss": issuer,
        "aud": audience,
        "grant_id": "grant-1",
        "workspace_id": "workspace-1",
        "agent_id": "agent-1",
        "agent_slug": "agent",
        "server_id": "server-1",
        "scopes": ["read"],
        "exp": 4102444800,
    }

    def encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    header = encode(json.dumps({"alg": algorithm}).encode())
    payload = encode(json.dumps(claims).encode())
    signed_data = f"{header}.{payload}".encode("ascii")
    signing_key = ed25519.Ed25519PrivateKey.generate() if tamper_signature else key
    token = f"{header}.{payload}.{encode(signing_key.sign(signed_data))}"

    with pytest.raises(WorkspaceAuthorizationError) as raised:
        verify_workspace_authorization_for_request(
            server=server,
            token=token,
            required_scopes=["read"],
            request_workspace=WorkspaceContext(id="workspace-1"),
            agent_slug="agent",
        )

    assert raised.value.code == expected_code


@pytest.mark.parametrize(
    ("changed_claim", "value", "expected_code"),
    [
        ("exp", 979, "workspace_authorization_expired"),
        ("iat", 1021, "workspace_authorization_not_yet_valid"),
        ("server_id", "other-server", "workspace_authorization_wrong_server"),
        ("agent_id", "other-agent", "workspace_authorization_wrong_agent"),
        ("agent_slug", "other-agent", "workspace_authorization_wrong_agent"),
    ],
)
def test_signed_token_rejects_invalid_request_claims(
    monkeypatch: pytest.MonkeyPatch,
    changed_claim: str,
    value: str | int,
    expected_code: str,
) -> None:
    monkeypatch.setattr("supervaizer.workspace_authorization.time.time", lambda: 1000)
    key = ed25519.Ed25519PrivateKey.generate()
    pem = (
        key
        .public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode("ascii")
    )
    server = SimpleNamespace(
        server_id="server-1",
        agents=[SimpleNamespace(slug="agent", server_agent_id="agent-1")],
        workspace_authorization=WorkspaceAuthorizationSettings(
            enabled=True, issuer="studio", public_key_pem=pem, leeway_seconds=20
        ),
    )
    claims = {
        "iss": "studio",
        "aud": "supervaizer-server:server-1",
        "grant_id": "grant-1",
        "workspace_id": "workspace-1",
        "agent_id": "agent-1",
        "agent_slug": "agent",
        "server_id": "server-1",
        "scopes": ["read"],
        "exp": 2000,
        changed_claim: value,
    }

    def encode(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    header = encode(json.dumps({"alg": "EdDSA"}).encode())
    payload = encode(json.dumps(claims).encode())
    signed_data = f"{header}.{payload}".encode("ascii")
    token = f"{header}.{payload}.{encode(key.sign(signed_data))}"

    with pytest.raises(WorkspaceAuthorizationError) as raised:
        verify_workspace_authorization_for_request(
            server=server,
            token=token,
            required_scopes=["read"],
            request_workspace=WorkspaceContext(id="workspace-1"),
            agent_slug="agent",
        )

    assert raised.value.code == expected_code
