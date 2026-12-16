# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A dedupe store that fails: no job may run twice."""

from __future__ import annotations

from typing import Any

import pytest
import respx

from supervaizer.channel import MemoryDedupeStore

from .fake_controller import HandlerLog, action_body, build_controller
from .fake_studio import FakeStudio, Running, mock_events

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


class BrokenStore(MemoryDedupeStore):
    async def get(self, key: str) -> dict[str, Any] | None:
        raise OSError("disk gone")


async def test_broken_dedupe_store_answers_an_error_and_runs_nothing() -> None:
    handler = HandlerLog()
    controller = build_controller(handler)
    async with (
        FakeStudio() as studio,
        Running(studio, controller, dedupe_store=BrokenStore()) as running,
    ):
        connection = await running.connection()
        await connection.request("req-1", action_body())
        response = await connection.response()

    assert (response["id"], response["body"]["id"]) == ("req-1", "rpc-1")
    assert response["body"]["error"]["data"] == {"code": "dedupe_store_failed"}
    assert handler.calls == []


class ReadOnlyStore(MemoryDedupeStore):
    async def put(self, key: str, response: dict[str, Any], ttl_seconds: float) -> None:
        raise OSError("disk full")


async def test_a_job_runs_once_when_the_store_cannot_write() -> None:
    handler = HandlerLog()
    async with (
        FakeStudio() as studio,
        Running(
            studio, build_controller(handler), dedupe_store=ReadOnlyStore()
        ) as running,
    ):
        connection = await running.connection()
        for request_id in ("req-1", "req-2"):
            await connection.request(request_id, action_body(idempotency_key="k-1"))
            response = await connection.response()
            assert response["body"]["result"]["status"] == "ok"
        await connection.request("req-1", action_body(idempotency_key="k-2"))
        repeated = await connection.response()

    assert repeated["body"]["result"]["status"] == "ok"
    assert handler.calls == ["job.start"]
