# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Requests over the channel: dispatch, both dedupe rules, deadline, frame limit."""

from __future__ import annotations

from typing import Any

import pytest
import respx

from supervaizer.channel import MemoryDedupeStore

from .fake_controller import (
    STUDIO_AGENT_ID,
    HandlerLog,
    action_body,
    build_controller,
    signed_token,
)
from .fake_studio import (
    FakeStudio,
    Running,
    mock_events,
    until,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


async def test_request_is_dispatched_and_answered() -> None:
    handler = HandlerLog()
    controller = build_controller(handler)
    async with FakeStudio() as studio, Running(studio, controller) as running:
        connection = await running.connection()
        await connection.request("req-1", action_body())
        response = await connection.response()

    assert response["id"] == "req-1"
    assert response["body"]["id"] == "rpc-1"
    assert response["body"]["result"]["status"] == "ok"
    assert "error" not in response["body"]
    assert handler.calls == ["job.start"]
    # The handshake of the registration made the token verifiable.
    assert controller.agents[0].server_agent_id == STUDIO_AGENT_ID


async def test_request_without_token_is_refused() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body(), token="not-a-token")
        response = await connection.response()

    assert response["body"]["error"]["code"] == -32030
    assert handler.calls == []


async def test_repeated_request_id_runs_once() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body("job.sync"))
        await connection.request("req-1", action_body("job.sync"))
        await until(lambda: handler.calls)
        handler.release.set()
        first = await connection.response()
        await connection.request("req-1", action_body("job.sync"))
        again = await connection.response()

    assert handler.calls == ["job.sync"]
    assert again == first
    assert connection.count("response") == 2


async def test_job_start_is_deduplicated_by_idempotency_key() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        body = action_body(rpc_id="rpc-a", idempotency_key="job:7:start")
        await connection.request("req-a", body)
        await until(lambda: handler.calls)
        # A second request while the first still runs.
        body = action_body(rpc_id="rpc-b", idempotency_key="job:7:start")
        await connection.request("req-b", body)
        handler.release.set()
        answers = [await connection.response(), await connection.response()]
        body = action_body(rpc_id="rpc-c", idempotency_key="job:7:start")
        await connection.request("req-c", body)
        answers.append(await connection.response())

    assert handler.calls == ["job.start"]
    assert {a["id"]: a["body"]["id"] for a in answers} == {
        "req-a": "rpc-a",
        "req-b": "rpc-b",
        "req-c": "rpc-c",
    }
    assert {a["body"]["result"]["message"] for a in answers} == {"done"}


async def test_job_sync_is_never_deduplicated_by_idempotency_key() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        for request_id in ("req-a", "req-b"):
            body = action_body("job.sync", idempotency_key="job:7:sync")
            await connection.request(request_id, body)
            await connection.response()

    assert handler.calls == ["job.sync", "job.sync"]


async def test_failed_job_start_can_be_tried_again() -> None:
    handler = HandlerLog()
    handler.fail = True
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        body = action_body(idempotency_key="job:7:start")
        await connection.request("req-a", body)
        failed = await connection.response()
        handler.fail = False
        await connection.request("req-b", body)
        retried = await connection.response()

    assert failed["body"]["error"]["code"] == -32603
    assert retried["body"]["result"]["status"] == "ok"
    assert len(handler.calls) == 2


async def test_job_start_with_an_error_result_is_not_kept() -> None:
    handler = HandlerLog()
    handler.status = "error"
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        body = action_body(idempotency_key="job:7:start")
        for request_id in ("req-a", "req-b"):
            await connection.request(request_id, body)
            await connection.response()

    assert len(handler.calls) == 2


async def test_a_host_dedupe_store_survives_a_new_channel() -> None:
    handler = HandlerLog()
    store = MemoryDedupeStore()
    body = action_body(idempotency_key="job:7:start")
    for request_id in ("req-a", "req-b"):
        controller = build_controller(handler)
        async with (
            FakeStudio() as studio,
            Running(studio, controller, dedupe_store=store) as running,
        ):
            connection = await running.connection()
            await connection.request(request_id, body)
            await connection.response()

    assert handler.calls == ["job.start"]


class BrokenStore(MemoryDedupeStore):
    async def get(self, key: str) -> dict[str, Any] | None:
        raise OSError("disk gone")


async def test_broken_dedupe_store_answers_an_error_and_runs_nothing() -> None:
    handler = HandlerLog()
    controller = build_controller(handler)
    async with (
        FakeStudio() as studio,
        Running(studio, controller, dedupe_store=BrokenStore()) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body())
        response = await connection.response()

    assert response["body"]["error"]["data"] == {"code": "dedupe_store_failed"}
    assert handler.calls == []


class ReadOnlyStore(MemoryDedupeStore):
    async def put(self, key: str, response: dict[str, Any], ttl_seconds: float) -> None:
        raise OSError("disk full")


async def test_a_job_runs_once_when_the_store_cannot_write() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(
            studio, build_controller(handler), dedupe_store=ReadOnlyStore()
        ) as running,
    ):
        connection = await running.connection()
        for request_id in ("req-1", "req-2"):
            await connection.request(request_id, action_body(idempotency_key="k-1"))
            response = await connection.response()
            assert response["body"]["result"]["status"] == "ok"
        await connection.request("req-1", action_body(idempotency_key="k-2"))
        repeated = await connection.response()

    assert repeated["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.start"]


async def test_deadline_answers_an_error_and_keeps_the_real_result() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body(), deadline_ms=1000)
        late = await connection.response()
        handler.release.set()
        await until(lambda: not running.channel._calls._tasks)
        await connection.request("req-1", action_body())
        stored = await connection.response()

    assert late["body"]["error"]["data"] == {"code": "deadline_exceeded"}
    assert stored["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.start"]


async def test_oversize_response_becomes_a_json_rpc_error() -> None:
    handler = HandlerLog()
    handler.message = "é" * 3000  # 6000 bytes in UTF-8, 3000 characters
    async with (
        FakeStudio(max_frame_bytes=4096) as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body())
        response = await connection.response()

    assert response["id"] == "req-1"
    assert response["body"]["id"] == "rpc-1"
    assert response["body"]["error"]["data"] == {
        "code": "response_too_large",
        "max_frame_bytes": 4096,
    }


async def test_request_above_one_mebibyte_is_accepted() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        body = action_body()
        body["params"]["input"] = {"blob": "x" * (2 * 1024 * 1024)}
        await connection.request("req-1", body, token=signed_token("job.start"))
        response = await connection.response()

    assert response["body"]["result"]["status"] == "ok"


async def test_invalid_request_frame_is_refused_with_its_id() -> None:
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        connection = await running.connection()
        # An epoch timestamp where a time budget belongs.
        await connection.request("req-1", action_body(), deadline_ms=10**12)
        response = await connection.response()

    assert response["body"]["error"]["data"] == {"code": "invalid_request_frame"}
