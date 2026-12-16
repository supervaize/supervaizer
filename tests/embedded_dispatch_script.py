# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Subprocess script of ``test_core_manifest.py``: a Controller with only the core.

Arguments: the directory that holds the ``vendored_core`` package, a JSON list of
packages to block, then the manifest modules to import. It blocks the packages,
imports the modules, checks that the import had no side effect, then builds a
``Controller``, registers one action and dispatches one signed request.
"""

import asyncio
import atexit
import base64
import importlib
import json
import logging
import sys
import time
from typing import Any

sys.path.insert(0, sys.argv[1])
for name in json.loads(sys.argv[2]):
    sys.modules[name] = None  # type: ignore[assignment]

httpx_level = logging.getLogger("httpx").level
exit_hooks: list[object] = []
real_register = atexit.register


def recording_register(func: Any, *args: Any, **kwargs: Any) -> Any:
    exit_hooks.append(func)
    return real_register(func, *args, **kwargs)


atexit.register = recording_register  # type: ignore[assignment]
for module in sys.argv[3:]:
    importlib.import_module(module)
atexit.register = real_register  # type: ignore[assignment]

assert logging.getLogger("httpx").level == httpx_level, "import changed the httpx level"
assert not sys.modules["vendored_core.logging_interface"].is_server_install()
assert not exit_hooks, f"import registered exit hooks: {exit_hooks}"
for module_name, client_name in (
    ("vendored_core.account_service", "_httpx_client"),
    ("vendored_core.account_service", "_sync_httpx_client"),
    ("vendored_core.context", "_sync_httpx_client"),
):
    assert client_name not in vars(sys.modules[module_name]), (
        f"import built {module_name}.{client_name}"
    )

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from vendored_core.contracts import (
    ActionRequest,
    ActionResult,
    Effect,
    WorkspaceAuthorizationSettings,
)
from vendored_core.controller_registry import Controller
from vendored_core.protocol.a2a.controller import (
    SUPERVAIZER_ACTION_INVOKE_METHOD,
    dispatch_json_rpc,
)


class StubAgent:
    slug = "embedded-agent"
    id = "agent-1"
    server_agent_id = "studio-agent-1"
    registration = None
    parameters_setup = None


def base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def signed_token(key: ed25519.Ed25519PrivateKey, scopes: list[str]) -> str:
    now = int(time.time())
    header = {"alg": "EdDSA", "typ": "JWT"}
    claims = {
        "iss": "https://studio.example.test",
        "aud": "supervaizer-server:server-1",
        "grant_id": "grant-1",
        "workspace_id": "workspace-1",
        "workspace_slug": "workspace",
        "agent_id": StubAgent.server_agent_id,
        "agent_slug": StubAgent.slug,
        "server_id": "server-1",
        "scopes": scopes,
        "iat": now,
        "exp": now + 300,
    }
    signing_input = (
        f"{base64url(json.dumps(header).encode())}."
        f"{base64url(json.dumps(claims).encode())}"
    )
    signature = key.sign(signing_input.encode("ascii"))
    return f"{signing_input}.{base64url(signature)}"


key = ed25519.Ed25519PrivateKey.generate()
public_key_pem = (
    key
    .public_key()
    .public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    .decode("utf-8")
)
controller = Controller(
    agents=[StubAgent()],
    server_id="server-1",
    workspace_authorization=WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        public_key_pem=public_key_pem,
    ),
)
seen: list[str] = []


@controller.action("job.start", agent_slug=StubAgent.slug)
async def start(request: ActionRequest) -> ActionResult:
    assert request.workspace_authorization is not None
    seen.append(request.workspace_authorization.grant_id)
    return ActionResult(
        status="ok", effects=[Effect(type="job.started", job_id="job-1")]
    )


body = {
    "jsonrpc": "2.0",
    "id": "rpc-1",
    "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
    "params": {
        "request_id": "request-1",
        "actor": {"user_id": "user-1"},
        "workspace": {"id": "workspace-1", "slug": "workspace"},
        "mission_id": "mission-1",
        "agent_slug": StubAgent.slug,
        "surface": "job.start",
        "action": "job.start",
    },
}
token = signed_token(key, [SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"])
response = asyncio.run(
    dispatch_json_rpc(controller, body, workspace_authorization_token=token)
)
assert response.error is None, response.error
assert response.result is not None and response.result["status"] == "ok"
assert seen == ["grant-1"], seen
# No event sink: the effect event is counted, not delivered.
assert controller.dropped_event_count == 1, controller.dropped_event_count

rejected = asyncio.run(dispatch_json_rpc(controller, body))
assert rejected.error is not None and rejected.error.code == -32030, rejected
assert seen == ["grant-1"], "a request without a token reached the handler"

for module_name, client_name in (
    ("vendored_core.account_service", "_httpx_client"),
    ("vendored_core.context", "_sync_httpx_client"),
):
    assert client_name not in vars(sys.modules[module_name]), "dispatch built a client"
print("ok")
