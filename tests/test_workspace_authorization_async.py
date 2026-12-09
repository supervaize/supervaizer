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
    WorkspaceAuthorizationError,
    verify_workspace_authorization_for_request,
    verify_workspace_authorization_for_request_async,
)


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
