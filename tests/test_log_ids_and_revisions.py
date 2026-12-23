# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Studio text stays out of two log lines, and the revision map stays bounded."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from supervaizer import Account, JobFinalError, job_push
from supervaizer.common import ApiSuccess
from supervaizer.event import JobUpdatedEvent
from supervaizer.send_log import describe_failed_send

MARKER = "made-up-studio-text-9k3q"
URL = "https://studio.example.test/w/ws1/api/v1/ctrl-events/"


@pytest.fixture
def account(monkeypatch: pytest.MonkeyPatch) -> Account:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    return Account(
        workspace_id="ws1", api_key="k" * 20, api_url="https://studio.example.test"
    )


@pytest.fixture(autouse=True)
def clean_revisions() -> None:
    job_push._revisions.clear()


@pytest.mark.parametrize(
    "studio_id", [f"{MARKER} line\nFAKE LOG LINE", MARKER * 20, ["x"], 12345]
)
def test_the_success_line_holds_no_free_text_of_studio(studio_id: object) -> None:
    result = ApiSuccess("POST Event JOB_UPDATED sent", json.dumps({"id": studio_id}))

    assert MARKER not in result.log_message
    assert "\n" not in result.log_message
    assert "id_chars=" in result.log_message


def test_the_success_line_keeps_a_plain_id() -> None:
    result = ApiSuccess("sent", json.dumps({"id": "evt_123-A.b:c"}))

    assert result.log_message == "✅ sent : evt_123-A.b:c"
    assert result.id == "evt_123-A.b:c"


def test_a_protocol_error_line_holds_no_bytes_of_studio(account: Account) -> None:
    event = JobUpdatedEvent(job_id="job-1", account=account, cases=[], revision=1)
    error = httpx.RemoteProtocolError(f"illegal header line: {MARKER}" * 30)

    text = describe_failed_send(event, URL, {}, error)

    assert MARKER not in text
    assert "error=RemoteProtocolError" in text
    assert f"message_chars={len(str(error))}" in text


def test_the_revision_map_has_a_cap() -> None:
    for number in range(job_push._MAX_REVISIONS + 50):
        job_push.next_job_revision("u", "w", f"job-{number}")

    assert len(job_push._revisions) == job_push._MAX_REVISIONS
    assert ("u", "w", "job-0") not in job_push._revisions
    last = ("u", "w", f"job-{job_push._MAX_REVISIONS + 49}")
    assert last in job_push._revisions


def test_the_counter_still_rises_for_a_job_in_the_map() -> None:
    first = job_push.next_job_revision("u", "w", "job-a")
    second = job_push.next_job_revision("u", "w", "job-a")

    assert second > first


@pytest.mark.asyncio
async def test_a_stale_answer_entry_goes_when_the_job_ends(account: Account) -> None:
    key = (account.api_url, account.workspace_id, "job-7")
    with respx.mock(assert_all_called=False) as router:
        route = router.post(URL)
        route.respond(409, json={"code": "stale_revision", "current_revision": 99})
        await account.push_job_update("job-7", revision=4, cases=[])
        assert job_push._revisions[key] == 99
        route.respond(409, json={"code": "job_final", "final_status": "done"})
        with pytest.raises(JobFinalError):
            await account.push_job_update("job-7", revision=5, cases=[])

    assert key not in job_push._revisions


def test_an_entry_ahead_of_the_clock_is_not_evicted() -> None:
    job_push._raise_job_revision(("u", "w", "ahead"), 10**15)
    for number in range(job_push._MAX_REVISIONS + 50):
        job_push.next_job_revision("u", "w", f"job-{number}")

    assert job_push._revisions[("u", "w", "ahead")] == 10**15
    assert job_push.next_job_revision("u", "w", "ahead") == 10**15 + 1
