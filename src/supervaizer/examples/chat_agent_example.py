# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A chat agent: one thread is one job, one turn answers one message.

``register_chat_example(controller, agent_slug, backend)`` adds ``job.start``,
``job.message``, ``job.message.stop`` and ``job.stop`` to a controller that has
an account. Declare the agent with ``build_chat_example_registration``: a chat
agent uses ``job_end_report="agent"``, because a thread lives longer than one
turn. ``backend`` is your model: it yields the pieces of one answer.

See ``docs/2026_12_CHAT_AGENTS.md``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

from supervaizer import (
    ActionRequest,
    ActionResult,
    ChatReply,
    Controller,
    JobFinalError,
    build_agent_registration,
    chat_busy_result,
    read_chat_message,
    read_chat_stop,
)
from supervaizer.contracts import (
    AgentRegistration,
    ChatCapability,
    JobSnapshot,
    JobSource,
    JobStateSnapshot,
)

# Your model: the text of the person in, the pieces of the answer out.
ChatBackend = Callable[[str], AsyncIterator[str]]


def build_chat_example_registration(agent_slug: str) -> AgentRegistration:
    return build_agent_registration(
        agent_slug=agent_slug,
        display_name="Chat example",
        a2ui_catalog_version="v0.8",
        actions=["job.start", "job.message", "job.message.stop", "job.stop"],
        chat=ChatCapability(max_message_chars=4000),
        job_end_report="agent",
    )


@dataclass
class _Turn:
    message_id: str
    task: asyncio.Task[None]


@dataclass
class _Thread:
    turn: _Turn | None = None
    # The answers to the keys of this thread. A controller with a public URL does
    # not deduplicate: the handler does. Keep it durably if a thread must survive
    # a restart.
    answered: dict[str, ActionResult] = field(default_factory=dict)

    @property
    def busy(self) -> bool:
        return self.turn is not None and not self.turn.task.done()


def _thread_state(request: ActionRequest, status: str) -> JobStateSnapshot:
    return JobStateSnapshot(
        job=JobSnapshot(
            id=request.job_id or "",
            agent_slug=request.agent_slug,
            mission_id=request.mission_id,
            status=status,
            source=JobSource(type="fresh_start"),
        )
    )


def register_chat_example(
    controller: Controller, agent_slug: str, backend: ChatBackend
) -> None:
    threads: dict[str, _Thread] = {}

    async def run_turn(
        job_id: str, message_id: str, text: str, workspace: str | None
    ) -> None:
        account = controller.account
        assert account is not None  # a chat agent needs an account to answer
        reply = ChatReply(account, job_id, message_id, workspace=workspace)
        parts: list[str] = []
        status = "done"
        try:
            async for piece in backend(text):
                parts.append(piece)
                await reply.delta(piece)
        except asyncio.CancelledError:
            status = "stopped"  # job.message.stop or job.stop cancelled the turn
        except JobFinalError:
            return  # the job has ended in Studio: send nothing more
        except Exception:
            status = "error"
        # The full text repairs any delta that was lost. A failed send raises:
        # a real agent sends it again with the same message id.
        final = asyncio.ensure_future(reply.finish("".join(parts), status=status))
        try:
            try:
                await asyncio.shield(final)
            except asyncio.CancelledError:
                # A stop arrived while the last message is on its way. The turn
                # must end with that message, so wait for the send.
                await final
        except JobFinalError:
            pass

    def begin_turn(request: ActionRequest) -> ActionResult:
        job_id = request.job_id or ""
        message = read_chat_message(request)
        thread = threads.setdefault(job_id, _Thread())
        key = request.idempotency_key
        if key is not None and key in thread.answered:
            return thread.answered[key]  # a repeat: the same answer, no second turn
        if thread.busy:
            return chat_busy_result()  # not kept: Studio may send it again
        # The workspace of the job: an outbound controller posts the reply there.
        account = controller.account
        workspace = account.job_workspace(request) if account else None
        task = asyncio.create_task(
            run_turn(job_id, message.id, message.text, workspace)
        )
        thread.turn = _Turn(message.id, task)
        result = ActionResult(
            status="ok", job_state=_thread_state(request, "in_progress")
        )
        if key is not None:
            thread.answered[key] = result
        return result

    async def stop_turn(request: ActionRequest) -> ActionResult:
        thread = threads.get(request.job_id or "")
        message_id = read_chat_stop(request)
        if (
            thread
            and thread.busy
            and thread.turn
            and thread.turn.message_id == message_id
        ):
            thread.turn.task.cancel()
        return ActionResult(status="ok")  # no running turn: nothing to do

    async def stop_thread(request: ActionRequest) -> ActionResult:
        thread = threads.pop(request.job_id or "", None)
        if thread and thread.turn:
            thread.turn.task.cancel()
            # The turn sends its last message before the answer below.
            await asyncio.gather(thread.turn.task, return_exceptions=True)
        return ActionResult(status="ok", job_state=_thread_state(request, "cancelled"))

    controller.register_action("job.start", begin_turn, agent_slug=agent_slug)
    controller.register_action("job.message", begin_turn, agent_slug=agent_slug)
    controller.register_action("job.message.stop", stop_turn, agent_slug=agent_slug)
    controller.register_action("job.stop", stop_thread, agent_slug=agent_slug)
