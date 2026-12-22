# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``job.message`` and ``job.message.stop`` reach an SDK handler like any action."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from supervaizer import (
    ActionRequest,
    ActionResult,
    Server,
    chat_busy_result,
    read_chat_message,
    read_chat_stop,
)
from supervaizer.protocol.a2a.controller import (
    JSON_RPC_ACTION_NOT_REGISTERED,
    JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED,
    SUPERVAIZER_ACTION_INVOKE_METHOD,
    register_action_handler,
)

from .test_a2a import (
    _a2a_workspace_headers,  # pyright: ignore[reportPrivateUsage]
    _authorized_a2a_headers,  # pyright: ignore[reportPrivateUsage]
    _enable_workspace_authorization_eddsa,  # pyright: ignore[reportPrivateUsage]
    _v2_action_payload,  # pyright: ignore[reportPrivateUsage]
    _workspace_authorization_eddsa_token,  # pyright: ignore[reportPrivateUsage]
)


def message_payload(
    server: Server, action: str = "job.message", **input: Any
) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": "rpc-chat",
        "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
        "params": _v2_action_payload(action=action, agent_slug=server.agents[0].slug)
        | {
            "surface": action,
            "job_id": "job-1",
            "idempotency_key": "msg:m-1",
            "input": input or {"message": {"id": "m-1", "text": "Hello"}},
        },
    }


def test_a_registered_job_message_handler_gets_the_message(
    server_fixture: Server,
) -> None:
    slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.message"],
    )
    seen: dict[str, Any] = {}

    def on_message(request: ActionRequest) -> ActionResult:
        message = read_chat_message(request)
        seen.update(
            job_id=request.job_id,
            key=request.idempotency_key,
            actor=request.actor.user_id,
            id=message.id,
            text=message.text,
        )
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.message", on_message)
    response = TestClient(server_fixture.app).post(
        "/a2a", headers=headers, json=message_payload(server_fixture)
    )

    assert response.status_code == 200
    assert response.json()["result"] == {"status": "ok", "effects": []}
    assert seen == {
        "job_id": "job-1",
        "key": "msg:m-1",
        "actor": "user-1",
        "id": "m-1",
        "text": "Hello",
    }


def test_a_busy_agent_answers_error_with_the_chat_busy_code(
    server_fixture: Server,
) -> None:
    slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.message"],
    )
    register_action_handler(
        server_fixture, "job.message", lambda request: chat_busy_result()
    )
    response = TestClient(server_fixture.app).post(
        "/a2a", headers=headers, json=message_payload(server_fixture)
    )

    assert response.status_code == 200
    assert response.json()["result"] == {
        "status": "error",
        "effects": [],
        "errors": [{"code": "chat.busy", "message": "The agent is still answering"}],
    }


def test_the_stop_action_reaches_its_handler_with_the_message_id(
    server_fixture: Server,
) -> None:
    slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.message.stop"],
    )
    stopped: list[str] = []

    def on_stop(request: ActionRequest) -> ActionResult:
        stopped.append(read_chat_stop(request))
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.message.stop", on_stop)
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=headers,
        json=message_payload(server_fixture, "job.message.stop", message_id="m-1"),
    )

    assert response.json()["result"]["status"] == "ok"
    assert stopped == ["m-1"]


def test_job_message_needs_its_own_scope_in_the_workspace_token(
    server_fixture: Server,
) -> None:
    slug = server_fixture.agents[0].slug
    key = _enable_workspace_authorization_eddsa(server_fixture)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    called: list[str] = []
    register_action_handler(
        server_fixture,
        "job.message",
        lambda request: called.append("x") or ActionResult(status="ok"),
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json=message_payload(server_fixture),
    )

    assert response.json()["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert called == []


def test_an_agent_without_a_job_message_handler_answers_not_registered(
    server_fixture: Server,
) -> None:
    slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.message"],
    )
    response = TestClient(server_fixture.app).post(
        "/a2a", headers=headers, json=message_payload(server_fixture)
    )

    assert response.json()["error"]["code"] == JSON_RPC_ACTION_NOT_REGISTERED
