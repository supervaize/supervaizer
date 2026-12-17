# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A stored or running answer leaves the channel only for an authorized request."""

from __future__ import annotations

from typing import Any

import pytest
import respx

from supervaizer.channel import MemoryDedupeStore
from supervaizer.protocol.a2a.controller import PreparedCall, prepare_json_rpc

from .fake_controller import (
    AGENT_SLUG,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    HandlerLog,
    action_body,
    build_controller,
    signed_token,
)
from .fake_studio import FakeStudio, Running, mock_events, until

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


def refusal_code(response: dict[str, Any]) -> str:
    assert "result" not in response["body"]
    assert response["body"]["error"]["code"] == -32030
    return response["body"]["error"]["data"]["code"]


async def test_a_known_request_id_needs_a_valid_token() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body())
        await connection.response()
        await connection.request("req-1", action_body(), token="not-a-token")
        refused = await connection.response()

    assert refusal_code(refused) == "workspace_authorization_malformed"
    assert refused["id"] == "req-1"
    assert refused["body"]["id"] == "rpc-1"
    assert handler.calls == ["job.start"]


async def test_a_known_idempotency_key_needs_a_valid_token() -> None:
    handler = HandlerLog()
    body = action_body(idempotency_key="job:7:start")
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-a", body)
        await connection.response()
        await connection.request("req-b", body, token=signed_token("job.sync"))
        refused = await connection.response()

    assert refusal_code(refused) == "workspace_authorization_missing_scope"
    assert handler.calls == ["job.start"]


async def test_a_running_call_is_not_joined_without_a_valid_token() -> None:
    handler = HandlerLog()
    handler.release.clear()
    body = action_body(idempotency_key="job:7:start")
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-a", body)
        await until(lambda: handler.calls)
        await connection.request("req-b", body, token="not-a-token")
        refused = await connection.response()
        handler.release.set()
        answered = await connection.response()

    assert refused["id"] == "req-b"
    assert refusal_code(refused) == "workspace_authorization_malformed"
    assert answered["id"] == "req-a"
    assert handler.calls == ["job.start"]


async def test_a_refusal_is_not_stored_for_the_request_id() -> None:
    handler = HandlerLog()
    store = MemoryDedupeStore()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler), dedupe_store=store) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body(), token="not-a-token")
        await connection.response()
        await connection.request("req-1", action_body())
        answered = await connection.response()

    assert answered["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.start"]


async def test_another_workspace_cannot_read_a_stored_answer() -> None:
    handler = HandlerLog()
    other = action_body("job.sync")
    other["params"]["workspace"] = {"id": "workspace-2", "slug": "ws1"}
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        handler.message = "secret of workspace 1"
        await connection.request("req-1", action_body("job.sync"))
        await connection.response()
        handler.message = "answer for workspace 2"
        token = signed_token("job.sync", workspace_id="workspace-2")
        await connection.request("req-1", other, token=token)
        answered = await connection.response()

    assert answered["body"]["result"]["message"] == "answer for workspace 2"


async def test_an_action_without_a_token_cannot_read_a_stored_answer() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body())
        await connection.response()
        body = action_body("workspace_binding.options")
        await connection.request("req-1", body, token="")
        answered = await connection.response()

    # The bootstrap action needs no token, so it is answered for itself.
    assert answered["body"]["error"]["code"] == -32010
    assert handler.calls == ["job.start"]


async def test_an_unknown_method_cannot_read_a_stored_answer() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body())
        await connection.response()
        body = action_body() | {"method": "supervaizer/other"}
        await connection.request("req-1", body)
        answered = await connection.response()

    assert answered["body"]["error"]["code"] == -32601
    assert "result" not in answered["body"]


async def test_the_scope_of_a_surface_binds_its_stored_answer() -> None:
    controller = build_controller(HandlerLog())
    controller.workspace_authorization.audience = (
        f"supervaizer-server:{STUDIO_SERVER_PK}"
    )
    controller.agents[0].server_agent_id = STUDIO_AGENT_ID
    body = action_body("case.view") | {"method": "supervaizer/surface.load"}

    call = await prepare_json_rpc(
        controller,
        body,
        workspace_authorization_token=signed_token(
            "supervaizer/surface.load", "case.view"
        ),
    )

    assert isinstance(call, PreparedCall)
    assert call.scope == (
        "supervaizer/surface.load",
        "workspace-1",
        AGENT_SLUG,
        "case.view",
    )


async def test_a_store_failure_is_not_the_answer_of_a_later_repeat() -> None:
    class FailsOnce(MemoryDedupeStore):
        failed = False

        async def get(self, key: str) -> dict[str, Any] | None:
            if not self.failed:
                self.failed = True
                raise OSError("store down")
            return await super().get(key)

    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler), dedupe_store=FailsOnce()) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body())
        failed = await connection.response()
        await connection.request("req-1", action_body())
        answered = await connection.response()

    assert failed["body"]["error"]["data"]["code"] == "dedupe_store_failed"
    assert answered["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.start"]
