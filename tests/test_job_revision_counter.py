# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``Account.next_job_revision``: one revision counter per job of a process."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx

from supervaizer import Account, StaleRevisionResult, job_push

API_URL = "https://studio.example.test"
FAR_AHEAD = 2**60


def account(workspace_id: str = "ws1") -> Account:
    return Account(workspace_id=workspace_id, api_key="key", api_url=API_URL)


@pytest.fixture
def job_id() -> str:
    return f"job-{uuid4()}"


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router.post(f"{API_URL}/w/ws1/api/v1/ctrl-events/").mock(
            return_value=httpx.Response(
                409, json={"code": "stale_revision", "current_revision": FAR_AHEAD}
            )
        )


def test_each_revision_of_a_job_is_higher(
    job_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(job_push.time, "time_ns", lambda: 5_000_000_000)
    first = account().next_job_revision(job_id)

    assert [account().next_job_revision(job_id) for _ in range(2)] == [
        first + 1,
        first + 2,
    ]


def test_a_new_process_goes_on_from_the_clock(job_id: str) -> None:
    before = time.time_ns() // 1_000_000

    assert account().next_job_revision(job_id) >= before


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_a_stale_answer_raises_the_counter(
    studio: respx.Route, job_id: str, sync: bool
) -> None:
    pushed: dict[str, Any] = {"job_id": job_id, "revision": 4}
    if sync:
        result = account().push_job_update_sync(**pushed)
    else:
        result = await account().push_job_update(**pushed)

    assert isinstance(result, StaleRevisionResult)
    assert account().next_job_revision(job_id) == FAR_AHEAD + 1
    assert account("ws2").next_job_revision(job_id) < FAR_AHEAD


@pytest.mark.parametrize("blank", ["", "   "])
def test_a_revision_needs_a_job_id(blank: str) -> None:
    with pytest.raises(ValueError, match="job id"):
        account().next_job_revision(blank)
