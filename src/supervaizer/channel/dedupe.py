# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Store of answered requests, so a repeated request does not run twice.

The channel keeps two kinds of keys: one per ``request.id`` for every request,
and one per ``idempotency_key`` for ``job.start`` and ``job.message`` only. The
default store is in memory and is lost when the process stops. A host that must
not start a job or answer a message twice across restarts passes a durable
``DedupeStore``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol

from ..common import log

# The contract asks for at least 120 s per request id.
REQUEST_TTL_SECONDS = 150.0
JOB_START_TTL_SECONDS = 24 * 3600.0
JOB_MESSAGE_TTL_SECONDS = 24 * 3600.0
# The default store holds at most this many entries (see ``MemoryDedupeStore``).
DEFAULT_MAX_ENTRIES = 100_000


class DedupeStore(Protocol):
    """Keeps JSON-RPC responses by key until their time to live ends."""

    async def get(self, key: str) -> dict[str, Any] | None:
        """Return the stored response, or None when absent or expired."""

    async def put(self, key: str, response: dict[str, Any], ttl_seconds: float) -> None:
        """Store a response. ``response`` holds JSON types only."""


class MemoryDedupeStore:
    """In-memory ``DedupeStore``. It drops expired entries on each write.

    It holds at most ``max_entries`` (100,000 by default). When a write would
    pass that bound, the entries that were written first go, and the store logs
    one warning for each store. An evicted key can run again: a host that cannot
    accept that passes a durable ``DedupeStore``.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = DEFAULT_MAX_ENTRIES,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be 1 or more")
        self._clock = clock
        self._max_entries = max_entries
        self._warned = False
        self._entries: dict[str, tuple[float, dict[str, Any]]] = {}

    async def get(self, key: str) -> dict[str, Any] | None:
        entry = self._entries.get(key)
        if entry is None or entry[0] <= self._clock():
            return None
        return entry[1]

    async def put(self, key: str, response: dict[str, Any], ttl_seconds: float) -> None:
        now = self._clock()
        self._entries = {
            stored: entry for stored, entry in self._entries.items() if entry[0] > now
        }
        self._entries.pop(key, None)  # a rewrite counts as the newest write
        while len(self._entries) >= self._max_entries:
            del self._entries[next(iter(self._entries))]
            if not self._warned:
                self._warned = True
                log.warning(
                    "[Channel] The dedupe store holds {} entries and drops the "
                    "oldest. A repeat of a dropped key runs again.",
                    self._max_entries,
                )
        self._entries[key] = (now + ttl_seconds, response)
