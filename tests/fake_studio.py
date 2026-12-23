# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A fake Studio written from the controller channel contract, version 1.

The WebSocket side is a real ``websockets`` server on localhost. The HTTPS side
(``ctrl-events``) is a ``respx`` mock, so the SDK account client runs unchanged.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any, Self

import httpx
import respx
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from supervaizer.channel import OutboundChannel
from supervaizer.controller_registry import Controller

from .fake_controller import (
    AGENT_SLUG,
    CREDENTIAL,
    EVENTS_URL,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    signed_token,
)

TIMEOUT = 5.0


async def within(awaitable: Any, timeout: float = TIMEOUT) -> Any:
    return await asyncio.wait_for(awaitable, timeout)


async def until(predicate: Callable[[], Any], timeout: float = TIMEOUT) -> None:
    async def poll() -> None:
        while not predicate():
            await asyncio.sleep(0.005)

    await within(poll(), timeout)


def handshake_response(request: httpx.Request) -> httpx.Response:
    """Answer ``ctrl-events`` like Studio: a registration gets the handshake."""
    event = json.loads(request.content)
    answer: dict[str, Any] = {"id": "event-1"}
    if event["event_type"] == "server.register":
        answer["supervaizer_handshake"] = {
            "workspace_authorization": {
                "audience": f"supervaizer-server:{STUDIO_SERVER_PK}",
                "agents": [{"id": STUDIO_AGENT_ID, "slug": AGENT_SLUG}],
            }
        }
    return httpx.Response(201, json=answer)


def mock_events(router: respx.MockRouter) -> respx.Route:
    return router.post(EVENTS_URL).mock(side_effect=handshake_response)


def events_of(route: respx.Route, event_type: str) -> list[dict[str, Any]]:
    events = [json.loads(call.request.content) for call in route.calls]
    return [event for event in events if event["event_type"] == event_type]


class FakeConnection:
    def __init__(self, socket: ServerConnection, hello: dict[str, Any]) -> None:
        self.socket = socket
        self.hello = hello
        self.headers = socket.request.headers if socket.request else {}
        self.frames: list[dict[str, Any]] = []
        self._read: set[int] = set()

    async def request(
        self,
        request_id: str,
        body: dict[str, Any],
        *,
        token: str | None = None,
        deadline_ms: int = 5000,
    ) -> None:
        if token is None:
            token = signed_token("job.start", "job.sync")
        await self.socket.send(
            json.dumps({
                "type": "request",
                "id": request_id,
                "deadline_ms": deadline_ms,
                "workspace_authorization": token,
                "body": body,
            })
        )

    async def next_frame(self, frame_type: str) -> dict[str, Any]:
        """Return the next frame of ``frame_type`` that was not read yet."""

        def unread() -> list[int]:
            return [
                index
                for index, frame in enumerate(self.frames)
                if frame["type"] == frame_type and index not in self._read
            ]

        await until(unread)
        index = unread()[0]
        self._read.add(index)
        return self.frames[index]

    async def response(self) -> dict[str, Any]:
        return await self.next_frame("response")

    def count(self, frame_type: str) -> int:
        return sum(frame["type"] == frame_type for frame in self.frames)

    async def close(self, code: int, reason: str = "") -> None:
        await self.socket.close(code, reason)


class FakeStudio:
    def __init__(self, **welcome: Any) -> None:
        self.welcome: dict[str, Any] = {
            "type": "welcome",
            "session_id": "session-1",
            "heartbeat_s": 20,
            "max_frame_bytes": 8 * 1024 * 1024,
            "min_client_version": "1.0.0",
            "latest_client_version": "9.0.0",
        } | welcome
        self.connections: asyncio.Queue[FakeConnection] = asyncio.Queue()
        self.attempts = 0
        self.reject_status: int | None = None
        self.close_before_welcome: int | None = None
        self.mute_welcome = False
        self.redirect_to: str | None = None

    async def __aenter__(self) -> Self:
        # A server logs the received credential at DEBUG. This one is not under test.
        quiet = logging.getLogger("fake_studio")
        quiet.setLevel(logging.WARNING)
        self._server = await serve(
            self._serve,
            "127.0.0.1",
            0,
            process_request=self._handshake,
            logger=quiet,
        )
        port = next(iter(self._server.sockets)).getsockname()[1]
        self.ws_url = f"ws://127.0.0.1:{port}/ws/controllers/"
        return self

    async def __aexit__(self, *_: object) -> None:
        self._server.close()
        await within(self._server.wait_closed())

    def _handshake(self, socket: ServerConnection, request: Any) -> Any:
        self.attempts += 1
        if self.redirect_to is not None:
            response = socket.respond(302, "moved\n")
            response.headers["Location"] = self.redirect_to
            return response
        if self.reject_status is not None:
            return socket.respond(self.reject_status, "no\n")
        if request.headers.get("Authorization") != f"Bearer {CREDENTIAL}":
            return socket.respond(401, "bad credential\n")
        return None

    async def _serve(self, socket: ServerConnection) -> None:
        connection = None
        try:
            hello = json.loads(await socket.recv())
            if self.close_before_welcome is not None:
                await socket.close(self.close_before_welcome, "refused")
                return
            if self.mute_welcome:
                await socket.wait_closed()
                return
            await socket.send(json.dumps(self.welcome))
            connection = FakeConnection(socket, hello)
            self.connections.put_nowait(connection)
            async for message in socket:
                connection.frames.append(json.loads(message))
        except ConnectionClosed:
            return

    async def connection(self) -> FakeConnection:
        return await within(self.connections.get())


class Running:
    """``async with`` a channel that runs; on exit it must stop cleanly."""

    def __init__(
        self, studio: FakeStudio, controller: Controller, **kwargs: Any
    ) -> None:
        kwargs.setdefault("delay", lambda attempt, code: 0.01)
        kwargs.setdefault("stop_grace_seconds", 1.0)
        self.channel = OutboundChannel(controller, ws_url=studio.ws_url, **kwargs)
        self.studio = studio

    async def __aenter__(self) -> Self:
        self.task = asyncio.create_task(self.channel.run())
        return self

    async def __aexit__(self, exc_type: object, *_: object) -> None:
        if not self.task.done():
            self.channel.stop()
        if exc_type is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            return
        await within(asyncio.gather(self.task, return_exceptions=True))

    async def connection(self) -> FakeConnection:
        """The next connection, or the error that ended ``run()``."""
        waiter = asyncio.ensure_future(self.studio.connections.get())
        done, _ = await asyncio.wait(
            {waiter, self.task}, timeout=TIMEOUT, return_when=asyncio.FIRST_COMPLETED
        )
        if waiter in done:
            return waiter.result()
        waiter.cancel()
        if self.task in done:
            raise AssertionError(f"run() ended: {self.task.result()!r}")
        raise AssertionError("The channel did not connect")
