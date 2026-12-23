# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""How a connection or ``run()`` ends: close codes, refused handshake, stop."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
import respx

from supervaizer.channel import (
    ChannelCredentialRejected,
    ChannelStopReason,
    ChannelVersionRejected,
    OutboundChannel,
)

from .fake_controller import HandlerLog, action_body, build_controller
from .fake_studio import FakeStudio, Running, mock_events, until, within

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    # A channel that connects registers: no test may reach a real host.
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


async def test_close_4401_stops_and_raises() -> None:
    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.close(4401)
        with pytest.raises(ChannelCredentialRejected):
            await within(task)

    assert studio.attempts == 1


async def test_close_4409_stops_without_a_new_connection() -> None:
    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.close(4409)
        assert await within(task) is ChannelStopReason.REPLACED

    assert studio.attempts == 1


async def test_close_4426_raises_with_the_versions_of_welcome() -> None:
    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.close(4426, "update required")
        with pytest.raises(ChannelVersionRejected) as error:
            await within(task)

    assert error.value.min_client_version == "1.0.0"
    assert error.value.latest_client_version == "9.0.0"
    assert "update required" in str(error.value)


@pytest.mark.parametrize(
    ("code", "expected"),
    [(4426, ChannelVersionRejected), (4401, ChannelCredentialRejected)],
)
async def test_final_close_before_welcome(code: int, expected: type[Exception]) -> None:
    async with FakeStudio() as studio:
        studio.close_before_welcome = code
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        with pytest.raises(expected) as error:
            await within(channel.run())

    assert getattr(error.value, "min_client_version", None) is None
    assert studio.attempts == 1


@pytest.mark.parametrize("status", [401, 403])
async def test_refused_handshake_is_final(status: int) -> None:
    async with FakeStudio() as studio:
        studio.reject_status = status
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        with pytest.raises(ChannelCredentialRejected):
            await within(channel.run())

    assert studio.attempts == 1


async def test_server_error_on_handshake_is_retried_with_backoff() -> None:
    attempts: list[int] = []

    def delay(attempt: int, code: int | None) -> float:
        attempts.append(attempt)
        return 0.001

    async with FakeStudio() as studio:
        studio.reject_status = 503
        controller = build_controller(HandlerLog())
        async with Running(studio, controller, delay=delay) as running:
            await until(lambda: len(attempts) >= 3)
            studio.reject_status = None
            await running.connection()

    assert attempts[:3] == [0, 1, 2]


async def test_stop_lets_the_running_call_answer_and_leaves_no_task() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with FakeStudio() as studio:
        before = asyncio.all_tasks()
        channel = OutboundChannel(
            build_controller(handler), ws_url=studio.ws_url, stop_grace_seconds=2.0
        )
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.request("req-1", action_body())
        await until(lambda: handler.calls)
        channel.stop()
        await asyncio.sleep(0.05)
        await connection.request("req-2", action_body("job.sync"))
        refused = await connection.response()
        handler.release.set()
        answered = await connection.response()
        assert await within(task) is ChannelStopReason.STOPPED
        await until(lambda: connection.socket.state.name == "CLOSED")
        await until(lambda: not (asyncio.all_tasks() - before))

    assert refused["body"]["error"]["data"] == {"code": "controller_stopping"}
    assert answered["id"] == "req-1"
    assert connection.socket.close_code == 1000


async def test_stop_cancels_a_call_that_does_not_end() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with FakeStudio() as studio:
        before = asyncio.all_tasks()
        channel = OutboundChannel(
            build_controller(handler), ws_url=studio.ws_url, stop_grace_seconds=0.05
        )
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.request("req-1", action_body())
        await until(lambda: handler.calls)
        channel.stop()
        await within(task)
        await until(lambda: not (asyncio.all_tasks() - before))


async def test_stop_during_the_backoff_wait() -> None:
    async with FakeStudio() as studio:
        studio.reject_status = 503
        channel = OutboundChannel(
            build_controller(HandlerLog()),
            ws_url=studio.ws_url,
            delay=lambda attempt, code: 30.0,
        )
        task = asyncio.create_task(channel.run())
        await until(lambda: studio.attempts)
        channel.stop()
        assert await within(task) is ChannelStopReason.STOPPED


async def test_cancelling_run_leaves_no_task() -> None:
    async with FakeStudio() as studio:
        before = asyncio.all_tasks()
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.next_frame("heartbeat")
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await within(task)
        await until(lambda: not (asyncio.all_tasks() - before))
        assert not channel.connected
