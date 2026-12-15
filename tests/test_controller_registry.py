# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``Controller``: the A2A registry that needs no FastAPI, and how ``Server`` owns one."""

import base64
import json
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from pytest_mock import MockerFixture

from supervaizer.account import Account
from supervaizer.contracts import (
    ActionRequest,
    ActionResult,
    Effect,
    SurfaceResult,
    WorkspaceAuthorizationSettings,
)
from supervaizer.controller_registry import Controller, resolve_controller
from supervaizer.protocol.a2a.controller import (
    SUPERVAIZER_ACTION_INVOKE_METHOD,
    SUPERVAIZER_SURFACE_LOAD_METHOD,
    dispatch_json_rpc,
    register_action_handler,
)
from supervaizer.protocol.a2a.events import (
    SubscriberEventSink,
    publish_event,
    subscribe_events,
)
from supervaizer.server import Server

ISSUER = "https://studio.example.test"


@dataclass
class StubAgent:
    slug: str = "stub-agent"
    id: str = "agent-1"
    server_agent_id: str | None = "studio-agent-1"
    registration: Any = None
    parameters_setup: Any = None


class ListSink:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, event: str, data: dict[str, Any]) -> None:
        self.events.append((event, data))


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _key_and_settings() -> tuple[
    ed25519.Ed25519PrivateKey, WorkspaceAuthorizationSettings
]:
    key = ed25519.Ed25519PrivateKey.generate()
    pem = (
        key
        .public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    return key, WorkspaceAuthorizationSettings(
        enabled=True, issuer=ISSUER, public_key_pem=pem, leeway_seconds=0
    )


def _token(
    key: ed25519.Ed25519PrivateKey,
    agent: StubAgent,
    scopes: list[str],
    *,
    server_id: str = "server-1",
) -> str:
    now = int(time.time())
    header = {"alg": "EdDSA", "typ": "JWT"}
    claims = {
        "iss": ISSUER,
        "aud": f"supervaizer-server:{server_id}",
        "grant_id": "grant-1",
        "workspace_id": "workspace-1",
        "workspace_slug": "workspace",
        "agent_id": agent.server_agent_id,
        "agent_slug": agent.slug,
        "server_id": server_id,
        "scopes": scopes,
        "iat": now,
        "exp": now + 300,
    }
    signing_input = (
        f"{_base64url(json.dumps(header).encode())}."
        f"{_base64url(json.dumps(claims).encode())}"
    )
    return f"{signing_input}.{_base64url(key.sign(signing_input.encode('ascii')))}"


def _action_body(agent_slug: str, **params: Any) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": "rpc-1",
        "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
        "params": {
            "request_id": "request-1",
            "actor": {"user_id": "user-1"},
            "workspace": {"id": "workspace-1", "slug": "workspace"},
            "mission_id": "mission-1",
            "agent_slug": agent_slug,
            "surface": "job.start",
            "action": "job.start",
            **params,
        },
    }


def _ok_handler(_request: ActionRequest) -> ActionResult:
    return ActionResult(status="ok", effects=[Effect(type="job.started", job_id="j1")])


def _authorized_controller(
    **kwargs: Any,
) -> tuple[Controller, StubAgent, ed25519.Ed25519PrivateKey]:
    agent = StubAgent()
    key, settings = _key_and_settings()
    controller = Controller(
        [agent],
        server_id=kwargs.pop("server_id", "server-1"),
        workspace_authorization=settings,
        **kwargs,
    )
    return controller, agent, key


def test_controller_registers_actions_and_surfaces_by_agent() -> None:
    controller = Controller([StubAgent()])

    @controller.action("job.start")
    def start(_request: ActionRequest) -> ActionResult:
        return ActionResult(status="ok")

    controller.register_surface("form", lambda _r: SurfaceResult(status="ok"))  # type: ignore[call-arg]

    assert controller.action_handlers == {("stub-agent", "job.start"): start}
    assert list(controller.surface_handlers) == [("stub-agent", "form")]


def test_controller_rejects_an_unknown_or_missing_agent_slug() -> None:
    controller = Controller([StubAgent("a"), StubAgent("b")])

    with pytest.raises(ValueError, match="agent_slug is required"):
        controller.register_action("x", _ok_handler)
    with pytest.raises(ValueError, match="Unknown agent_slug"):
        controller.register_action("x", _ok_handler, agent_slug="c")


def test_controller_rejects_invalid_workspace_authorization_settings() -> None:
    with pytest.raises(ValueError, match="issuer is not configured"):
        Controller([StubAgent()], workspace_authorization={"enabled": True})


@pytest.mark.asyncio
async def test_controller_dispatches_a_signed_request_to_its_handler() -> None:
    controller, agent, key = _authorized_controller(event_sink=ListSink())
    controller.register_action("job.start", _ok_handler)
    token = _token(key, agent, [SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"])

    response = await dispatch_json_rpc(
        controller, _action_body(agent.slug), workspace_authorization_token=token
    )

    assert response.error is None
    assert response.result is not None
    assert response.result["status"] == "ok"
    assert isinstance(controller.event_sink, ListSink)
    assert controller.event_sink.events == [
        (
            "supervaizer.effect",
            {
                "agent_slug": "stub-agent",
                "action": "job.start",
                "request_id": "request-1",
                "effects": [{"type": "job.started", "job_id": "j1"}],
            },
        )
    ]


@pytest.mark.asyncio
async def test_controller_dispatches_a_surface_request() -> None:
    controller, agent, key = _authorized_controller()
    controller.register_surface(
        "work.board", lambda _r: SurfaceResult.model_validate({"surface": "work.board"})
    )
    token = _token(key, agent, [SUPERVAIZER_SURFACE_LOAD_METHOD, "work.board"])
    body = _action_body(agent.slug)
    body["method"] = SUPERVAIZER_SURFACE_LOAD_METHOD
    body["params"] = {
        key: value for key, value in body["params"].items() if key != "action"
    } | {"surface": "work.board"}

    response = await dispatch_json_rpc(
        controller, body, workspace_authorization_token=token
    )

    assert response.error is None, response.error


@pytest.mark.asyncio
async def test_controller_without_sink_drops_events_explicitly(
    mocker: MockerFixture,
) -> None:
    warning = mocker.patch("supervaizer.controller_registry.log.warning")
    controller, agent, key = _authorized_controller()
    controller.register_action("job.start", _ok_handler)
    token = _token(key, agent, [SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"])

    for _ in range(2):
        response = await dispatch_json_rpc(
            controller, _action_body(agent.slug), workspace_authorization_token=token
        )
        assert response.result is not None
        assert response.result["effects"] == [{"type": "job.started", "job_id": "j1"}]

    assert controller.dropped_event_count == 2
    warning.assert_called_once()


def test_subscribing_needs_a_subscriber_sink() -> None:
    with pytest.raises(TypeError, match="SubscriberEventSink"):
        subscribe_events(Controller([StubAgent()]))


def test_subscriber_sink_streams_to_a_controller_without_fastapi() -> None:
    sink = SubscriberEventSink()
    controller = Controller([StubAgent()], event_sink=sink)
    queue = subscribe_events(controller)

    publish_event(controller, "demo", {"a": 1})

    assert queue.get_nowait() == {"event": "demo", "data": {"a": 1}}


@pytest.mark.asyncio
async def test_local_mode_bypass_needs_no_account_and_a_server_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    seen: list[str] = []
    controller = Controller([StubAgent()], server_id="server-1")

    @controller.action("job.start")
    def start(request: ActionRequest) -> ActionResult:
        assert request.workspace_authorization is not None
        seen.append(request.workspace_authorization.grant_id)
        return ActionResult(status="ok")

    response = await dispatch_json_rpc(controller, _action_body("stub-agent"))

    assert response.error is None
    assert seen == ["local-mode"]


@pytest.mark.asyncio
async def test_local_mode_without_server_id_fails_explicitly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    controller = Controller([StubAgent()])
    controller.register_action("job.start", _ok_handler)

    response = await dispatch_json_rpc(controller, _action_body("stub-agent"))

    assert response.error is not None
    assert response.error.code == -32030
    assert response.error.data == {"code": "workspace_authorization_server_id_missing"}


@pytest.mark.asyncio
async def test_local_mode_does_not_bypass_a_controller_with_an_account(
    monkeypatch: pytest.MonkeyPatch, account_fixture: Account
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    controller = Controller([StubAgent()], account_fixture, server_id="server-1")
    controller.register_action("job.start", _ok_handler)

    assert controller.supervisor_account is account_fixture
    response = await dispatch_json_rpc(controller, _action_body("stub-agent"))

    assert response.error is not None
    assert response.error.code == -32030
    assert response.error.data == {"code": "workspace_authorization_not_configured"}


@pytest.mark.asyncio
async def test_token_check_without_server_id_or_audience_fails_explicitly() -> None:
    agent = StubAgent()
    key, settings = _key_and_settings()
    controller = Controller([agent], workspace_authorization=settings)
    controller.register_action("job.start", _ok_handler)
    token = _token(key, agent, [SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"])

    response = await dispatch_json_rpc(
        controller, _action_body(agent.slug), workspace_authorization_token=token
    )

    assert response.error is not None
    assert response.error.data == {"code": "workspace_authorization_server_id_missing"}


@pytest.mark.asyncio
async def test_encrypted_parameters_without_a_private_key_fail_explicitly(
    mocker: MockerFixture,
) -> None:
    error = mocker.patch("supervaizer.protocol.a2a.controller.log.error")
    agent = StubAgent(
        registration=SimpleNamespace(
            capabilities=SimpleNamespace(encrypted_job_parameters=True)
        ),
        parameters_setup=SimpleNamespace(definitions=["api_token"]),
    )
    key, settings = _key_and_settings()
    controller = Controller(
        [agent], server_id="server-1", workspace_authorization=settings
    )
    controller.register_action("job.start", _ok_handler)
    token = _token(key, agent, [SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"])

    response = await dispatch_json_rpc(
        controller,
        _action_body(agent.slug, job_id="job-1", encrypted_agent_parameters="AAAA"),
        workspace_authorization_token=token,
    )

    assert response.error is not None
    assert response.error.data == {"code": "invalid_encrypted_agent_parameters"}
    assert "private_key" in error.call_args.args[0]


def test_resolve_controller_rejects_other_objects() -> None:
    with pytest.raises(TypeError, match="Controller or a Server"):
        resolve_controller(object())  # type: ignore[arg-type]


def test_server_owns_a_controller_that_holds_its_registries(
    server_fixture: Server,
) -> None:
    controller = server_fixture.controller

    @server_fixture.action("custom.action")
    def custom(_request: ActionRequest) -> ActionResult:
        return ActionResult(status="ok")

    server_fixture.register_surface("custom.surface", lambda _r: {})  # type: ignore[arg-type,return-value]

    slug = server_fixture.agents[0].slug
    assert controller is resolve_controller(server_fixture)
    assert controller.action_handlers[(slug, "custom.action")] is custom
    assert (slug, "custom.surface") in controller.surface_handlers
    assert controller.agents is server_fixture.agents
    assert controller.account is server_fixture.supervisor_account
    assert controller.private_key is server_fixture.private_key
    assert controller.server_id == server_fixture.server_id
    assert controller.workspace_authorization is server_fixture.workspace_authorization
    # `app.state` keeps the same objects for code that reads them.
    state = server_fixture.app.state
    assert state.action_handlers is controller.action_handlers
    assert state.surface_handlers is controller.surface_handlers
    assert isinstance(controller.event_sink, SubscriberEventSink)
    assert state.event_subscribers is controller.event_sink.subscribers


def test_register_action_handler_accepts_a_controller_and_a_server(
    server_fixture: Server,
) -> None:
    controller = Controller(server_fixture.agents)

    register_action_handler(controller, "a", _ok_handler)
    register_action_handler(server_fixture, "b", _ok_handler)

    slug = server_fixture.agents[0].slug
    assert list(controller.action_handlers) == [(slug, "a")]
    assert (slug, "b") in server_fixture.controller.action_handlers


@pytest.mark.parametrize(
    ("name", "controller_name"),
    [
        ("workspace_authorization", "workspace_authorization"),
        ("supervisor_account", "account"),
        ("private_key", "private_key"),
        ("server_id", "server_id"),
        ("agents", "agents"),
    ],
)
def test_server_keeps_its_controller_in_step_with_reassigned_attributes(
    server_fixture: Server, name: str, controller_name: str
) -> None:
    value = [] if name == "agents" else object()
    if name == "workspace_authorization":
        value = WorkspaceAuthorizationSettings(issuer="https://other.example.test")
    if name == "server_id":
        value = "reassigned"

    setattr(server_fixture, name, value)

    assert getattr(server_fixture.controller, controller_name) is value


def test_names_that_lived_in_the_a2a_controller_module_still_import() -> None:
    from supervaizer.protocol.a2a.controller import (
        ActionHandler,
        ActionHandlerKey,
        SurfaceHandler,
        SurfaceHandlerKey,
        dispatch_json_rpc,
        register_action_handler,
        register_surface_handler,
    )
    from supervaizer.protocol.a2a.events import (
        publish_event,
        stream_events,
        subscribe_events,
        unsubscribe_events,
    )

    assert ActionHandlerKey == SurfaceHandlerKey == tuple[str, str]
    assert all(
        callable(item)
        for item in (
            ActionHandler,
            SurfaceHandler,
            dispatch_json_rpc,
            register_action_handler,
            register_surface_handler,
            publish_event,
            stream_events,
            subscribe_events,
            unsubscribe_events,
        )
    )
