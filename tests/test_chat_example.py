# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The chat agent of the docs, run through the dispatcher of a controller."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
import respx

from supervaizer.chat import ChatReply
from supervaizer.examples.chat_agent_example import (
    build_chat_example_registration,
    register_chat_example,
)
from supervaizer.protocol.a2a.controller import dispatch_json_rpc

from .fake_controller import (
    AGENT_SLUG,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    action_body,
    build_controller,
    signed_token,
)
from .fake_studio import events_of, mock_events, until
from .test_channel_dedupe import HandlerLog

pytestmark = pytest.mark.asyncio

SCOPES = ("job.start", "job.message", "job.message.stop", "job.stop")


class Backend:
    """A model that answers in two pieces and can wait for ``release``."""

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.release.set()
        self.started = asyncio.Event()

    async def __call__(self, text: str) -> AsyncIterator[str]:
        self.started.set()
        yield f"You said: {text}. "
        await self.release.wait()
        yield "Done."


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


def build(backend: Backend) -> Any:
    controller = build_controller(HandlerLog())
    controller.workspace_authorization.audience = (
        f"supervaizer-server:{STUDIO_SERVER_PK}"
    )
    controller.agents[0].server_agent_id = STUDIO_AGENT_ID
    register_chat_example(controller, AGENT_SLUG, backend)
    return controller


async def call(
    controller: Any,
    action: str,
    *,
    key: str | None = None,
    **input: Any,
) -> dict[str, Any]:
    body = action_body(action, idempotency_key=key)
    body["params"].update({"job_id": "job-1", "input": input})
    response = await dispatch_json_rpc(
        controller, body, workspace_authorization_token=signed_token(*SCOPES)
    )
    assert response.error is None, response.error
    return response.result or {}


def message(id: str, text: str) -> dict[str, str]:
    return {"id": id, "text": text}


def chat_messages(studio: respx.Route) -> list[dict[str, Any]]:
    return [e["details"] for e in events_of(studio, "supervaizer.chat.message")]


async def test_the_documented_registration_is_a_valid_chat_agent() -> None:
    capabilities = build_chat_example_registration("chat").capabilities
    assert capabilities.chat is not None
    assert capabilities.chat.max_message_chars == 4000
    assert capabilities.job_end_report == "agent"


async def test_a_thread_answers_two_messages_with_deltas_then_the_full_text(
    studio: respx.Route,
) -> None:
    controller = build(Backend())
    started = await call(controller, "job.start", message=message("m-1", "Hi"))
    assert started["job_state"]["job"]["status"] == "in_progress"
    await until(lambda: len(chat_messages(studio)) == 1)
    again = await call(
        controller, "job.message", key="msg:m-2", message=message("m-2", "Bye")
    )
    await until(lambda: len(chat_messages(studio)) == 2)

    assert again["status"] == "ok"
    first, second = chat_messages(studio)
    assert (first["reply_to"], first["text"], first["status"]) == (
        "m-1",
        "You said: Hi. Done.",
        "done",
    )
    assert (second["reply_to"], second["text"]) == ("m-2", "You said: Bye. Done.")
    deltas = [e["details"] for e in events_of(studio, "supervaizer.chat.delta")]
    assert [d["seq"] for d in deltas if d["reply_to"] == "m-1"][:1] == [1]
    # No job end is pushed: the thread outlives its turns.
    assert events_of(studio, "supervaizer.job.updated") == []


async def test_a_message_during_a_turn_gets_chat_busy_and_the_turn_goes_on(
    studio: respx.Route,
) -> None:
    backend = Backend()
    backend.release.clear()
    controller = build(backend)
    await call(controller, "job.start", message=message("m-1", "Hi"))
    await until(backend.started.is_set)
    busy = await call(
        controller, "job.message", key="msg:m-2", message=message("m-2", "?")
    )
    backend.release.set()
    await until(lambda: len(chat_messages(studio)) == 1)
    retried = await call(
        controller, "job.message", key="msg:m-2", message=message("m-2", "?")
    )
    await until(lambda: len(chat_messages(studio)) == 2)

    assert busy["status"] == "error"
    assert busy["errors"][0]["code"] == "chat.busy"
    assert retried["status"] == "ok"  # an error answer is not kept


async def test_a_repeated_message_gets_the_same_answer_and_no_second_turn(
    studio: respx.Route,
) -> None:
    controller = build(Backend())
    await call(controller, "job.start", key="job:1", message=message("m-1", "Hi"))
    await until(lambda: len(chat_messages(studio)) == 1)
    first = await call(
        controller, "job.message", key="msg:m-2", message=message("m-2", "x")
    )
    await until(lambda: len(chat_messages(studio)) == 2)
    repeat = await call(
        controller, "job.message", key="msg:m-2", message=message("m-2", "x")
    )
    await asyncio.sleep(0.05)

    assert repeat == first
    assert len(chat_messages(studio)) == 2


async def test_stopping_the_turn_sends_a_stopped_message_with_the_text_so_far(
    studio: respx.Route,
) -> None:
    backend = Backend()
    backend.release.clear()
    controller = build(backend)
    await call(controller, "job.start", message=message("m-1", "Hi"))
    await until(backend.started.is_set)
    stopped = await call(controller, "job.message.stop", message_id="m-1")
    await until(lambda: len(chat_messages(studio)) == 1)

    assert stopped["status"] == "ok"
    final = chat_messages(studio)[0]
    assert (final["status"], final["text"]) == ("stopped", "You said: Hi. ")


async def test_a_stop_with_no_running_turn_answers_ok_and_does_nothing(
    studio: respx.Route,
) -> None:
    controller = build(Backend())
    result = await call(controller, "job.message.stop", message_id="m-9")
    assert result["status"] == "ok"
    assert chat_messages(studio) == []


async def test_job_stop_sends_the_last_message_before_it_answers(
    studio: respx.Route,
) -> None:
    backend = Backend()
    backend.release.clear()
    controller = build(backend)
    await call(controller, "job.start", message=message("m-1", "Hi"))
    await until(backend.started.is_set)
    result = await call(controller, "job.stop")

    assert result["job_state"]["job"]["status"] == "cancelled"
    assert [m["status"] for m in chat_messages(studio)] == ["stopped"]


async def test_a_stop_while_the_last_message_is_on_its_way_does_not_lose_it(
    studio: respx.Route, monkeypatch: pytest.MonkeyPatch
) -> None:
    sending = asyncio.Event()
    original = ChatReply.finish

    async def slow_finish(self: ChatReply, text: str, **kwargs: Any) -> None:
        sending.set()
        await asyncio.sleep(0.1)  # the last message is slow to reach Studio
        await original(self, text, **kwargs)

    monkeypatch.setattr(ChatReply, "finish", slow_finish)
    controller = build(Backend())
    await call(controller, "job.start", message=message("m-1", "Hi"))
    await until(sending.is_set)
    await call(controller, "job.message.stop", message_id="m-1")
    await until(lambda: len(chat_messages(studio)) == 1)

    assert [m["status"] for m in chat_messages(studio)] == ["done"]
