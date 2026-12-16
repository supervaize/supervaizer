# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A job push that Studio answers with 409 ``job_final`` or ``stale_revision``."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx
from pytest_mock import MockerFixture

from supervaizer import (
    Account,
    ApiError,
    ApiSuccess,
    JobFinalError,
    StaleRevisionResult,
    account_service,
    common,
    job_push,
)

API_KEY = "secret-api-key-1234567890"
URL = "https://studio.example.test/w/ws1/api/v1/ctrl-events/"
JOB_ID = "job-7"
PRIVATE = "private-case-name"
FINAL = {"code": "job_final", "final_status": "cancelled", "error_code": "SV-API-409"}
STALE = {"code": "stale_revision", "current_revision": 9, "error_code": "SV-API-409"}


@pytest.fixture
def account(monkeypatch: pytest.MonkeyPatch) -> Account:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    return Account(
        workspace_id="ws1", api_key=API_KEY, api_url="https://studio.example.test"
    )


@pytest.fixture
def studio() -> Iterator[respx.Route]:
    with respx.mock(assert_all_called=False) as router:
        yield router.post(URL)


class Logs:
    def __init__(self, mocker: MockerFixture) -> None:
        self.lines: list[tuple[str, str]] = []
        for module in (account_service, common, job_push):
            for level in ("debug", "info", "success", "warning", "error"):
                mocker.patch.object(module.log, level, self._record(level))

    def _record(self, level: str) -> Any:
        def record(message: str, *args: Any, **kwargs: Any) -> None:
            self.lines.append((level, message.format(*args) if args else message))

        return record

    def at(self, level: str) -> list[str]:
        return [line for found, line in self.lines if found == level]


@pytest.fixture
def logs(mocker: MockerFixture) -> Logs:
    return Logs(mocker)


async def push(account: Account, sync: bool, **kwargs: Any) -> Any:
    kwargs.setdefault("revision", 4)
    kwargs.setdefault("cases", [{"id": "case-1", "name": PRIVATE}])
    if sync:
        return account.push_job_update_sync(JOB_ID, **kwargs)
    return await account.push_job_update(JOB_ID, **kwargs)


def assert_clean(logs: Logs, *texts: str) -> None:
    """No ERROR line, no curl hint, no secret and no request body."""
    assert logs.at("error") == []
    for line in [line for _, line in logs.lines] + list(texts):
        assert "curl" not in line
        assert API_KEY not in line
        assert PRIVATE not in line


pytestmark = pytest.mark.asyncio
both = pytest.mark.parametrize("sync", [False, True], ids=["async", "sync"])


@both
async def test_job_final_raises_with_the_facts(
    account: Account, studio: respx.Route, logs: Logs, sync: bool
) -> None:
    studio.respond(409, json=FINAL)

    with pytest.raises(JobFinalError) as raised:
        await push(account, sync)

    error = raised.value
    assert (error.job_id, error.final_status, error.revision) == (
        JOB_ID,
        "cancelled",
        4,
    )
    assert not isinstance(error, httpx.HTTPError)
    assert str(error) == (
        "Job push rejected: code=job_final job_id=job-7 final_status=cancelled "
        "revision=4"
    )
    assert error.__suppress_context__
    assert logs.at("info") == [f"[Job push] {error}"]
    assert_clean(logs, str(error))


@pytest.mark.parametrize(
    ("body", "final_status"),
    [
        ({"code": "job_final"}, None),
        ({"code": "job_final", "final_status": "archived"}, "archived"),
    ],
    ids=["no error_code, no status", "unknown status"],
)
async def test_job_final_needs_only_the_status_and_the_code(
    account: Account,
    studio: respx.Route,
    body: dict[str, str],
    final_status: str | None,
) -> None:
    studio.respond(409, json=body)

    with pytest.raises(JobFinalError) as raised:
        await push(account, False, revision=None)

    assert raised.value.final_status == final_status
    assert raised.value.revision is None


@both
async def test_stale_revision_returns_a_result_and_the_run_goes_on(
    account: Account, studio: respx.Route, logs: Logs, sync: bool
) -> None:
    studio.respond(409, json=STALE)

    result = await push(account, sync)

    assert isinstance(result, StaleRevisionResult)
    assert (result.job_id, result.revision, result.current_revision) == (JOB_ID, 4, 9)
    assert studio.call_count == 1
    warning = (
        "[Job push] Dropped: code=stale_revision job_id=job-7 revision=4 "
        "current_revision=9"
    )
    assert logs.at("warning") == [warning]
    assert_clean(logs, str(result), repr(result), result.log_message)


async def test_a_host_that_reads_api_error_fields_keeps_working(
    account: Account, studio: respx.Route
) -> None:
    studio.respond(409, json=STALE)

    result = await push(account, False)

    assert not isinstance(result, ApiSuccess)
    assert isinstance(result, ApiError)
    assert result.message == "Job push dropped: Studio holds a newer revision"
    assert result.code == "409"
    assert result.url == URL
    assert result.payload is None
    assert result.detail == {
        "code": "stale_revision",
        "job_id": JOB_ID,
        "revision": 4,
        "current_revision": 9,
    }
    assert isinstance(result.exception, httpx.HTTPStatusError)
    assert result.dict["code"] == "409"
    assert result.dict["exception"]["response"] == STALE


@pytest.mark.parametrize("current", [None, "9", True, 9.5])
async def test_a_current_revision_that_is_no_integer_is_none(
    account: Account, studio: respx.Route, current: Any
) -> None:
    body: dict[str, Any] = {"code": "stale_revision"}
    if current is not None:
        body["current_revision"] = current
    studio.respond(409, json=body)

    result = await push(account, False)

    assert result.current_revision is None


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(409, text="Conflict"),
        httpx.Response(409, json=["job_final"]),
        httpx.Response(409, json={"error_code": "SV-API-409"}),
        httpx.Response(409, json={"code": "something_else"}),
        httpx.Response(400, json=FINAL),
        httpx.Response(500, json=STALE),
    ],
    ids=["text", "list", "no code", "other code", "400", "500"],
)
@both
async def test_every_other_answer_is_unchanged(
    account: Account,
    studio: respx.Route,
    logs: Logs,
    answer: httpx.Response,
    sync: bool,
) -> None:
    studio.mock(return_value=answer)

    with pytest.raises(httpx.HTTPStatusError):
        await push(account, sync)

    assert logs.at("error")


@pytest.mark.parametrize("answer", [FINAL, STALE], ids=["job_final", "stale"])
async def test_other_events_keep_the_http_error(
    account: Account, studio: respx.Route, answer: dict[str, Any]
) -> None:
    studio.respond(409, json=answer)

    with pytest.raises(httpx.HTTPStatusError):
        await account.request_job_refresh(JOB_ID)


async def test_a_connection_error_is_unchanged(
    account: Account, studio: respx.Route
) -> None:
    studio.mock(side_effect=httpx.ConnectError("down"))

    with pytest.raises(httpx.ConnectError):
        await push(account, False)
