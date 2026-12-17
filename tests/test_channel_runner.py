# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``CallRunner`` and the memory store alone: flush, cancel, deadlines, expiry."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from supervaizer.channel import MemoryDedupeStore
from supervaizer.channel.calls import CallRunner, Sender
from supervaizer.channel.frames import RequestFrame

from .fake_controller import (
    AGENT_SLUG,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    HandlerLog,
    action_body,
    build_controller,
    signed_token,
)
from .fake_studio import until

pytestmark = pytest.mark.asyncio


def build_runner(send: Sender, store: Any = None) -> CallRunner:
    """A runner that is not ready yet, so no request reaches the controller."""
    return CallRunner(
        build_controller(HandlerLog()),
        store or MemoryDedupeStore(),
        send,
        asyncio.Event(),
    )


def build_registered_runner(send: Sender, store: Any) -> CallRunner:
    """A ready runner: the registration gave the audience and the agent id."""
    controller = build_controller(HandlerLog())
    controller.agents[0].server_agent_id = STUDIO_AGENT_ID
    controller.workspace_authorization = controller.workspace_authorization.model_copy(
        update={"audience": f"supervaizer-server:{STUDIO_SERVER_PK}"}
    )
    ready = asyncio.Event()
    ready.set()
    return CallRunner(controller, store, send, ready)


def request(deadline_ms: int) -> RequestFrame:
    return RequestFrame(
        type="request",
        id="req-1",
        deadline_ms=deadline_ms,
        workspace_authorization=signed_token("job.start"),
        body=action_body(),
    )


def waiting(*ids: str, late: tuple[str, ...] = ()) -> dict[str, Any]:
    now = asyncio.get_running_loop().time()
    return {
        request_id: ({"id": request_id}, now - 10 if request_id in late else now + 60)
        for request_id in ids
    }


class Recorder:
    def __init__(self, result: bool = True) -> None:
        self.result = result
        self.sent: list[tuple[str, float]] = []

    async def __call__(self, frame: str) -> bool:
        self.sent.append((json.loads(frame)["id"], asyncio.get_running_loop().time()))
        return self.result

    @property
    def ids(self) -> list[str]:
        return [request_id for request_id, _ in self.sent]


async def test_one_flush_sends_every_waiting_response() -> None:
    send = Recorder()
    runner = build_runner(send)
    runner._outbox = waiting("r1", "r2")
    await runner.flush()
    assert send.ids == ["r1", "r2"]
    assert runner._outbox == {}


async def test_a_flush_stops_at_the_first_failed_send() -> None:
    send = Recorder(result=False)
    runner = build_runner(send)
    runner._outbox = waiting("r1", "r2")
    await runner.flush()
    assert send.ids == ["r1"]
    assert set(runner._outbox) == {"r1", "r2"}


async def test_a_late_response_is_dropped_and_the_next_one_is_sent() -> None:
    send = Recorder()
    runner = build_runner(send)
    runner._outbox = waiting("r1", "r2", late=("r1",))
    await runner.flush()
    assert send.ids == ["r2"]
    assert runner._outbox == {}


async def test_two_flushes_at_once_send_each_response_once() -> None:
    gates = {request_id: asyncio.Event() for request_id in ("r1", "r2", "r3")}
    started: list[str] = []

    async def send(frame: str) -> bool:
        request_id = json.loads(frame)["id"]
        started.append(request_id)
        await gates[request_id].wait()
        return True

    runner = build_runner(send)
    runner._outbox = waiting("r1", "r2", "r3")
    first = asyncio.create_task(runner.flush())
    await until(lambda: started == ["r1"])
    second = asyncio.create_task(runner.flush())
    await until(lambda: started == ["r1", "r2"])
    # The first flush finds r2 taken, and goes on to r3.
    gates["r1"].set()
    await until(lambda: started == ["r1", "r2", "r3"])
    gates["r3"].set()
    await first
    gates["r2"].set()
    await second
    assert runner._outbox == {}


async def test_cancel_waits_until_the_calls_have_ended() -> None:
    ended: list[bool] = []
    reading = asyncio.Event()

    class SlowToCancel(MemoryDedupeStore):
        async def get(self, key: str) -> dict[str, Any] | None:
            reading.set()
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0.05)
                ended.append(True)
            return None

    runner = build_registered_runner(Recorder(), SlowToCancel())
    runner.submit(request(5000))
    await reading.wait()
    await runner.cancel()
    assert ended == [True]


async def test_the_response_deadline_is_the_request_budget() -> None:
    store = MemoryDedupeStore()
    key = [
        "request",
        "req-1",
        "supervaizer/action.invoke",
        "workspace-1",
        AGENT_SLUG,
        "job.start",
    ]
    await store.put(json.dumps(key), {"id": "rpc-1"}, 60)
    send = Recorder(result=False)
    runner = build_registered_runner(send, store)
    start = asyncio.get_running_loop().time()
    runner.submit(request(600_000))
    await until(lambda: send.sent)
    assert runner._outbox["req-1"][1] - start == pytest.approx(600, abs=0.3)


async def test_the_deadline_error_leaves_just_before_the_deadline() -> None:
    send = Recorder()
    runner = build_runner(send)
    start = asyncio.get_running_loop().time()
    runner.submit(request(3000))
    await until(lambda: send.sent)
    await runner.cancel()
    # A tenth of the budget, and at most 0.5 s, stays for the way back.
    assert 2.6 <= send.sent[0][1] - start < 3.0


async def test_a_short_deadline_is_not_rounded_up() -> None:
    send = Recorder()
    runner = build_runner(send)
    start = asyncio.get_running_loop().time()
    runner.submit(request(100))
    await until(lambda: send.sent)
    await runner.cancel()
    assert send.sent[0][1] - start < 0.5


async def test_a_stored_answer_expires_at_its_time_to_live() -> None:
    now = [0.0]
    store = MemoryDedupeStore(clock=lambda: now[0])
    await store.put("k", {"id": "1"}, 10)
    now[0] = 9.999
    assert await store.get("k") == {"id": "1"}
    now[0] = 10.0
    assert await store.get("k") is None
