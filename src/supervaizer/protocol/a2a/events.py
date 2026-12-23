# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""SSE event stream support for the Supervaizer v2 A2A controller."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any, Protocol

from ...controller_registry import Controller, resolve_controller

if TYPE_CHECKING:
    from ...server import Server


class DisconnectAware(Protocol):
    """The part of a web request that ``stream_events`` uses (FastAPI ``Request``)."""

    async def is_disconnected(self) -> bool: ...


A2A_EFFECT_EVENT = "supervaizer.effect"
DEFAULT_QUEUE_SIZE = 100
HEARTBEAT_SECONDS = 15.0


class SubscriberEventSink:
    """Event sink that fans each event out to the queues of its subscribers.

    ``Server`` uses one to feed the ``/a2a/events`` SSE stream. A ``Controller``
    can use one to expose the same stream without FastAPI.
    """

    def __init__(self) -> None:
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def publish(self, event: str, data: dict[str, Any]) -> None:
        payload = {"event": event, "data": data}
        for queue in tuple(self.subscribers):
            _enqueue_event(queue, payload)


def subscribe_events(
    server: Controller | Server,
    *,
    max_size: int = DEFAULT_QUEUE_SIZE,
) -> asyncio.Queue[dict[str, Any]]:
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max_size)
    subscribers = _event_subscribers(server)
    subscribers.add(queue)
    return queue


def unsubscribe_events(
    server: Controller | Server, queue: asyncio.Queue[dict[str, Any]]
) -> None:
    _event_subscribers(server).discard(queue)


def publish_event(
    server: Controller | Server, event: str, data: dict[str, Any]
) -> None:
    """Publish an event through the controller's sink (see ``Controller.publish_event``)."""
    resolve_controller(server).publish_event(event, data)


async def stream_events(
    server: Controller | Server,
    *,
    request: DisconnectAware | None = None,
) -> AsyncIterator[dict[str, str]]:
    queue = subscribe_events(server)
    try:
        yield _sse_event("supervaizer.connected", {"status": "connected"})
        while True:
            if request is not None and await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except TimeoutError:
                yield _sse_event("supervaizer.heartbeat", {"status": "ok"})
                continue
            yield _sse_event(event["event"], event["data"])
    finally:
        unsubscribe_events(server, queue)


def _event_subscribers(
    server: Controller | Server,
) -> set[asyncio.Queue[dict[str, Any]]]:
    sink = resolve_controller(server).event_sink
    if not isinstance(sink, SubscriberEventSink):
        raise TypeError(
            "Subscribing to events needs a SubscriberEventSink: pass "
            "event_sink=SubscriberEventSink() to Controller"
        )
    return sink.subscribers


def _enqueue_event(
    queue: asyncio.Queue[dict[str, Any]], payload: dict[str, Any]
) -> None:
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
    queue.put_nowait(payload)


def _sse_event(event: str, data: dict[str, Any]) -> dict[str, str]:
    return {"event": event, "data": json.dumps(data, default=str)}
