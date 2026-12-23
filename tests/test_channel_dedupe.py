# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The two dedupe rules: what is stored, for how long, and what never merges."""

from __future__ import annotations

import random
from typing import Any

import pytest
import respx

from supervaizer.channel import MemoryDedupeStore, calls
from supervaizer.protocol.a2a.controller import PreparedCall

from .fake_controller import HandlerLog, action_body, build_controller, signed_token
from .fake_studio import FakeStudio, Running, mock_events, until

pytestmark = pytest.mark.asyncio

# Literal on purpose: a durable store holds these keys across SDK upgrades.
REQUEST_KEY = (
    '["request", "req-1", "supervaizer/action.invoke", "workspace-1", '
    '"embedded-agent", "job.start"]'
)
JOB_KEY = '["job.start", "workspace-1", "embedded-agent", "job:7:start"]'
MESSAGE_KEY = '["job.message", "workspace-1", "embedded-agent", "msg:m-1"]'
MESSAGE_TOKEN_SCOPES = ("job.message",)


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


async def test_the_job_start_key_without_a_workspace_or_a_text_key() -> None:
    body = action_body(idempotency_key="k")
    del body["params"]["workspace"]
    assert calls._idempotency_key(body) == (
        '["job.start", null, "embedded-agent", "k"]',
        24 * 3600.0,
    )
    body["params"]["idempotency_key"] = 7
    assert calls._idempotency_key(body) is None


async def test_the_job_message_key_has_the_action_name_and_a_day() -> None:
    body = action_body("job.message", idempotency_key="msg:m-1")
    assert calls._idempotency_key(body) == (MESSAGE_KEY, 24 * 3600.0)


@pytest.mark.parametrize("action", ["job.sync", "job.stop", "job.message.stop"])
async def test_other_actions_have_no_idempotency_key(action: str) -> None:
    assert calls._idempotency_key(action_body(action, idempotency_key="k")) is None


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


def message_controller(handler: HandlerLog) -> Any:
    controller = build_controller(handler)
    controller.register_action("job.message", handler)
    return controller


async def send_message(
    connection: Any, request_id: str, key: str = "msg:m-1"
) -> dict[str, Any]:
    await connection.request(
        request_id,
        action_body("job.message", idempotency_key=key),
        token=signed_token(*MESSAGE_TOKEN_SCOPES),
    )
    response: dict[str, Any] = await connection.response()
    return response


async def test_a_job_message_is_stored_under_both_keys_with_their_lifetimes() -> None:
    store = RecordingStore()
    async with (
        FakeStudio() as studio,
        Running(
            studio, message_controller(HandlerLog()), dedupe_store=store
        ) as running,
    ):
        connection = await running.connection()
        await send_message(connection, "req-1")

    assert store.writes == {
        MESSAGE_KEY: 24 * 3600.0,
        REQUEST_KEY.replace("job.start", "job.message"): 150.0,
    }


async def test_a_repeated_job_message_gets_the_stored_ok_and_runs_once() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, message_controller(handler)) as running,
    ):
        connection = await running.connection()
        first = await send_message(connection, "req-a")
        # A new request id, as Studio sends after a reconnect: only the key matches.
        second = await send_message(connection, "req-b")

    assert first["body"]["result"]["status"] == "ok"
    assert second["body"]["result"] == first["body"]["result"]
    assert handler.calls == ["job.message"]


async def test_a_repeat_while_the_first_runs_joins_it() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(studio, message_controller(handler)) as running,
    ):
        connection = await running.connection()
        for request_id in ("req-a", "req-b"):
            await connection.request(
                request_id,
                action_body("job.message", idempotency_key="msg:m-1"),
                token=signed_token("job.message"),
            )
        await until(lambda: len(running.channel._calls._answering) == 2)
        await until(lambda: handler.calls)
        handler.release.set()
        await connection.response()
        await connection.response()

    assert handler.calls == ["job.message"]


async def test_a_job_message_that_got_an_error_is_not_kept() -> None:
    handler = HandlerLog()
    handler.status = "error"  # for example chat.busy
    async with (
        FakeStudio() as studio,
        Running(studio, message_controller(handler)) as running,
    ):
        connection = await running.connection()
        busy = await send_message(connection, "req-a")
        handler.status = "ok"
        retried = await send_message(connection, "req-b")

    assert busy["body"]["result"]["status"] == "error"
    assert retried["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.message", "job.message"]


async def test_two_messages_with_two_keys_both_run() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, message_controller(handler)) as running,
    ):
        connection = await running.connection()
        await send_message(connection, "req-a", key="msg:m-1")
        await send_message(connection, "req-b", key="msg:m-2")

    assert handler.calls == ["job.message", "job.message"]


async def test_a_job_start_and_a_job_message_with_one_key_do_not_merge() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(studio, message_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.request("req-a", action_body(idempotency_key="same"))
        await connection.response()
        await send_message(connection, "req-b", key="same")

    assert handler.calls == ["job.start", "job.message"]


async def test_the_memory_store_drops_expired_entries_first() -> None:
    now = [0.0]
    store = MemoryDedupeStore(clock=lambda: now[0], max_entries=2)
    await store.put("a", {"n": 1}, 10.0)
    await store.put("b", {"n": 2}, 100.0)
    now[0] = 11.0
    await store.put("c", {"n": 3}, 100.0)

    assert [await store.get(key) for key in "abc"] == [None, {"n": 2}, {"n": 3}]


async def test_the_memory_store_drops_the_oldest_write_at_its_bound(
    mocker: Any,
) -> None:
    warning = mocker.patch("supervaizer.channel.dedupe.log.warning")
    store = MemoryDedupeStore(max_entries=3)
    for index in range(3):
        await store.put(f"k{index}", {"n": index}, 100.0)
    await store.put("k0", {"n": 10}, 100.0)  # a rewrite is the newest write
    assert warning.call_count == 0
    await store.put("k3", {"n": 3}, 100.0)
    await store.put("k4", {"n": 4}, 100.0)

    assert [await store.get(f"k{i}") for i in range(5)] == [
        {"n": 10},
        None,
        None,
        {"n": 3},
        {"n": 4},
    ]
    assert warning.call_count == 1  # one warning for each store
    assert warning.call_args.args == (
        (
            "[Channel] The dedupe store holds {} entries and drops the "
            "oldest. A repeat of a dropped key runs again."
        ),
        3,
    )


async def test_the_memory_store_refuses_a_bound_below_one() -> None:
    with pytest.raises(ValueError, match="max_entries"):
        MemoryDedupeStore(max_entries=0)


async def test_the_memory_store_can_hold_a_single_entry() -> None:
    store = MemoryDedupeStore(max_entries=1)
    await store.put("a", {"n": 1}, 100.0)
    await store.put("b", {"n": 2}, 100.0)

    assert [await store.get("a"), await store.get("b")] == [None, {"n": 2}]


async def test_the_bound_is_named_in_the_error() -> None:
    with pytest.raises(ValueError) as caught:
        MemoryDedupeStore(max_entries=0)
    assert str(caught.value) == "max_entries must be 1 or more"


async def test_an_entry_that_expires_now_is_dropped_before_the_bound_is_checked() -> (
    None
):
    now = [0.0]
    store = MemoryDedupeStore(clock=lambda: now[0], max_entries=2)
    await store.put("long", {"n": 1}, 100.0)
    await store.put("short", {"n": 2}, 10.0)
    now[0] = 10.0  # "short" ends exactly now
    await store.put("new", {"n": 3}, 100.0)

    assert [await store.get(key) for key in ("long", "short", "new")] == [
        {"n": 1},
        None,
        {"n": 3},
    ]


class CountingKey(str):
    """A key that counts its hashes: a scan that rebuilds the store hashes all."""

    __slots__ = ()
    hashes = 0

    def __hash__(self) -> int:
        CountingKey.hashes += 1
        return super().__hash__()


async def hashes_of_one_write(size: int, max_entries: int) -> int:
    store = MemoryDedupeStore(max_entries=max_entries)
    for index in range(size):
        await store.put(CountingKey(f"k{index}"), {"n": index}, 100.0)
    CountingKey.hashes = 0
    await store.put(CountingKey("new"), {"n": -1}, 100.0)
    return CountingKey.hashes


@pytest.mark.parametrize("spare", [0, 1])  # 0: the write evicts, 1: it does not
async def test_the_cost_of_a_write_does_not_grow_with_the_store(spare: int) -> None:
    small = await hashes_of_one_write(10, 10 + spare)
    large = await hashes_of_one_write(2000, 2000 + spare)

    assert small == large


async def test_the_memory_store_keeps_what_a_full_scan_would_keep() -> None:
    """Compare random writes with the plain rule: scan all, then drop the oldest."""
    rng = random.Random(7)
    now = [0.0]
    store = MemoryDedupeStore(clock=lambda: now[0], max_entries=8)
    expected: dict[str, tuple[float, dict[str, Any]]] = {}
    for step in range(3000):
        now[0] += rng.choice([0.0, 0.0, 1.0, 5.0])
        key, ttl = f"k{rng.randrange(14)}", rng.choice([0.0, 3.0, 10.0, 60.0])
        await store.put(key, {"n": step}, ttl)

        expected = {k: v for k, v in expected.items() if v[0] > now[0]}
        expected.pop(key, None)
        while len(expected) >= 8:
            del expected[next(iter(expected))]
        expected[key] = (now[0] + ttl, {"n": step})

        assert list(store._entries) == list(expected), step
        for index in range(14):
            entry = expected.get(f"k{index}")
            live = entry[1] if entry and entry[0] > now[0] else None
            assert await store.get(f"k{index}") == live, step


async def test_the_memory_store_keeps_nothing_for_a_lifetime_with_no_entry() -> None:
    now = [0.0]
    store = MemoryDedupeStore(clock=lambda: now[0])
    for index in range(20):
        await store.put(f"k{index}", {"n": index}, 1.0 + index)
    now[0] = 50.0
    await store.put("last", {"n": 0}, 100.0)

    assert list(store._entries) == ["last"]
    assert list(store._keys_by_ttl) == [100.0]
