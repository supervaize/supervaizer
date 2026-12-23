# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The optional ``usage`` of a chat turn: wire form, limits and refusals."""

from __future__ import annotations

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx
from pydantic import ValidationError

from supervaizer import (
    Account,
    ChatMessageDetails,
    ChatMessageEvent,
    ChatModelUsage,
    ChatReply,
    ChatUsage,
)
from supervaizer.chat import (
    CHAT_USAGE_CASE_ID_MAX_CHARS,
    CHAT_USAGE_MAX_MODELS,
    CHAT_USAGE_MAX_TOKENS,
    CHAT_USAGE_TEXT_MAX_CHARS,
)

URL = "https://studio.example.test/w/ws1/api/v1/ctrl-events/"
JOB_ID = "job-7"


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


def sent_details(route: respx.Route, index: int = -1) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(route.calls[index].request.content)
    details: dict[str, Any] = body["details"]
    return details


def model_entry(**changes: Any) -> dict[str, Any]:
    return {
        "provider": "acme",
        "model": "acme-large",
        "input_tokens": 120,
        "output_tokens": 45,
    } | changes


def usage_fields(**changes: Any) -> dict[str, Any]:
    return {"case_id": "case-1", "models": [model_entry()]} | changes


def message_fields(**changes: Any) -> dict[str, Any]:
    return {"reply_to": "m-1", "message_id": "a-1", "text": "Hello"} | changes


def test_a_message_without_usage_keeps_its_wire_form(account: Account) -> None:
    event = ChatMessageEvent(JOB_ID, account, **message_fields())
    assert event.details == {
        "reply_to": "m-1",
        "message_id": "a-1",
        "text": "Hello",
        "status": "done",
    }
    assert "usage" not in event.details


def test_a_message_with_usage_carries_it_in_details(account: Account) -> None:
    usage = ChatUsage(
        case_id="case-1",
        models=[
            ChatModelUsage(**model_entry(cache_read_tokens=10, cache_write_tokens=0))
        ],
    )
    event = ChatMessageEvent(JOB_ID, account, **message_fields(usage=usage))
    assert event.details["usage"] == {
        "case_id": "case-1",
        "models": [
            {
                "provider": "acme",
                "model": "acme-large",
                "input_tokens": 120,
                "output_tokens": 45,
                "cache_read_tokens": 10,
                "cache_write_tokens": 0,
            }
        ],
    }
    assert event.details["text"] == "Hello"


def test_the_optional_fields_of_an_entry_are_left_out_when_not_set() -> None:
    entry = ChatModelUsage(**model_entry()).model_dump(mode="json")
    assert set(entry) == {"provider", "model", "input_tokens", "output_tokens"}


def test_a_turn_that_used_no_model_has_an_empty_list(account: Account) -> None:
    usage = ChatUsage(case_id="case-1", models=[])
    event = ChatMessageEvent(JOB_ID, account, **message_fields(usage=usage))
    assert event.details["usage"] == {"case_id": "case-1", "models": []}


@pytest.mark.parametrize("amount", ["0.0123", Decimal("0.0123"), 1])
def test_the_amount_travels_as_the_text_of_a_decimal(amount: Any) -> None:
    entry = ChatModelUsage(**model_entry(amount=amount, currency="USD"))
    wire = json.loads(entry.model_dump_json())
    assert isinstance(wire["amount"], str)
    assert Decimal(wire["amount"]) == Decimal(str(amount))
    assert wire["currency"] == "USD"


def test_the_amount_has_no_exponent_on_the_wire() -> None:
    entry = ChatModelUsage(**model_entry(amount=Decimal("1E+2"), currency="EUR"))
    assert entry.model_dump(mode="json")["amount"] == "100"


def test_an_amount_of_zero_is_valid() -> None:
    entry = ChatModelUsage(**model_entry(amount="0", currency="USD"))
    assert entry.model_dump(mode="json")["amount"] == "0"


@pytest.mark.parametrize(
    "changes",
    [
        {"input_tokens": -1},
        {"output_tokens": -1},
        {"cache_read_tokens": -1},
        {"cache_write_tokens": -1},
        {"input_tokens": CHAT_USAGE_MAX_TOKENS + 1},
        {"input_tokens": 1.5},
        {"input_tokens": None},
        {"output_tokens": None},
        {"provider": ""},
        {"model": ""},
        {"provider": "x" * (CHAT_USAGE_TEXT_MAX_CHARS + 1)},
        {"model": "x" * (CHAT_USAGE_TEXT_MAX_CHARS + 1)},
        {"amount": "0.5"},
        {"currency": "USD"},
        {"amount": "0.5", "currency": None},
        {"amount": None, "currency": "USD"},
        {"amount": "-0.01", "currency": "USD"},
        {"amount": "0.1234567", "currency": "USD"},
        {"amount": "1" * 13, "currency": "USD"},
        {"amount": "abc", "currency": "USD"},
        {"amount": "0.5", "currency": "usd"},
        {"amount": "0.5", "currency": "US"},
        {"amount": "0.5", "currency": "DOLLAR"},
    ],
)
def test_a_model_entry_that_breaks_a_rule_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ChatModelUsage(**model_entry(**changes))


@pytest.mark.parametrize(
    "missing", ["provider", "model", "input_tokens", "output_tokens"]
)
def test_a_model_entry_needs_its_required_fields(missing: str) -> None:
    entry = model_entry()
    del entry[missing]
    with pytest.raises(ValidationError):
        ChatModelUsage(**entry)


def test_the_limits_of_an_entry_are_valid() -> None:
    ChatModelUsage(
        **model_entry(
            provider="p" * CHAT_USAGE_TEXT_MAX_CHARS,
            model="m" * CHAT_USAGE_TEXT_MAX_CHARS,
            input_tokens=CHAT_USAGE_MAX_TOKENS,
            output_tokens=0,
            amount="999999999999.999999",
            currency="USD",
        )
    )


def test_usage_needs_a_case_id() -> None:
    with pytest.raises(ValidationError):
        ChatUsage(models=[])  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        ChatUsage(case_id="", models=[])


def test_usage_needs_the_list_of_models() -> None:
    with pytest.raises(ValidationError):
        ChatUsage(case_id="case-1")  # type: ignore[call-arg]


def test_the_case_id_and_the_list_have_limits() -> None:
    ChatUsage(case_id="c" * CHAT_USAGE_CASE_ID_MAX_CHARS, models=[])
    with pytest.raises(ValidationError):
        ChatUsage(case_id="c" * (CHAT_USAGE_CASE_ID_MAX_CHARS + 1), models=[])
    many = [model_entry() for _ in range(CHAT_USAGE_MAX_MODELS)]
    ChatUsage(case_id="case-1", models=many)
    with pytest.raises(ValidationError):
        ChatUsage(case_id="case-1", models=[*many, model_entry()])


def test_usage_with_awaiting_reply_true_is_refused_before_anything_is_sent(
    account: Account, studio: respx.Route
) -> None:
    with pytest.raises(ValidationError, match="ends the turn"):
        ChatMessageDetails(
            **message_fields(awaiting_reply=True, usage=usage_fields()),
        )
    with pytest.raises(ValidationError, match="ends the turn"):
        ChatMessageEvent(
            JOB_ID,
            account,
            **message_fields(awaiting_reply=True, usage=ChatUsage(**usage_fields())),
        )
    assert studio.call_count == 0


def test_a_question_without_usage_stays_valid(account: Account) -> None:
    event = ChatMessageEvent(JOB_ID, account, **message_fields(awaiting_reply=True))
    assert event.details["awaiting_reply"] is True
    assert "usage" not in event.details


@pytest.mark.parametrize("status", ["done", "stopped", "error"])
def test_usage_is_valid_for_each_status_of_the_last_message(
    account: Account, status: str
) -> None:
    text = "" if status != "done" else "Hello"
    event = ChatMessageEvent(
        JOB_ID,
        account,
        **message_fields(
            status=status, text=text, usage=ChatUsage(**usage_fields(models=[]))
        ),
    )
    assert event.details["status"] == status
    assert event.details["usage"]["case_id"] == "case-1"


@pytest.mark.asyncio
async def test_a_stopped_turn_sends_its_usage_to_studio(
    account: Account, studio: respx.Route
) -> None:
    usage = ChatUsage(**usage_fields())
    await account.push_chat_message(
        JOB_ID, **message_fields(text="Half", status="stopped", usage=usage)
    )
    details = sent_details(studio)
    assert details["status"] == "stopped"
    assert details["usage"]["models"][0]["input_tokens"] == 120


@pytest.mark.asyncio
async def test_a_failed_turn_sends_its_usage_to_studio(
    account: Account, studio: respx.Route
) -> None:
    usage = ChatUsage(
        case_id="case-1",
        models=[ChatModelUsage(**model_entry(amount="0.002", currency="USD"))],
    )
    await account.push_chat_message(
        JOB_ID, **message_fields(text="", status="error", usage=usage)
    )
    details = sent_details(studio)
    assert details["status"] == "error"
    assert details["usage"]["models"][0]["amount"] == "0.002"


@pytest.mark.asyncio
async def test_account_sends_a_message_without_usage_as_before(
    account: Account, studio: respx.Route
) -> None:
    await account.push_chat_message(JOB_ID, **message_fields())
    assert "usage" not in sent_details(studio)


def test_account_sends_usage_from_sync_code(
    account: Account, studio: respx.Route
) -> None:
    account.push_chat_message_sync(
        JOB_ID, **message_fields(usage=ChatUsage(**usage_fields()))
    )
    assert sent_details(studio)["usage"]["case_id"] == "case-1"


@pytest.mark.asyncio
async def test_a_reply_finishes_with_usage_through_the_account(
    account: Account, studio: respx.Route
) -> None:
    reply = ChatReply(account, JOB_ID, "m-1", "a-1")
    await reply.finish("Hello", usage=ChatUsage(**usage_fields()))
    assert sent_details(studio)["usage"]["models"][0]["model"] == "acme-large"


@pytest.mark.asyncio
async def test_a_reply_refuses_usage_on_a_question_and_sends_nothing(
    account: Account, studio: respx.Route
) -> None:
    reply = ChatReply(account, JOB_ID, "m-1", "a-1")
    with pytest.raises(ValidationError, match="ends the turn"):
        await reply.finish(
            "Which one?", awaiting_reply=True, usage=ChatUsage(**usage_fields())
        )
    assert studio.call_count == 0
