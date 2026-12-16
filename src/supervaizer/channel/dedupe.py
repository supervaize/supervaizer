# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Store of answered requests, so a repeated request does not run twice.

The channel keeps two kinds of keys: one per ``request.id`` for every request,
and one per ``idempotency_key`` for ``job.start`` only. The default store is in
memory and is lost when the process stops. A host that must not start a job
twice across restarts passes a durable ``DedupeStore``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, Protocol

# The contract asks for at least 120 s per request id.
REQUEST_TTL_SECONDS = 150.0
JOB_START_TTL_SECONDS = 24 * 3600.0


class DedupeStore(Protocol):
    """Keeps JSON-RPC responses by key until their time to live ends."""

    async def get(self, key: str) -> dict[str, Any] | None:
        """Return the stored response, or None when absent or expired."""

    async def put(self, key: str, response: dict[str, Any], ttl_seconds: float) -> None:
        """Store a response. ``response`` holds JSON types only."""


class MemoryDedupeStore:
    """In-memory ``DedupeStore``. It drops expired entries on each write."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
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
        self._entries[key] = (now + ttl_seconds, response)
