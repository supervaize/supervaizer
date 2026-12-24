# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Chat agents: the message of a person, the streamed reply and its limits.

A chat agent declares ``capabilities.chat``. One thread is one job. The thread
starts with ``job.start`` and takes each later message with ``job.message``;
both carry ``input.message = {"id", "text"}``. The agent answers ``ok`` at once
and sends its reply as ``supervaizer.chat.delta`` events and one
``supervaizer.chat.message`` event. See ``docs/2026_12_CHAT_AGENTS.md``.

Nothing here logs the text of a message.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

import httpx
from pydantic import ConfigDict, Field, field_serializer, model_validator

from .common import ApiResult, log
from .contracts import (
    BILLING_DECIMAL_MAX_DIGITS,
    BILLING_DECIMAL_PLACES,
    CHAT_BUSY_CODE,
    CHAT_MESSAGE_MAX_CHARS,
    ActionRequest,
    ActionResult,
    ChatCapability,
    ContractModel,
    _is_none,
)

if TYPE_CHECKING:
    from .account import Account

CHAT_DELTA_MAX_CHARS = 2000
CHAT_DELTA_MIN_INTERVAL_SECONDS = 0.25
ChatMessageStatus = Literal["done", "stopped", "error"]

# Limits of the `usage` of a turn (see docs/2026_12_CHAT_AGENTS.md).
CHAT_USAGE_TEXT_MAX_CHARS = 200  # provider, model
CHAT_USAGE_CASE_ID_MAX_CHARS = 128
CHAT_USAGE_MAX_MODELS = 32
CHAT_USAGE_MAX_TOKENS = 2**53 - 1  # the largest integer that JSON carries exactly


def _is_false(value: bool) -> bool:
    return not value


# A validation error of these models must not quote the text of a message.
_HIDE_INPUT = ConfigDict(hide_input_in_errors=True)


class ChatMessage(ContractModel):
    """The message of a person: `input.message` of `job.start` and `job.message`."""

    model_config = _HIDE_INPUT

    id: str = Field(min_length=1, description="Studio message id.")
    text: str = Field(min_length=1, max_length=CHAT_MESSAGE_MAX_CHARS)


class ChatStopInput(ContractModel):
    """`input` of `job.message.stop`: the message whose turn stops."""

    message_id: str = Field(min_length=1)


class ChatDeltaDetails(ContractModel):
    """`details` of `supervaizer.chat.delta`. `source.job` holds the job id."""

    model_config = _HIDE_INPUT

    reply_to: str = Field(min_length=1, description="Id of the message of the person.")
    message_id: str = Field(min_length=1, description="Id of the message of the agent.")
    seq: int = Field(ge=1, description="1, 2, 3 ... for one `message_id`.")
    text: str = Field(
        min_length=1,
        max_length=CHAT_DELTA_MAX_CHARS,
        description="The new part of the text only.",
    )


class ChatModelUsage(ContractModel):
    """The usage of one model in one turn: an entry of `ChatUsage.models`."""

    provider: str = Field(
        min_length=1,
        max_length=CHAT_USAGE_TEXT_MAX_CHARS,
        description="The provider id that the host gives.",
    )
    model: str = Field(
        min_length=1,
        max_length=CHAT_USAGE_TEXT_MAX_CHARS,
        description="The model id that the host gives.",
    )
    input_tokens: int = Field(
        ge=0,
        le=CHAT_USAGE_MAX_TOKENS,
        description="Input tokens. The cache tokens are not inside this count.",
    )
    output_tokens: int = Field(ge=0, le=CHAT_USAGE_MAX_TOKENS)
    cache_read_tokens: int | None = Field(
        default=None, ge=0, le=CHAT_USAGE_MAX_TOKENS, exclude_if=_is_none
    )
    cache_write_tokens: int | None = Field(
        default=None, ge=0, le=CHAT_USAGE_MAX_TOKENS, exclude_if=_is_none
    )
    amount: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=BILLING_DECIMAL_MAX_DIGITS,
        decimal_places=BILLING_DECIMAL_PLACES,
        exclude_if=_is_none,
        description=(
            "The money that the host gives for this model, sent as the text of a "
            "decimal such as '0.012300'. Only together with `currency`."
        ),
    )
    currency: str | None = Field(
        default=None,
        pattern=r"^[A-Z]{3}$",
        exclude_if=_is_none,
        description="ISO 4217 code of `amount`, for example USD.",
    )

    @model_validator(mode="after")
    def _amount_comes_with_currency(self) -> ChatModelUsage:
        if (self.amount is None) != (self.currency is None):
            raise ValueError("amount and currency go together: set both or neither")
        return self

    @field_serializer("amount")
    def _amount_as_text(self, value: Decimal | None) -> str | None:
        # Plain digits, never an exponent: format(Decimal("1E+2"), "f") is "100".
        return None if value is None else format(value, "f")


class ChatUsage(ContractModel):
    """The usage of one turn: `usage` of the message that ends the turn."""

    case_id: str = Field(
        min_length=1,
        max_length=CHAT_USAGE_CASE_ID_MAX_CHARS,
        description=(
            "Id of the case of the turn, the one that the agent pushes in "
            "`supervaizer.job.updated`."
        ),
    )
    models: list[ChatModelUsage] = Field(
        max_length=CHAT_USAGE_MAX_MODELS,
        description="One entry for each model of the turn, subagents included.",
    )


class ChatMessageDetails(ContractModel):
    """`details` of `supervaizer.chat.message`. `source.job` holds the job id."""

    model_config = _HIDE_INPUT

    reply_to: str = Field(min_length=1, description="Id of the message of the person.")
    message_id: str = Field(min_length=1, description="Id of the message of the agent.")
    text: str = Field(
        max_length=CHAT_MESSAGE_MAX_CHARS,
        description="The full text. It may be empty when a turn stops or fails.",
    )
    status: ChatMessageStatus = "done"
    awaiting_reply: bool = Field(
        default=False,
        exclude_if=_is_false,
        description=(
            "True when the agent asks the person and the turn stays open: the "
            "next message of the person answers it. Omitted when false."
        ),
    )
    usage: ChatUsage | None = Field(
        default=None,
        exclude_if=_is_none,
        description=(
            "The usage of the turn. Only on the message that ends the turn "
            "(`awaiting_reply` false), for every status. Omitted when not set."
        ),
    )

    @model_validator(mode="after")
    def _usage_only_on_the_last_message(self) -> ChatMessageDetails:
        if self.usage is not None and self.awaiting_reply:
            raise ValueError(
                "usage goes on the message that ends the turn: it cannot come "
                "with awaiting_reply true"
            )
        return self


def read_chat_message(
    request: ActionRequest, capability: ChatCapability | None = None
) -> ChatMessage:
    """Read `input.message` of a `job.start` or `job.message` request.

    Raises:
        ValueError: when the message is missing or invalid, or longer than
            ``capability.max_message_chars``. The error text holds no message text.
    """
    raw = request.input.get("message")
    if not isinstance(raw, dict):
        raise ValueError("input.message is missing: it must be {'id', 'text'}")
    message = ChatMessage.model_validate(raw)
    if capability is not None and len(message.text) > capability.max_message_chars:
        raise ValueError(
            f"input.message.text is {len(message.text)} characters, over "
            f"max_message_chars={capability.max_message_chars}"
        )
    return message


def read_chat_stop(request: ActionRequest) -> str:
    """Return `input.message_id` of a `job.message.stop` request.

    Raises:
        ValueError: when it is missing or blank.
    """
    return ChatStopInput.model_validate(request.input).message_id


def chat_busy_result(
    message: str = "The agent is still answering",
) -> ActionResult:
    """The answer to a `job.message` while a turn runs: `error` with `chat.busy`.

    The wire form is
    ``{"status": "error", "effects": [], "errors": [{"code": "chat.busy", "message": ...}]}``.
    """
    return ActionResult(
        status="error", errors=[{"code": CHAT_BUSY_CODE, "message": message}]
    )


class ChatReply:
    """Send one reply of the agent: its deltas, then its final message.

    ``delta`` collects text and sends at most one event every 250 ms, with at
    most 2,000 characters. The rest waits for a later call. ``finish`` sends the
    full text, so text that was never sent as a delta is not lost.

    A delta that fails does not end the turn: the reply stops streaming, logs
    one warning without text, and ``finish`` repairs the text in Studio.
    ``finish`` raises when it fails: call it again with the same ``message_id``.
    A ``JobFinalError`` (the job has ended) always passes to the caller.

    Await each call: concurrent sends can arrive out of order, and Studio drops a
    delta whose ``seq`` is not the next one.

    ``workspace`` is the slug of the workspace of the job: pass
    ``account.job_workspace(request)``. An outbound controller needs it. An HTTP
    controller gets None only for a request that names no workspace, and then
    posts to the workspace of its account.
    """

    def __init__(
        self,
        account: Account,
        job_id: str,
        reply_to: str,
        message_id: str | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        workspace: str | None = None,
    ) -> None:
        self.account = account
        self.job_id = job_id
        self.workspace = workspace
        self.reply_to = reply_to
        self.message_id = message_id or str(uuid.uuid4())
        self.seq = 0
        self.failed_delta_count = 0
        self._clock = clock
        self._pending = ""
        self._last_sent: float | None = None
        self._streaming = True

    async def delta(self, text: str) -> bool:
        """Add text. Return True when an event was sent."""
        self._pending += text
        if not self._streaming or not self._pending or not self._due():
            return False
        chunk, self._pending = (
            self._pending[:CHAT_DELTA_MAX_CHARS],
            self._pending[CHAT_DELTA_MAX_CHARS:],
        )
        self._last_sent = self._clock()
        try:
            await self.account.push_chat_delta(
                self.job_id,
                reply_to=self.reply_to,
                message_id=self.message_id,
                seq=self.seq + 1,
                text=chunk,
                **self._scope(),
            )
        except httpx.HTTPError as error:
            self._streaming = False
            self.failed_delta_count += 1
            log.warning(
                "[Chat] A delta was not sent, so the reply stops streaming: "
                "job_id={} message_id={} error={}",
                self.job_id,
                self.message_id,
                type(error).__name__,
            )
            return False
        self.seq += 1
        return True

    async def finish(
        self,
        text: str,
        *,
        status: ChatMessageStatus = "done",
        awaiting_reply: bool = False,
        usage: ChatUsage | None = None,
    ) -> ApiResult:
        """Send the final message of the reply with the full text.

        ``usage`` is the usage of the turn. Give it on the message that ends the
        turn, for every status; it is refused with ``awaiting_reply`` true.
        """
        self._pending = ""
        # `usage` goes only when set: a call without it is the call of before.
        extra: dict[str, Any] = {} if usage is None else {"usage": usage}
        return await self.account.push_chat_message(
            self.job_id,
            reply_to=self.reply_to,
            message_id=self.message_id,
            text=text,
            status=status,
            awaiting_reply=awaiting_reply,
            **extra | self._scope(),
        )

    def _scope(self) -> dict[str, str]:
        # The workspace goes only when set: a reply without it is the one of before.
        return {} if self.workspace is None else {"workspace": self.workspace}

    def _due(self) -> bool:
        return (
            self._last_sent is None
            or self._clock() - self._last_sent >= CHAT_DELTA_MIN_INTERVAL_SECONDS
        )


__all__ = [
    "CHAT_DELTA_MAX_CHARS",
    "CHAT_DELTA_MIN_INTERVAL_SECONDS",
    "ChatDeltaDetails",
    "ChatMessage",
    "ChatMessageDetails",
    "ChatModelUsage",
    "ChatReply",
    "ChatStopInput",
    "ChatUsage",
    "chat_busy_result",
    "read_chat_message",
    "read_chat_stop",
]
