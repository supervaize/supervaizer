# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``ChatReply``: ordering, rate, chunking and what a failure does."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from supervaizer import ChatReply, ChatUsage, JobFinalError
from supervaizer.chat import CHAT_DELTA_MAX_CHARS

SECRET = "my-private-answer"


class FakeAccount:
    """Records the chat sends; ``fail`` makes the next sends raise."""

    def __init__(self) -> None:
        self.deltas: list[dict[str, Any]] = []
        self.messages: list[dict[str, Any]] = []
        self.fail: Exception | None = None

    async def push_chat_delta(self, job_id: str, **fields: Any) -> str:
        if self.fail is not None:
            raise self.fail
        self.deltas.append({"job_id": job_id, **fields})
        return "ok"

    async def push_chat_message(self, job_id: str, **fields: Any) -> str:
        if self.fail is not None:
            raise self.fail
        self.messages.append({"job_id": job_id, **fields})
        return "ok"


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def make(account: FakeAccount, clock: Clock, message_id: str | None = "a-1") -> Any:
    return ChatReply(account, "job-1", "m-1", message_id, clock=clock)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_first_delta_goes_at_once_with_seq_1() -> None:
    account, clock = FakeAccount(), Clock()
    reply = make(account, clock)

    assert await reply.delta("Hel") is True

    assert account.deltas == [
        {
            "job_id": "job-1",
            "reply_to": "m-1",
            "message_id": "a-1",
            "seq": 1,
            "text": "Hel",
        }
    ]


@pytest.mark.asyncio
async def test_text_inside_250_ms_is_joined_into_the_next_delta() -> None:
    account, clock = FakeAccount(), Clock()
    reply = make(account, clock)
    await reply.delta("A")
    clock.now += 0.1
    assert await reply.delta("B") is False
    clock.now += 0.149
    assert await reply.delta("C") is False
    clock.now += 0.001
    assert await reply.delta("D") is True

    assert [(d["seq"], d["text"]) for d in account.deltas] == [(1, "A"), (2, "BCD")]


@pytest.mark.asyncio
async def test_a_long_text_goes_in_chunks_of_2000_one_per_interval() -> None:
    account, clock = FakeAccount(), Clock()
    reply = make(account, clock)
    await reply.delta("x" * 4500)
    assert [len(d["text"]) for d in account.deltas] == [CHAT_DELTA_MAX_CHARS]
    clock.now += 0.25
    await reply.delta("")
    clock.now += 0.25
    await reply.delta("")
    clock.now += 0.25
    await reply.delta("")

    assert [(d["seq"], len(d["text"])) for d in account.deltas] == [
        (1, 2000),
        (2, 2000),
        (3, 500),
    ]


@pytest.mark.asyncio
async def test_an_empty_delta_sends_nothing() -> None:
    account, clock = FakeAccount(), Clock()
    reply = make(account, clock)
    assert await reply.delta("") is False
    assert account.deltas == []


@pytest.mark.asyncio
async def test_finish_sends_the_full_text_and_drops_what_still_waits() -> None:
    account, clock = FakeAccount(), Clock()
    reply = make(account, clock)
    await reply.delta("Hel")
    await reply.delta("lo")  # waits: inside 250 ms
    await reply.finish("Hello", awaiting_reply=True)
    clock.now += 1
    await reply.delta("")

    assert len(account.deltas) == 1
    assert account.messages == [
        {
            "job_id": "job-1",
            "reply_to": "m-1",
            "message_id": "a-1",
            "text": "Hello",
            "status": "done",
            "awaiting_reply": True,
        }
    ]


@pytest.mark.asyncio
async def test_finish_can_end_a_stopped_turn() -> None:
    account = FakeAccount()
    await make(account, Clock()).finish("", status="stopped")
    assert account.messages[0]["status"] == "stopped"
    assert account.messages[0]["awaiting_reply"] is False


@pytest.mark.asyncio
async def test_the_message_id_is_made_when_not_given() -> None:
    first = make(FakeAccount(), Clock(), message_id=None)
    second = make(FakeAccount(), Clock(), message_id=None)
    assert first.message_id and first.message_id != second.message_id


@pytest.mark.asyncio
async def test_a_failed_delta_stops_streaming_and_logs_no_text(
    caplog: pytest.LogCaptureFixture, mocker: Any
) -> None:
    from supervaizer import chat

    warning = mocker.patch.object(chat.log, "warning")
    account, clock = FakeAccount(), Clock()
    reply = make(account, clock)
    account.fail = httpx.ConnectError(f"cannot send {SECRET}")

    assert await reply.delta(SECRET) is False
    account.fail = None
    clock.now += 1
    assert await reply.delta("more") is False  # the reply no longer streams

    assert account.deltas == []
    assert reply.failed_delta_count == 1
    assert warning.call_count == 1
    assert warning.call_args.args == (
        (
            "[Chat] A delta was not sent, so the reply stops streaming: "
            "job_id={} message_id={} error={}"
        ),
        "job-1",
        "a-1",
        "ConnectError",
    )
    assert SECRET not in str(warning.call_args)
    # finish still repairs the text in Studio.
    await reply.finish(SECRET + " more")
    assert account.messages[0]["text"] == SECRET + " more"


@pytest.mark.asyncio
async def test_job_final_on_a_delta_reaches_the_caller() -> None:
    account, clock = FakeAccount(), Clock()
    account.fail = JobFinalError("job-1", "completed", None)
    with pytest.raises(JobFinalError):
        await make(account, clock).delta("Hi")


@pytest.mark.asyncio
async def test_a_failed_finish_raises_and_can_be_sent_again_with_the_same_id() -> None:
    account, clock = FakeAccount(), Clock()
    reply = make(account, clock)
    account.fail = httpx.ReadTimeout("slow")
    with pytest.raises(httpx.ReadTimeout):
        await reply.finish("Hello")
    account.fail = None
    await reply.finish("Hello")

    assert [m["message_id"] for m in account.messages] == ["a-1"]


@pytest.mark.asyncio
async def test_finish_passes_the_usage_of_the_turn_and_only_when_it_is_set() -> None:
    account = FakeAccount()
    usage = ChatUsage(case_id="case-1", models=[])
    reply = make(account, Clock())

    await reply.finish("Hello", usage=usage)
    await reply.finish("Hello")

    assert account.messages[0]["usage"] is usage
    assert "usage" not in account.messages[1]
