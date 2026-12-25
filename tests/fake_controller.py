# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The controller under test: its stub agent, handler, tokens and requests."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any, Literal

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from supervaizer.account import Account
from supervaizer.contracts import ActionRequest, ActionResult
from supervaizer.controller_registry import Controller

CREDENTIAL = "svc-credential-9f8e7d6c5b4a"
API_URL = "https://studio.example.test"
EVENTS_URL = f"{API_URL}/w/ws1/api/v1/ctrl-events/"
ISSUER = "https://studio.example.test"
SERVER_ID = "remote-server-1"
STUDIO_SERVER_PK = "studio-server-pk"
STUDIO_AGENT_ID = "studio-agent-1"
AGENT_SLUG = "embedded-agent"

SIGNING_KEY = ed25519.Ed25519PrivateKey.generate()
PUBLIC_KEY_PEM = (
    SIGNING_KEY
    .public_key()
    .public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    .decode("utf-8")
)


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def signed_token(*scopes: str, workspace_id: str = "workspace-1") -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": f"supervaizer-server:{STUDIO_SERVER_PK}",
        "grant_id": "grant-1",
        "workspace_id": workspace_id,
        "workspace_slug": "ws1",
        "agent_id": STUDIO_AGENT_ID,
        "agent_slug": AGENT_SLUG,
        "server_id": STUDIO_SERVER_PK,
        "scopes": ["supervaizer/action.invoke", *scopes],
        "iat": now,
        "exp": now + 300,
    }
    header = {"alg": "EdDSA", "typ": "JWT"}
    signing_input = (
        f"{_base64url(json.dumps(header).encode())}."
        f"{_base64url(json.dumps(claims).encode())}"
    )
    signature = SIGNING_KEY.sign(signing_input.encode("ascii"))
    return f"{signing_input}.{_base64url(signature)}"


def action_body(
    action: str = "job.start",
    *,
    rpc_id: str = "rpc-1",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "request_id": "request-1",
        "actor": {"user_id": "user-1"},
        "workspace": {"id": "workspace-1", "slug": "ws1"},
        "mission_id": "mission-1",
        "agent_slug": AGENT_SLUG,
        "surface": action,
        "action": action,
    }
    if idempotency_key is not None:
        params["idempotency_key"] = idempotency_key
    return {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "method": "supervaizer/action.invoke",
        "params": params,
    }


class StubAgent:
    slug = AGENT_SLUG
    id = "agent-1"
    registration = None
    parameters_setup = None

    def __init__(self) -> None:
        self.server_agent_id: str | None = None
        self.version = "1.0.0"

    @property
    def registration_info(self) -> dict[str, Any]:
        return {
            "name": "Embedded agent",
            "id": self.id,
            "slug": self.slug,
            "api_path": f"/agents/{self.slug}",
            "version": self.version,
            "server_agent_id": f"{self.server_agent_id}",
        }


class HandlerLog:
    """Handler of every action: records calls, and can wait for ``release``."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.release = asyncio.Event()
        self.release.set()
        self.fail = False
        self.message = "done"
        self.status: Literal["ok", "error"] = "ok"

    async def __call__(self, request: ActionRequest) -> ActionResult:
        self.calls.append(request.action)
        await self.release.wait()
        if self.fail:
            raise RuntimeError("handler failed")
        return ActionResult(status=self.status, message=self.message)


def build_controller(
    handler: HandlerLog,
    audience: str | None = None,
    *,
    registered: bool = False,
    **kwargs: Any,
) -> Controller:
    """A controller; ``registered`` sets what the Studio registration sets."""
    controller = Controller(
        agents=[StubAgent()],
        account=Account(workspace_id="ws1", api_key=CREDENTIAL, api_url=API_URL),
        server_id=SERVER_ID,
        workspace_authorization={
            "enabled": True,
            "issuer": ISSUER,
            "public_key_pem": PUBLIC_KEY_PEM,
            "audience": audience,
        },
        **kwargs,
    )
    for action in ("job.start", "job.sync"):
        controller.register_action(action, handler)
    if registered:
        controller.workspace_authorization.audience = (
            f"supervaizer-server:{STUDIO_SERVER_PK}"
        )
        controller.agents[0].server_agent_id = STUDIO_AGENT_ID
    return controller
