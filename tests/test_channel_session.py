# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""One connection: kept responses, registration, backoff, unusual frames."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import respx
from websockets.exceptions import ConnectionClosedError

from supervaizer.channel import ChannelVersionRejected, OutboundChannel, session

from .fake_controller import HandlerLog, action_body, build_controller, signed_token
from .fake_studio import (
    FakeStudio,
    Running,
    events_of,
    mock_events,
    until,
    within,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


class Attempts:
    """A ``delay`` that records the attempt number of each reconnect."""

    def __init__(self) -> None:
        self.seen: list[int] = []

    def __call__(self, attempt: int, code: int | None) -> float:
        self.seen.append(attempt)
        return 0.01


async def test_a_call_that_ends_while_disconnected_answers_after_reconnect() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(
            studio, build_controller(handler), delay=lambda attempt, code: 0.5
        ) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body("job.sync"))
        await until(lambda: handler.calls)
        await connection.close(1012)
        await until(lambda: not running.channel.connected)
        handler.release.set()
        await until(lambda: not running.channel._calls._tasks)
        again = await running.connection()
        response = await again.response()

    assert response["id"] == "req-1"
    assert response["body"]["result"]["status"] == "ok"


async def test_a_send_that_finds_the_connection_closed_is_not_counted() -> None:
    class ClosedSocket:
        async def send(self, frame: str) -> None:
            raise ConnectionClosedError(None, None)

    channel = OutboundChannel(
        build_controller(HandlerLog()), ws_url="ws://localhost:1/ws/controllers/"
    )
    channel._session._socket = ClosedSocket()
    # True would drop the response: the runner keeps only what was not sent.
    assert await channel._session.send("frame") is False


async def test_the_registration_carries_the_environment(
    studio_events: respx.Route,
) -> None:
    async with (
        FakeStudio() as studio,
        Running(
            studio, build_controller(HandlerLog()), environment="staging"
        ) as running,
    ):
        await running.connection()
        await until(lambda: events_of(studio_events, "server.register"))

    event = events_of(studio_events, "server.register")[0]
    assert event["details"]["environment"] == "staging"


async def test_a_studio_that_sends_no_welcome_is_tried_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(session, "WELCOME_TIMEOUT_SECONDS", 0.05)
    async with FakeStudio() as studio:
        studio.mute_welcome = True
        async with Running(studio, build_controller(HandlerLog())):
            await until(lambda: studio.attempts >= 2)


async def test_the_backoff_starts_again_after_a_registration() -> None:
    delay = Attempts()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog()), delay=delay) as running,
    ):
        connection = await running.connection()
        await until(lambda: running.channel._session.ready.is_set())
        await asyncio.sleep(0.05)
        await connection.close(1001)
        await running.connection()

    assert delay.seen == [0]


async def test_the_backoff_grows_while_registration_does_not_end(
    studio_events: respx.Route,
) -> None:
    async def hang(request: Any) -> Any:
        await asyncio.Event().wait()

    studio_events.mock(side_effect=hang)
    delay = Attempts()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog()), delay=delay) as running,
    ):
        for _ in range(2):
            await (await running.connection()).close(1001)
        await running.connection()

    assert delay.seen == [0, 1]


async def test_a_connection_ends_only_after_its_tasks_ended(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ended: list[bool] = []
    ended_at_reconnect: list[bool] = []

    async def slow_to_cancel(*args: Any) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.1)
            ended.append(True)

    def delay(attempt: int, code: int | None) -> float:
        ended_at_reconnect.append(bool(ended))
        return 0.01

    monkeypatch.setattr(session, "register", slow_to_cancel)
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog()), delay=delay) as running,
    ):
        await (await running.connection()).close(1001)
        await until(lambda: ended_at_reconnect)

    assert ended_at_reconnect == [True]


async def test_the_reason_of_an_early_version_refusal_reaches_the_host() -> None:
    async with FakeStudio() as studio:
        studio.close_before_welcome = 4426
        async with Running(studio, build_controller(HandlerLog())) as running:
            with pytest.raises(ChannelVersionRejected, match="refused"):
                await within(asyncio.shield(running.task))


async def test_frames_that_are_not_requests_are_ignored() -> None:
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        connection = await running.connection()
        for frame in ([1], {"type": "ping", "id": "ping-1"}):
            await connection.socket.send(json.dumps(frame))
        await connection.request("req-1", action_body("job.sync"))
        response = await connection.response()

    assert response["id"] == "req-1"
    assert connection.count("response") == 1
    assert studio.attempts == 1


async def test_a_request_with_a_body_that_is_not_an_object_is_refused() -> None:
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        connection = await running.connection()
        frame = {"type": "request", "id": "req-1", "deadline_ms": 5000, "body": "x"}
        await connection.socket.send(json.dumps(frame))
        response = await connection.response()

    assert response["id"] == "req-1"
    assert response["body"]["id"] is None
    assert response["body"]["error"]["data"] == {"code": "invalid_request_frame"}


async def test_a_request_of_exactly_max_frame_bytes_is_accepted() -> None:
    message = json.dumps({
        "type": "request",
        "id": "req-1",
        "deadline_ms": 5000,
        "workspace_authorization": signed_token("job.sync"),
        "body": action_body("job.sync"),
    })
    async with (
        FakeStudio(max_frame_bytes=len(message.encode())) as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        connection = await running.connection()
        await connection.socket.send(message)
        response = await connection.response()

    assert response["body"]["result"]["status"] == "ok"
