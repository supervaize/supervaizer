# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The socket: size limits, library version, redirects, a cancelled send."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import respx
import websockets
from websockets.asyncio.server import ServerConnection, serve

from supervaizer.channel import (
    ChannelDependencyError,
    ChannelError,
    MemoryDedupeStore,
    OutboundChannel,
)
from supervaizer.channel.calls import CallRunner
from supervaizer.channel.transport import load_websockets

from .fake_controller import HandlerLog, action_body, build_controller, signed_token
from .fake_studio import FakeConnection, FakeStudio, Running, mock_events, until, within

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


async def test_a_request_over_the_negotiated_limit_gets_an_error() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio(max_frame_bytes=4096) as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.next_frame("heartbeat")
        await send_padded_request(connection, 8192)
        refused = await connection.response()
        # The connection stays open, and a request inside the limit runs.
        await connection.request("req-2", action_body("job.sync"))
        answered = await connection.response()

    assert refused["id"] == "req-1"
    assert refused["body"]["id"] == "rpc-1"
    assert refused["body"]["error"]["data"] == {"code": "request_too_large"}
    assert answered["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.sync"]


async def test_a_message_over_the_hard_cap_closes_the_connection() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio(max_frame_bytes=16 * MIB) as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        connection = await running.connection()
        await connection.next_frame("heartbeat")
        await send_padded_request(connection, 16 * MIB)
        await until(lambda: connection.socket.close_code is not None)

    assert connection.socket.close_code == 1009
    assert handler.calls == []


async def test_a_welcome_over_the_hard_cap_is_refused() -> None:
    async with FakeStudio(max_frame_bytes=16 * MIB + 1) as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        with pytest.raises(ChannelError, match="max_frame_bytes"):
            await within(channel.run())

    assert studio.attempts == 1


async def test_an_old_websockets_is_refused_by_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(websockets, "__version__", "14.2")
    channel = OutboundChannel(
        build_controller(HandlerLog()), ws_url="ws://localhost:1/ws/controllers/"
    )
    with pytest.raises(ChannelDependencyError, match=r"15\.0 or later, found 14\.2"):
        await within(channel.run())


@pytest.mark.parametrize("version", ["15.0", "15.0.1"])
def test_websockets_15_is_accepted(
    monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    monkeypatch.setattr(websockets, "__version__", version)
    assert load_websockets() is websockets


async def test_a_redirect_is_not_followed() -> None:
    received: list[Any] = []

    async def elsewhere(socket: ServerConnection) -> None:
        received.append(socket.request)

    async with serve(elsewhere, "127.0.0.1", 0) as target, FakeStudio() as studio:
        port = next(iter(target.sockets)).getsockname()[1]
        studio.redirect_to = f"ws://127.0.0.1:{port}/"
        channel = OutboundChannel(
            build_controller(HandlerLog()),
            ws_url=studio.ws_url,
            delay=lambda attempt, code: 0.01,
        )
        task = asyncio.create_task(channel.run())
        await until(lambda: studio.attempts >= 2)
        channel.stop()
        await within(task)

    # The credential must not go to the host that a redirect names.
    assert received == []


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
