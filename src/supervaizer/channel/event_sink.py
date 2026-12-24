# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``EventSink`` that posts the events of a ``Controller`` to Studio over HTTPS."""

from __future__ import annotations

import asyncio
from typing import Any

from ..account import Account
from ..common import log
from ..contracts import EventType
from ..event import Event
from ..job_push import JobWorkspaceError
from .errors import require_secure_url

DEFAULT_MAX_PENDING = 1000


class StudioEventSink:
    """Posts each event to ``ctrl-events`` with the controller credential.

    ``publish`` returns at once: one background task per event posts in the
    order of publication, so a slow Studio never delays an action result. It
    needs a running event loop. A failed post is logged and counted in
    ``failed_event_count``; an event over ``max_pending`` is dropped, logged and
    counted in the same place. Nothing is retried: the sink is not an outbox.

    Call ``aclose`` before the loop stops. ``OutboundChannel.run`` does it for
    the sink of its controller.
    """

    def __init__(
        self, account: Account, *, max_pending: int = DEFAULT_MAX_PENDING
    ) -> None:
        require_secure_url(
            account.api_url,
            scheme="https",
            plain_scheme="http",
            name="account.api_url",
        )
        self.account = account
        self.max_pending = max_pending
        self.failed_event_count = 0
        self._pending: set[asyncio.Task[None]] = set()
        self._last: asyncio.Task[None] | None = None

    def publish(self, event: str, data: dict[str, Any]) -> None:
        loop = asyncio.get_running_loop()
        if len(self._pending) >= self.max_pending:
            self.failed_event_count += 1
            log.error(
                "[StudioEventSink] Event dropped: {} events already wait. type={}",
                self.max_pending,
                event,
            )
            return
        agent_slug = data.get("agent_slug")
        message = Event(
            type=EventType(event),
            account=self.account,
            source={"agent": agent_slug} if agent_slug else {},
            object_type="agent",
            details=data,
        )
        task = loop.create_task(self._post(self._last, message))
        self._last = task
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def aclose(self, timeout: float = 5.0) -> None:
        """Wait up to ``timeout`` for the posts, then cancel and count the rest."""
        if not self._pending:
            return
        _, late = await asyncio.wait(set(self._pending), timeout=timeout)
        for task in late:
            task.cancel()
        await asyncio.gather(*late, return_exceptions=True)
        if late:
            self.failed_event_count += len(late)
            log.error("[StudioEventSink] {} events were not sent at stop", len(late))

    async def _post(self, previous: asyncio.Task[None] | None, event: Event) -> None:
        if previous is not None:
            await asyncio.wait({previous})
        try:
            await self.account.send_event(sender=None, event=event)
        except JobWorkspaceError as error:
            # A job event type with no job workspace. The message holds the
            # method and the job id, no credential and no event data.
            self.failed_event_count += 1
            log.error(
                "[StudioEventSink] Event not sent: type={} error={} reason={}",
                event.type,
                type(error).__name__,
                error,
            )
        except Exception as error:
            self.failed_event_count += 1
            log.error(
                "[StudioEventSink] Event not sent: type={} error={}",
                event.type,
                type(error).__name__,
            )
