# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The chat capability, the chat input and the answers that carry an error."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from supervaizer import (
    ActionRequest,
    ActionResult,
    ChatCapability,
    ChatMessage,
    EventType,
    chat_busy_result,
    read_chat_message,
    read_chat_stop,
)
from supervaizer.contracts import AgentCapabilities, build_agent_registration

CHAT_ACTIONS = ["job.start", "job.message"]


def registration(**kwargs: Any) -> Any:
    return build_agent_registration(
        agent_slug="chatty", display_name="Chatty", a2ui_catalog_version="t", **kwargs
    )


def request(**input: Any) -> ActionRequest:
    return ActionRequest(
        request_id="r1",
        actor={"user_id": "u1"},
        workspace={"id": "w1"},
        mission_id="m1",
        agent_slug="chatty",
        surface="job.message",
        action="job.message",
        job_id="job-1",
        idempotency_key="msg:m-1",
        input=input,
    )


def test_the_capability_defaults_and_bounds() -> None:
    capability = ChatCapability()
    assert (capability.max_message_chars, capability.streams) == (16_000, True)
    assert ChatCapability(max_message_chars=1).max_message_chars == 1
    assert ChatCapability(max_message_chars=64_000).max_message_chars == 64_000
    for bad in (0, -1, 64_001):
        with pytest.raises(ValidationError):
            ChatCapability(max_message_chars=bad)


def test_the_event_types_are_the_wire_names() -> None:
    assert EventType.CHAT_DELTA.value == "supervaizer.chat.delta"
    assert EventType.CHAT_MESSAGE.value == "supervaizer.chat.message"


@pytest.mark.parametrize("actions", [CHAT_ACTIONS, ["job.message", "job.start"]])
def test_chat_with_both_actions_is_valid(actions: list[str]) -> None:
    capabilities = registration(actions=actions, chat={}).capabilities
    assert capabilities.chat == ChatCapability()


def test_chat_accepts_declared_action_objects_and_the_stop_action() -> None:
    capabilities = registration(
        actions=[
            {"id": "job.start", "mutating": True},
            {"id": "job.message", "mutating": True, "scope": "job"},
            {"id": "job.message.stop", "mutating": True, "scope": "job"},
        ],
        chat=ChatCapability(max_message_chars=500, streams=False),
    ).capabilities
    assert capabilities.chat is not None
    assert (capabilities.chat.max_message_chars, capabilities.chat.streams) == (
        500,
        False,
    )


@pytest.mark.parametrize(
    ("actions", "missing"),
    [
        ([], "job.start, job.message"),
        (["job.start"], "job.message"),
        (["job.message"], "job.start"),
        (["job.start", "job.message.stop"], "job.message"),
    ],
)
def test_chat_without_its_actions_is_refused_and_names_them(
    actions: list[str], missing: str
) -> None:
    with pytest.raises(ValueError, match=f"missing: {missing} "):
        registration(actions=actions, chat={})
    with pytest.raises(ValueError, match="capabilities.chat requires"):
        AgentCapabilities(actions=actions, chat=ChatCapability())  # type: ignore[arg-type]


def test_a_registration_without_chat_is_unchanged_on_the_wire() -> None:
    built = registration(actions=["job.start", "job.sync"])
    dumped = built.model_dump(mode="json")
    assert "chat" not in dumped["capabilities"]
    assert built.capabilities.chat is None
    # An old registration, read as Studio and old agents send it.
    revived = type(built).model_validate(dumped)
    assert revived.capabilities.chat is None
    assert revived.model_dump(mode="json") == dumped


def test_a_chat_registration_round_trips() -> None:
    built = registration(actions=CHAT_ACTIONS, chat={"max_message_chars": 900})
    dumped = built.model_dump(mode="json")
    assert dumped["capabilities"]["chat"] == {
        "max_message_chars": 900,
        "streams": True,
    }
    assert type(built).model_validate(dumped).model_dump(mode="json") == dumped
    assert dumped["supervaizer_contract_version"] == 2


def test_the_message_of_a_person_is_read_from_the_input() -> None:
    message = read_chat_message(request(message={"id": "m-1", "text": "Hello"}))
    assert message == ChatMessage(id="m-1", text="Hello")


@pytest.mark.parametrize(
    "input",
    [
        {},
        {"message": "Hello"},
        {"message": {"id": "m-1"}},
        {"message": {"id": "", "text": "Hello"}},
        {"message": {"id": "m-1", "text": ""}},
        {"message": {"id": "m-1", "text": "x" * 64_001}},
    ],
)
def test_a_missing_or_invalid_message_raises_a_value_error(
    input: dict[str, Any],
) -> None:
    with pytest.raises(ValueError):
        read_chat_message(request(**input))


def test_a_missing_message_says_what_is_expected() -> None:
    with pytest.raises(ValueError) as caught:
        read_chat_message(request())
    assert str(caught.value) == "input.message is missing: it must be {'id', 'text'}"


def test_the_message_limit_comes_from_the_capability() -> None:
    capability = ChatCapability(max_message_chars=5)
    assert read_chat_message(request(message={"id": "m", "text": "12345"}), capability)
    with pytest.raises(ValueError, match="over max_message_chars=5"):
        read_chat_message(request(message={"id": "m", "text": "123456"}), capability)


def test_an_error_about_a_message_does_not_quote_its_text() -> None:
    secret = "my-private-question " + "x" * 64_001
    with pytest.raises(ValidationError) as caught:
        read_chat_message(request(message={"id": "m-1", "text": secret}))
    assert "my-private-question" not in str(caught.value)
    with pytest.raises(ValueError) as too_long:
        read_chat_message(
            request(message={"id": "m", "text": "my-private-question"}),
            ChatCapability(max_message_chars=3),
        )
    assert "my-private-question" not in str(too_long.value)


def test_the_stop_input_names_the_message() -> None:
    assert read_chat_stop(request(message_id="m-1")) == "m-1"
    for bad in ({}, {"message_id": ""}):
        with pytest.raises(ValueError):
            read_chat_stop(request(**bad))


def test_chat_busy_has_one_wire_form() -> None:
    assert chat_busy_result().model_dump(mode="json", exclude_none=True) == {
        "status": "error",
        "effects": [],
        "errors": [{"code": "chat.busy", "message": "The agent is still answering"}],
    }
    assert chat_busy_result("Wait").errors[0]["message"] == "Wait"


# The answers that exist before the `errors` field: their wire form must not move.


def wire(result: ActionResult) -> dict[str, Any]:
    return result.model_dump(mode="json", exclude_none=True)


def test_the_stale_answer_keeps_its_wire_form() -> None:
    # `stale_run` is a declared top-level field of ActionResult, next to `status`.
    assert wire(ActionResult.stale()) == {
        "status": "ok",
        "effects": [],
        "stale_run": True,
    }


def test_a_plain_answer_has_no_errors_key() -> None:
    assert wire(ActionResult(status="ok")) == {"status": "ok", "effects": []}
    assert wire(ActionResult(status="error")) == {"status": "error", "effects": []}


def test_the_idempotency_conflict_answer_keeps_its_wire_form() -> None:
    # Before `errors` was declared, an agent sent it as an undeclared extra field.
    conflict = {
        "status": "error",
        "errors": [{"code": "idempotency_conflict", "message": "Different input"}],
        "replay_safety": {"strictly_idempotent_response": True},
    }
    dumped = wire(ActionResult.model_validate(conflict))
    assert dumped["status"] == "error"
    assert dumped["errors"] == conflict["errors"]
    assert dumped["replay_safety"]["strictly_idempotent_response"] is True
    assert dumped["effects"] == []


def test_errors_of_any_shape_still_pass() -> None:
    # Declared as a plain list so that an answer that worked before still works.
    result = ActionResult.model_validate({"status": "error", "errors": ["x", 3]})
    assert wire(result)["errors"] == ["x", 3]
