# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The chat events: payload, limits, sending and the lines that they log."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx
from pydantic import ValidationError
from pytest_mock import MockerFixture

from supervaizer import (
    Account,
    ChatDeltaDetails,
    ChatDeltaEvent,
    ChatMessageDetails,
    ChatMessageEvent,
    JobFinalError,
    account_service,
)
from supervaizer.send_log import describe_failed_send

URL = "https://studio.example.test/w/ws1/api/v1/ctrl-events/"
JOB_ID = "job-7"
SECRET = "my-private-question"


@pytest.fixture
def account(monkeypatch: pytest.MonkeyPatch) -> Account:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    return Account(
        workspace_id="ws1", api_key="key-123456", api_url="https://studio.example.test"
    )


@pytest.fixture
def studio() -> Iterator[respx.Route]:
    with respx.mock(assert_all_called=False) as router:
        yield router.post(URL).mock(return_value=httpx.Response(200, json={"id": "e1"}))


def sent(route: respx.Route, index: int = -1) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(route.calls[index].request.content)
    return body


def delta_fields(**changes: Any) -> dict[str, Any]:
    return {
        "reply_to": "m-1",
        "message_id": "a-1",
        "seq": 1,
        "text": "Hel",
    } | changes


def message_fields(**changes: Any) -> dict[str, Any]:
    return {
        "reply_to": "m-1",
        "message_id": "a-1",
        "text": "Hello",
    } | changes


def test_a_delta_has_the_wire_shape(account: Account) -> None:
    event = ChatDeltaEvent(JOB_ID, account, **delta_fields())
    assert event.payload == {
        "source": {"job": JOB_ID},
        "workspace": "ws1",
        "event_type": "supervaizer.chat.delta",
        "object_type": "job",
        "details": {"reply_to": "m-1", "message_id": "a-1", "seq": 1, "text": "Hel"},
    }


def test_a_message_has_the_wire_shape_and_omits_awaiting_reply_when_false(
    account: Account,
) -> None:
    event = ChatMessageEvent(JOB_ID, account, **message_fields())
    assert event.payload["event_type"] == "supervaizer.chat.message"
    assert event.payload["source"] == {"job": JOB_ID}
    assert event.payload["object_type"] == "job"
    assert event.details == {
        "reply_to": "m-1",
        "message_id": "a-1",
        "text": "Hello",
        "status": "done",
    }


def test_a_message_that_asks_the_person_says_so(account: Account) -> None:
    event = ChatMessageEvent(
        JOB_ID, account, **message_fields(awaiting_reply=True, text="Which one?")
    )
    assert event.details["awaiting_reply"] is True
    assert event.details["status"] == "done"


@pytest.mark.parametrize("status", ["done", "stopped", "error"])
def test_a_message_can_end_empty_when_the_turn_stops_or_fails(
    account: Account, status: str
) -> None:
    event = ChatMessageEvent(JOB_ID, account, **message_fields(text="", status=status))
    assert event.details["text"] == ""
    assert event.details["status"] == status


@pytest.mark.parametrize(
    "changes",
    [
        {"text": ""},
        {"text": "x" * 2001},
        {"seq": 0},
        {"reply_to": ""},
        {"message_id": ""},
    ],
)
def test_a_delta_over_its_limits_is_refused(
    account: Account, changes: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        ChatDeltaEvent(JOB_ID, account, **delta_fields(**changes))


def test_a_delta_at_its_limits_is_valid(account: Account) -> None:
    ChatDeltaEvent(JOB_ID, account, **delta_fields(text="x" * 2000, seq=1))


@pytest.mark.parametrize(
    "changes",
    [
        {"text": "x" * 64_001},
        {"status": "finished"},
        {"reply_to": ""},
        {"message_id": ""},
    ],
)
def test_a_message_over_its_limits_is_refused(
    account: Account, changes: dict[str, Any]
) -> None:
    with pytest.raises(ValidationError):
        ChatMessageEvent(JOB_ID, account, **message_fields(**changes))


def test_a_message_at_its_limit_is_valid(account: Account) -> None:
    ChatMessageEvent(JOB_ID, account, **message_fields(text="x" * 64_000))


@pytest.mark.parametrize("job_id", ["", "  "])
def test_a_blank_job_id_is_refused(account: Account, job_id: str) -> None:
    with pytest.raises(ValueError, match="Studio job id"):
        ChatDeltaEvent(job_id, account, **delta_fields())
    with pytest.raises(ValueError, match="Studio job id"):
        ChatMessageEvent(job_id, account, **message_fields())


def test_a_validation_error_does_not_quote_the_text() -> None:
    for model, fields in (
        (ChatDeltaDetails, delta_fields(text=SECRET + "x" * 2000)),
        (ChatMessageDetails, message_fields(text=SECRET + "x" * 64_000)),
    ):
        with pytest.raises(ValidationError) as caught:
            model(**fields)
        assert SECRET not in str(caught.value)


@pytest.mark.asyncio
async def test_account_sends_a_delta_and_a_message(
    account: Account, studio: respx.Route
) -> None:
    await account.push_chat_delta(JOB_ID, **delta_fields())
    await account.push_chat_message(JOB_ID, **message_fields(awaiting_reply=True))

    assert sent(studio, 0)["event_type"] == "supervaizer.chat.delta"
    assert sent(studio, 0)["details"]["seq"] == 1
    assert sent(studio, 1)["event_type"] == "supervaizer.chat.message"
    assert sent(studio, 1)["details"]["awaiting_reply"] is True
    assert sent(studio, 1)["source"] == {"job": JOB_ID}


def test_account_sends_from_sync_code(account: Account, studio: respx.Route) -> None:
    account.push_chat_delta_sync(JOB_ID, **delta_fields())
    account.push_chat_message_sync(JOB_ID, **message_fields(status="stopped"))

    assert [sent(studio, i)["event_type"] for i in (0, 1)] == [
        "supervaizer.chat.delta",
        "supervaizer.chat.message",
    ]
    assert sent(studio)["details"]["status"] == "stopped"


@pytest.mark.asyncio
async def test_a_chat_event_needs_no_revision_on_an_outbound_account(
    account: Account, studio: respx.Route
) -> None:
    account.require_job_revision()
    await account.push_chat_message(JOB_ID, workspace="ws1", **message_fields())
    assert "revision" not in sent(studio)["details"]


@pytest.mark.asyncio
async def test_local_mode_sends_nothing(
    account: Account, studio: respx.Route, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    await account.push_chat_delta(JOB_ID, **delta_fields())
    assert studio.call_count == 0


@pytest.mark.parametrize("push", ["delta", "message"])
@pytest.mark.asyncio
async def test_job_final_on_a_chat_event_raises_job_final_error(
    account: Account, studio: respx.Route, push: str
) -> None:
    studio.mock(
        return_value=httpx.Response(
            409, json={"code": "job_final", "final_status": "completed"}
        )
    )
    with pytest.raises(JobFinalError) as caught:
        if push == "delta":
            await account.push_chat_delta(JOB_ID, **delta_fields())
        else:
            await account.push_chat_message(JOB_ID, **message_fields())
    assert (caught.value.job_id, caught.value.final_status) == (JOB_ID, "completed")
    assert caught.value.revision is None


@pytest.mark.asyncio
async def test_another_409_on_a_chat_event_is_a_plain_http_error(
    account: Account, studio: respx.Route
) -> None:
    studio.mock(
        return_value=httpx.Response(
            409, json={"code": "stale_revision", "current_revision": 9}
        )
    )
    with pytest.raises(httpx.HTTPStatusError):
        await account.push_chat_message(JOB_ID, **message_fields())


@pytest.mark.asyncio
async def test_a_failed_chat_send_logs_no_text(
    account: Account, studio: respx.Route, mocker: MockerFixture
) -> None:
    studio.mock(return_value=httpx.Response(500, text=f"echo {SECRET}"))
    lines: list[str] = []
    for level in ("debug", "info", "success", "warning", "error"):
        mocker.patch.object(
            account_service.log,
            level,
            side_effect=lambda text, *a, **k: lines.append(str(text)),
        )
    with pytest.raises(httpx.HTTPStatusError) as caught:
        await account.push_chat_message(JOB_ID, **message_fields(text=SECRET))
    event = ChatMessageEvent(JOB_ID, account, **message_fields(text=SECRET))
    text = describe_failed_send(event, URL, event.payload, caught.value)
    assert SECRET not in text
    assert f"job={JOB_ID}" in text
    assert not any(SECRET in line for line in lines)


@pytest.mark.asyncio
async def test_a_delta_does_not_log_a_success_line(
    account: Account, studio: respx.Route, mocker: MockerFixture
) -> None:
    success = mocker.patch.object(account_service.log, "success")
    await account.push_chat_delta(JOB_ID, **delta_fields())
    assert success.call_count == 0
    await account.push_chat_message(JOB_ID, **message_fields())
    assert success.call_count == 1
