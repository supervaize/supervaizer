# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The two dedupe rules: what is stored, for how long, and what never merges."""

from __future__ import annotations

from typing import Any

import pytest
import respx

from supervaizer.channel import MemoryDedupeStore, calls
from supervaizer.protocol.a2a.controller import PreparedCall

from .fake_controller import HandlerLog, action_body, build_controller
from .fake_studio import FakeStudio, Running, mock_events, until

pytestmark = pytest.mark.asyncio

# Literal on purpose: a durable store holds these keys across SDK upgrades.
REQUEST_KEY = (
    '["request", "req-1", "supervaizer/action.invoke", "workspace-1", '
    '"embedded-agent", "job.start"]'
)
JOB_KEY = '["job.start", "workspace-1", "embedded-agent", "job:7:start"]'


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


class RecordingStore(MemoryDedupeStore):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.writes: dict[str, float] = {}

    async def put(self, key: str, response: dict[str, Any], ttl_seconds: float) -> None:
        self.writes[key] = ttl_seconds
        await super().put(key, response, ttl_seconds)


async def test_a_job_start_is_stored_under_both_keys_with_their_lifetimes() -> None:
    store = RecordingStore()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog()), dedupe_store=store) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body(idempotency_key="job:7:start"))
        await connection.response()

    assert store.writes == {JOB_KEY: 24 * 3600.0, REQUEST_KEY: 150.0}


async def test_a_job_start_key_holds_for_a_day() -> None:
    now = [0.0]
    handler = HandlerLog()
    store = MemoryDedupeStore(clock=lambda: now[0])
    body = action_body(idempotency_key="job:7:start")
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler), dedupe_store=store) as running,
    ):
        connection = await running.connection()
        for request_id, at, runs in [
            ("a", 0.0, 1),
            ("b", 86399.0, 1),
            ("c", 86401.0, 2),
        ]:
            now[0] = at
            await connection.request(request_id, body)
            await connection.response()
            assert len(handler.calls) == runs, request_id


async def test_concurrent_job_starts_with_one_key_run_once() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        for request_id in ("req-a", "req-b"):
            await connection.request(request_id, action_body(idempotency_key="k"))
        # Both must be in the channel before the handler ends, or the second one
        # finds the stored answer and the in-flight rule is not tested.
        await until(lambda: len(running.channel._calls._answering) == 2)
        await until(lambda: handler.calls)
        handler.release.set()
        await connection.response()
        await connection.response()

    assert handler.calls == ["job.start"]


async def test_concurrent_different_requests_do_not_share_a_run() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        for request_id in ("req-a", "req-b"):
            await connection.request(request_id, action_body("job.sync"))
        await until(lambda: len(handler.calls) == 2)
        handler.release.set()
        await connection.response()
        await connection.response()


async def test_a_job_start_in_an_action_request_envelope_runs_once() -> None:
    handler = HandlerLog()
    body = action_body(idempotency_key="job:7:start")
    body["params"] = {"action_request": body["params"]}
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        for request_id in ("req-a", "req-b"):
            await connection.request(request_id, body)
            response = await connection.response()
            assert response["body"]["result"]["status"] == "ok"

    assert handler.calls == ["job.start"]


async def test_an_empty_idempotency_key_merges_nothing() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        for request_id in ("req-a", "req-b"):
            await connection.request(request_id, action_body(idempotency_key=""))
            await connection.response()

    assert handler.calls == ["job.start", "job.start"]


def test_the_job_start_key_without_a_workspace_or_a_text_key() -> None:
    body = action_body(idempotency_key="k")
    del body["params"]["workspace"]
    assert calls._job_start_key(body) == '["job.start", null, "embedded-agent", "k"]'
    body["params"]["idempotency_key"] = 7
    assert calls._job_start_key(body) is None


class NoJobKeyReads(MemoryDedupeStore):
    async def get(self, key: str) -> dict[str, Any] | None:
        if key.startswith('["job.start"'):
            raise OSError("disk gone")
        return await super().get(key)


async def test_a_failed_job_key_read_runs_nothing_and_keeps_the_ids() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(
            studio, build_controller(handler), dedupe_store=NoJobKeyReads()
        ) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body(idempotency_key="k"))
        response = await connection.response()

    assert response["id"] == "req-1"
    assert response["body"]["id"] == "rpc-1"
    assert response["body"]["error"]["data"] == {"code": "dedupe_store_failed"}
    assert handler.calls == []


async def broken_preparation(*args: Any, **kwargs: Any) -> Any:
    raise RuntimeError("check broke")


async def prepared_with_a_broken_run(*args: Any, **kwargs: Any) -> Any:
    async def run() -> Any:
        raise RuntimeError("run broke")

    scope = ("supervaizer/action.invoke", "workspace-1", "embedded-agent", "job.start")
    return PreparedCall(scope=scope, run=run)


@pytest.mark.parametrize("broken", [broken_preparation, prepared_with_a_broken_run])
async def test_a_failed_dispatch_is_answered_and_can_be_tried_again(
    monkeypatch: pytest.MonkeyPatch, broken: Any
) -> None:
    handler = HandlerLog()
    body = action_body(idempotency_key="job:7:start")
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        with monkeypatch.context() as patch:
            patch.setattr(calls, "prepare_json_rpc", broken)
            await connection.request("req-a", body)
            failed = await connection.response()
        await connection.request("req-b", body)
        retried = await connection.response()

    assert failed["body"]["id"] == "rpc-1"
    assert failed["body"]["error"]["data"] == {"code": "dispatch_failed"}
    assert retried["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.start"]


async def test_a_late_request_that_shares_a_run_keeps_its_own_rpc_id() -> None:
    handler = HandlerLog()
    handler.release.clear()
    second = action_body(rpc_id="rpc-b", idempotency_key="k")
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        first = action_body(rpc_id="rpc-a", idempotency_key="k")
        await connection.request("req-a", first)
        await until(lambda: handler.calls)
        await connection.request("req-b", second, deadline_ms=200)
        late = await connection.response()
        handler.release.set()
        await connection.response()
        await until(lambda: not running.channel._calls._tasks)
        await connection.request("req-b", second)
        stored = await connection.response()

    assert (late["id"], late["body"]["id"]) == ("req-b", "rpc-b")
    assert late["body"]["error"]["data"] == {"code": "deadline_exceeded"}
    assert (stored["id"], stored["body"]["id"]) == ("req-b", "rpc-b")
    assert stored["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.start"]
