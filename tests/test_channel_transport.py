# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The socket: the negotiated frame limit, and a send that is cancelled."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import respx

from supervaizer.channel import MemoryDedupeStore
from supervaizer.channel.calls import CallRunner

from .fake_controller import HandlerLog, action_body, build_controller, signed_token
from .fake_studio import FakeConnection, FakeStudio, Running, mock_events, until

pytestmark = pytest.mark.asyncio

MIB = 1024 * 1024


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


async def send_padded_request(connection: FakeConnection, size: int) -> None:
    frame = {
        "type": "request",
        "id": "req-1",
        "deadline_ms": 5000,
        "workspace_authorization": signed_token("job.start"),
        "body": action_body(),
    }
    # JSON allows the trailing spaces: the frame grows and stays valid.
    await connection.socket.send(json.dumps(frame) + " " * size)


async def test_a_larger_negotiated_limit_accepts_a_larger_request() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio(max_frame_bytes=16 * MIB) as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.next_frame("heartbeat")
        await send_padded_request(connection, 9 * MIB)  # over the 8 MiB default
        response = await connection.response()

    assert response["body"]["result"]["status"] == "ok"


async def test_a_smaller_negotiated_limit_refuses_a_larger_request() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio(max_frame_bytes=4096) as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.next_frame("heartbeat")
        await send_padded_request(connection, 8192)
        await until(lambda: connection.socket.close_code is not None)

    assert connection.socket.close_code == 1009
    assert handler.calls == []


async def test_a_cancelled_send_keeps_the_response() -> None:
    sent: list[str] = []
    blocked = asyncio.Event()

    async def send(frame: str) -> bool:
        if not blocked.is_set():
            blocked.set()
            await asyncio.Event().wait()  # backpressure: it never returns
        sent.append(frame)
        return True

    runner = CallRunner(
        build_controller(HandlerLog()), MemoryDedupeStore(), send, asyncio.Event()
    )
    deadline = asyncio.get_running_loop().time() + 5
    runner._outbox["req-1"] = ({"jsonrpc": "2.0", "id": "rpc-1"}, deadline)
    flush = asyncio.create_task(runner.flush())
    await blocked.wait()
    flush.cancel()
    await asyncio.gather(flush, return_exceptions=True)
    await runner.flush()

    assert [json.loads(frame)["id"] for frame in sent] == ["req-1"]
