# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``connected`` and ``wait_connected``: the public sign of a welcomed channel."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
import respx

from supervaizer.channel import (
    ChannelDependencyError,
    ChannelError,
    client,
)

from .fake_controller import HandlerLog, build_controller
from .fake_studio import FakeStudio, Running, mock_events, until, within

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


async def test_wait_connected_returns_after_the_welcome() -> None:
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        channel = running.channel
        assert not channel.connected
        await within(channel.wait_connected())
        assert channel.connected
        # A connected channel answers at once.
        await asyncio.wait_for(channel.wait_connected(), 0.001)

    assert not channel.connected


async def test_wait_connected_does_not_return_before_the_welcome() -> None:
    async with FakeStudio() as studio:
        studio.mute_welcome = True
        async with Running(studio, build_controller(HandlerLog())) as running:
            await until(lambda: studio.attempts)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(running.channel.wait_connected(), 0.2)
            assert not running.channel.connected
            assert running.channel._session._waiters == set()


async def test_wait_connected_waits_again_after_a_lost_connection() -> None:
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        connection = await running.connection()
        await within(running.channel.wait_connected())
        studio.mute_welcome = True
        await connection.close(1011)
        await until(lambda: not running.channel.connected)
        waiting = asyncio.create_task(running.channel.wait_connected())
        await until(lambda: studio.attempts >= 2)
        assert not waiting.done()
        studio.mute_welcome = False
        # The muted attempt has no end of its own: close it from the client side.
        running.channel.stop()
        with pytest.raises(ChannelError, match="ended before the channel connected"):
            await within(waiting)


async def test_wait_connected_returns_after_a_reconnect() -> None:
    async with (
        FakeStudio() as studio,
        Running(
            studio, build_controller(HandlerLog()), delay=lambda *_: 0.2
        ) as running,
    ):
        connection = await running.connection()
        await within(running.channel.wait_connected())
        await connection.close(1011)
        await until(lambda: not running.channel.connected)

        await within(running.channel.wait_connected())

        assert running.channel.connected
        assert studio.attempts == 2


async def test_wait_connected_raises_when_run_ends_first() -> None:
    async with FakeStudio() as studio:
        studio.reject_status = 401
        async with Running(studio, build_controller(HandlerLog())) as running:
            with pytest.raises(ChannelError, match="ended before the channel"):
                await within(running.channel.wait_connected())


async def test_wait_connected_raises_without_websockets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing() -> Any:
        raise ChannelDependencyError("websockets is not installed")

    async with FakeStudio() as studio:
        channel = Running(studio, build_controller(HandlerLog())).channel
        monkeypatch.setattr(client, "load_websockets", missing)
        waiting = asyncio.create_task(channel.wait_connected())
        await asyncio.sleep(0)
        with pytest.raises(ChannelDependencyError):
            await channel.run()
        with pytest.raises(ChannelError, match="ended before the channel"):
            await within(waiting)
