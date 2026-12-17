# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A failed send logs what identifies the event, never its payload text."""

from __future__ import annotations

import asyncio
import io
import json
import logging
from collections.abc import Callable
from types import SimpleNamespace
from typing import cast
from uuid import uuid4

import httpx
import pytest

from supervaizer import Account, account_service
from supervaizer.case import Case, CaseNodeUpdate
from supervaizer.channel.calls import CallRunner
from supervaizer.channel.event_sink import StudioEventSink
from supervaizer.channel.session import Session
from supervaizer.common import ApiError
from supervaizer.contracts import CaseSnapshot, StepSnapshot
from supervaizer.event import CaseUpdateEvent, Event, JobUpdatedEvent
from supervaizer.lifecycle import EntityStatus

from .test_secret_log_lines import sdk_log

__all__ = ["sdk_log"]

MARKER = "made-up-customer-text-7h2m"
REQUEST_ID = "req-4821"


def _echo(status: int) -> Callable[[httpx.Request], httpx.Response]:
    """Studio refuses, and its answer quotes the request."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            json={"code": "invalid_value", "detail": request.content.decode()},
            headers={"X-Request-ID": REQUEST_ID},
        )

    return handler


def _raises(
    error: type[httpx.TransportError],
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("transport failed", request=request)

    return handler


FAILURES = {
    "500": _echo(500),
    "400": _echo(400),
    "401": _echo(401),
    "409": _echo(409),
    "read_timeout": _raises(httpx.ReadTimeout),
    "read_error": _raises(httpx.ReadError),
    "connect_error": _raises(httpx.ConnectError),
}


@pytest.fixture(params=FAILURES)
def failure(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def studio(
    failure: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    transport = httpx.MockTransport(FAILURES[failure])
    for name, client in (
        ("_httpx_client", httpx.AsyncClient(transport=transport)),
        ("_sync_httpx_client", httpx.Client(transport=transport)),
    ):
        monkeypatch.setitem(account_service.__dict__, name, client)


def _job_updated(account: Account) -> Event:
    step = StepSnapshot(
        id="step-7", activity="operation", status="running", title=MARKER
    )
    return JobUpdatedEvent(
        job_id="job-1",
        account=account,
        cases=[CaseSnapshot(id="case-2", title=MARKER, steps=[step])],
        revision=3,
    )


def _case(account: Account) -> Case:
    return Case(
        id=str(uuid4()),
        job_id="job-1",
        account=account,
        status=EntityStatus.IN_PROGRESS,
        name="plain name",  # lifecycle lines print the name on each transition
        description=MARKER,
    )


def _case_update(account: Account) -> Event:
    update = CaseNodeUpdate(index=1, name=MARKER, payload={"question": MARKER})
    return CaseUpdateEvent(case=_case(account), update=update, account=account)


def _assert_clean(*texts: str) -> None:
    for text in texts:
        assert MARKER not in text


@pytest.mark.asyncio
@pytest.mark.usefixtures("studio")
@pytest.mark.parametrize("build", [_job_updated, _case_update])
@pytest.mark.parametrize("mode", ["async", "sync"])
async def test_a_failed_send_logs_no_payload_text(
    mode: str,
    build: Callable[[Account], Event],
    account_fixture: Account,
    sdk_log: io.StringIO,
    caplog: pytest.LogCaptureFixture,
) -> None:
    event = build(account_fixture)

    with pytest.raises(httpx.HTTPError) as failed:
        if mode == "async":
            await account_service.send_event(account_fixture, None, event)
        else:
            account_service.send_event_sync(account_fixture, None, event)

    _assert_clean(sdk_log.getvalue(), caplog.text, str(failed.value))


@pytest.mark.asyncio
@pytest.mark.usefixtures("studio")
async def test_a_failed_send_logs_what_identifies_the_event(
    failure: str,
    account_fixture: Account,
    sdk_log: io.StringIO,
) -> None:
    event = _job_updated(account_fixture)
    size = len(httpx.Request("POST", "https://x", json=event.payload).content)

    with pytest.raises(httpx.HTTPError) as failed:
        await account_service.send_event(account_fixture, None, event)

    log_text = sdk_log.getvalue()
    for part in (
        "type=JOB_UPDATED",
        "job=job-1",
        "cases=case-2",
        "steps=step-7",
        "revision=3",
        f"error={type(failed.value).__name__}",
        f"payload_bytes={size}",
    ):
        assert part in log_text
    if failure.isdigit():
        assert f"status={failure}" in log_text
        assert f"request_id='{REQUEST_ID}'" in log_text
        assert "code=invalid_value" in log_text


@pytest.mark.asyncio
@pytest.mark.usefixtures("studio")
async def test_a_failed_case_update_and_close_log_no_payload_text(
    account_fixture: Account,
    sdk_log: io.StringIO,
    caplog: pytest.LogCaptureFixture,
) -> None:
    case = _case(account_fixture)
    update = CaseNodeUpdate(name=MARKER, payload={"question": MARKER}, error=MARKER)

    with pytest.raises(httpx.HTTPError):
        await case.update(update)
    with pytest.raises(httpx.HTTPError):
        await case.request_human_input(CaseNodeUpdate(name=MARKER), MARKER)
    with pytest.raises(httpx.HTTPError):
        case.request_human_input_sync(CaseNodeUpdate(name=MARKER), MARKER)
    with pytest.raises(httpx.HTTPError):
        await case.close({"answer": MARKER})

    _assert_clean(sdk_log.getvalue(), caplog.text)


@pytest.mark.asyncio
@pytest.mark.usefixtures("studio")
async def test_a_failed_channel_event_logs_no_payload_text(
    account_fixture: Account,
    sdk_log: io.StringIO,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sink = StudioEventSink(account_fixture)
    sink.publish(
        "supervaizer.job.updated",
        {"agent_slug": "agent-1", "job_id": "job-1", "title": MARKER},
    )
    await asyncio.wait(set(sink._pending))

    assert sink.failed_event_count == 1
    assert "job=job-1" in sdk_log.getvalue()
    _assert_clean(sdk_log.getvalue(), caplog.text)


def test_the_text_of_an_api_error_holds_no_payload_or_response() -> None:
    request = httpx.Request("POST", "https://x")
    response = httpx.Response(400, json={"detail": MARKER}, request=request)
    error = ApiError(
        message="Error sending event",
        payload={"title": MARKER},
        exception=httpx.HTTPStatusError(
            "Client error", request=request, response=response
        ),
    )

    _assert_clean(str(error), repr(error), error.log_message)
    assert json.loads(str(error))["payload_bytes"] > 0
    assert error.payload == {"title": MARKER}
    assert error.dict["payload"] == {"title": MARKER}
    assert json.loads(error.json_return)["payload"] == {"title": MARKER}


@pytest.mark.asyncio
async def test_an_invalid_channel_frame_logs_no_frame_text(
    sdk_log: io.StringIO,
) -> None:
    session = Session.__new__(Session)
    session.calls = cast(CallRunner, SimpleNamespace(max_frame_bytes=1_000_000))
    session._socket = None  # the refusal has nowhere to go
    frame = {"type": "request", "id": "r-1", "body": MARKER}

    await session._handle(json.dumps(frame))

    assert "Invalid request frame" in sdk_log.getvalue()
    assert "body" in sdk_log.getvalue()
    _assert_clean(sdk_log.getvalue())


def test_the_answer_to_a_refused_consumption_report_is_cut(
    sdk_log: io.StringIO,
) -> None:
    request = httpx.Request("POST", "https://x")
    response = httpx.Response(400, json={"detail": "x" * 5000}, request=request)
    error = httpx.HTTPStatusError("refused", request=request, response=response)

    with pytest.raises(httpx.HTTPStatusError):
        account_service._handle_consumption_error("https://x", error)

    assert "x" * 400 in sdk_log.getvalue()
    assert "x" * 501 not in sdk_log.getvalue()


def _status_error(status: int, request_id: str) -> httpx.HTTPStatusError:
    """A refusal whose reason phrase and request id hold text of Studio."""
    request = httpx.Request("POST", "https://x")
    response = httpx.Response(
        status,
        headers={"X-Request-ID": request_id},
        request=request,
        extensions={"reason_phrase": MARKER.encode()},
    )
    with pytest.raises(httpx.HTTPStatusError) as failed:
        response.raise_for_status()
    assert MARKER in str(failed.value)
    return failed.value


@pytest.mark.parametrize("status", [302, 409, 503])
def test_a_status_error_logs_no_reason_phrase(
    status: int, account_fixture: Account, sdk_log: io.StringIO
) -> None:
    error = _status_error(status, REQUEST_ID)

    account_service._log_failed_send(
        _job_updated(account_fixture), "https://x", {}, error
    )
    with pytest.raises(httpx.HTTPStatusError) as raised:
        account_service._handle_consumption_error("https://x", error)

    assert raised.value is error
    log_text = sdk_log.getvalue()
    assert log_text.count("error=HTTPStatusError") == 2
    assert log_text.count(f"status={status}") == 2
    assert "message=" not in log_text
    _assert_clean(log_text)


@pytest.mark.parametrize(
    ("request_id", "shown"),
    [
        ("A" * 61 + "._-", f"request_id='{'A' * 61}._-'"),
        ("r" * 65, "request_id_chars=65"),
        ("see the log", "request_id_chars=11"),
        ("", "request_id_chars=0"),
    ],
    ids=["at the limit", "too long", "sentence", "empty"],
)
def test_the_log_holds_only_a_plain_request_id(
    request_id: str, shown: str, account_fixture: Account, sdk_log: io.StringIO
) -> None:
    error = _status_error(503, request_id)

    account_service._log_failed_send(
        _job_updated(account_fixture), "https://x", {}, error
    )
    with pytest.raises(httpx.HTTPStatusError):
        account_service._handle_consumption_error("https://x", error)

    assert sdk_log.getvalue().count(shown) == 2
