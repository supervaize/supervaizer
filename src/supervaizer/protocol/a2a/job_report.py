# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Report the end of a run that a handler answers, for ``job_end_report="sdk"``.

The push goes out after the answer, on the same path as the push of
``start_job_run``. It is kept in memory: a process that dies reports nothing.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any

from ...common import log
from ...contracts import ActionRequest, ActionResult
from ...controller_registry import (
    JOB_END_REPORT_DOC,
    Controller,
    agent_capabilities,
)
from ...job_push import JobWorkspaceError
from .job_run import JobRun, _push, _push_on_its_way, closing_job_run

# The actions whose answer can end a run. The answer of a stop or complete is
# applied by Studio, and a sync only reads.
_REPORTING_ACTIONS = frozenset({"job.start", "step.awaiting.submit"})
# ``stopped`` is not here: it means "not started".
_FINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})
# Who the job is, not what happened to it: a push names the job in its source.
_JOB_IDENTITY = frozenset({"id", "agent_slug", "mission_id", "source"})


@dataclass
class JobOrder:
    """In which order the calls of one job came, to tell an old answer."""

    calls: int = 0
    # Highest call of a start that was answered ``ok``, and its ``job_run``.
    accepted: int = 0
    accepted_run: int | None = None
    # The stops and completes that were answered ``ok``: call and ``job_run``.
    closed: list[tuple[int, int | None]] = field(default_factory=list)
    # ``job_run``, ``idempotency_key`` and call of the last ``job.start``.
    start: tuple[int | None, str | None, int] | None = None
    # The starts that are not answered yet: call and end.
    pending: list[tuple[int, asyncio.Event]] = field(default_factory=list)

    def receive_start(self, request: ActionRequest) -> int:
        """The call of this start. A repeat of the last start keeps its call."""
        job_run, key = request.job_run, request.idempotency_key
        if self.start is not None:
            last_run, last_key, call = self.start
            if (job_run is not None and job_run == last_run) or (
                job_run is None and key is not None and key == last_key
            ):
                return call
        self.calls += 1
        self.start = (job_run, key, self.calls)
        return self.calls

    def close(self, job_run: int | None) -> None:
        self.calls += 1
        self.closed.append((self.calls, job_run))

    def replaced(self, call: int, since: int, job_run: int | None) -> bool:
        """Whether a newer start, stop or complete makes an answer old.

        Args:
            call: The start that the answer belongs to.
            since: The calls that had come when the answered one did.
            job_run: The run of the answer, when it is known.
        """
        return self.accepted > call or any(
            closing > since
            and (closed_run is None or job_run is None or closed_run >= job_run)
            for closing, closed_run in self.closed
        )


@asynccontextmanager
async def reporting_job_end(
    controller: Controller, request: ActionRequest
) -> AsyncIterator[Callable[[ActionResult], ActionResult | None]]:
    """``closing_job_run``, and then report the end that the answer holds.

    The yielded function returns the answer to send when it differs from the one
    that it took.
    """
    if _declared(controller, request.agent_slug) != "sdk":
        async with closing_job_run(controller, request) as closing:
            yield closing
        return
    key = (request.agent_slug, request.job_id or "")
    # With no job id, nothing says which calls belong to the same job.
    order = JobOrder()
    if request.job_id:
        order = controller.job_orders.setdefault(key, order)
    started = None
    call, since, job_run = order.accepted, order.calls, order.accepted_run
    if request.action == "job.start":
        call = since = order.receive_start(request)
        job_run = request.job_run
        started = (call, asyncio.Event())
        order.pending.append(started)
    try:
        async with closing_job_run(controller, request) as closing:

            def answered(result: ActionResult) -> ActionResult | None:
                closing(result)
                if result.status != "ok" or result.stale_run:
                    return None
                if request.action in ("job.stop", "job.complete"):
                    order.close(request.job_run)
                    return None
                if order.replaced(call, since, job_run):
                    return None
                if request.action == "job.start":
                    order.accepted, order.accepted_run = call, job_run
                replaced = partial(order.replaced, call, since, job_run)
                return _report_answer(
                    controller, request, result, order, call, replaced
                )

            yield answered
    finally:
        if started is not None:
            order.pending.remove(started)
            started[1].set()


def _declared(controller: Controller, slug: str) -> str | None:
    for agent in controller.agents:
        if agent.slug == slug:
            capabilities = agent_capabilities(agent)
            return getattr(capabilities, "job_end_report", None)
    return None


def _report_answer(
    controller: Controller,
    request: ActionRequest,
    result: ActionResult,
    order: JobOrder,
    call: int,
    replaced: Callable[[], bool],
) -> ActionResult | None:
    """Push the end that ``result`` holds. Return the answer with its time."""
    if request.action not in _REPORTING_ACTIONS or request._reports_run:
        return None
    state = result.job_state
    job_id = request.job_id or (state.job.id if state else None)
    if not job_id:
        return None
    key = (request.agent_slug, job_id)
    active = controller.job_runs.get(key)
    if active is not None and not active.over and not active.report:
        return None  # the run of start_job_run reports its own end
    status = state.job.status if state else None
    if state is None or status not in _FINAL_STATUSES:
        if request.action == "job.start" and status != "awaiting":
            _warn_once(
                controller,
                request.agent_slug,
                "missed",
                "[Job report] job.start of agent '{}' answered ok with no run of "
                "start_job_run and no final job_state: nothing tells Studio how "
                "this run ends. Use start_job_run, or declare 'agent': {}",
            )
        return None
    if state.job.id != job_id:
        log.error(
            "[Job report] The job_state is of another job, its end is not pushed: "
            "job_id={}",
            job_id,
        )
        return None
    account = controller.account
    if account is None:
        _warn_once(
            controller,
            request.agent_slug,
            "no_account",
            "[Job report] Agent '{}' has no account: the end of a run is not "
            "pushed. See {}",
            level="WARNING",
        )
        return None

    try:
        workspace = account.job_workspace(request)
    except JobWorkspaceError as error:
        log.error("[Job report] The end of a run is not pushed: {}", error)
        return None
    run = JobRun(
        request.job_run,
        report=True,
        start_key=request.idempotency_key,
        workspace=workspace,
    )
    if active is not None:
        active.over = True
        run.old_push = _push_on_its_way(active)
    controller.job_runs[key] = run
    finished_at = datetime.now(UTC).isoformat()
    result = _with_finished_at(result, finished_at)
    patch, cases, removed_cases = _push_payload(result, finished_at)

    async def send() -> None:
        if run.old_push is not None:
            await run.old_push.wait()
        # A newer start that is not answered yet can still replace this run.
        while newer := [done for other, done in order.pending if other > call]:
            await newer[0].wait()
        if replaced():
            return
        await _push(account, job_id, run, patch, None, cases, removed_cases)

    def drop(_: asyncio.Task[None]) -> None:
        if controller.job_runs.get(key) is run:
            del controller.job_runs[key]

    task = run.push = asyncio.get_running_loop().create_task(send())
    controller.job_pushes.add(task)
    task.add_done_callback(controller.job_pushes.discard)
    task.add_done_callback(drop)
    return result


def _with_finished_at(result: ActionResult, finished_at: str) -> ActionResult:
    """Give the ``information`` of the answer the ``finished_at`` of the push.

    Studio reads a missing ``finished_at`` of an ``information`` as none, and
    would empty the one that the push set. An answer with no ``information`` is
    left alone: adding one would empty ``started_at`` and ``cost`` the same way.
    """
    state = result.job_state
    assert state is not None
    information = (state.job.model_extra or {}).get("information")
    if not isinstance(information, dict) or information.get("finished_at"):
        return result
    job = state.job.model_dump() | {
        "information": information | {"finished_at": finished_at}
    }
    return result.model_copy(
        update={
            "job_state": state.model_copy(
                update={"job": type(state.job).model_validate(job)}
            )
        }
    )


def _push_payload(
    result: ActionResult, finished_at: str
) -> tuple[dict[str, Any], list[Any] | None, list[Any] | None]:
    """The job patch, cases and removed cases of the push of an answer.

    After the push, Studio may apply only part of the answer, so the push carries
    every result of it, as the answer serializes it.
    """
    answer = result.model_dump(mode="json", exclude_none=True)
    state = answer["job_state"]
    patch = {k: v for k, v in state["job"].items() if k not in _JOB_IDENTITY}
    information = patch.get("information")
    information = dict(information) if isinstance(information, dict) else {}
    information.setdefault("finished_at", finished_at)
    patch["information"] = information
    removed = answer.get("removed_cases") or state.get("removed_cases")
    return patch, state.get("cases") or None, removed or None


def _warn_once(
    controller: Controller, slug: str, kind: str, message: str, level: str = "ERROR"
) -> None:
    if (slug, kind) not in controller.job_report_warnings:
        controller.job_report_warnings.add((slug, kind))
        write = log.warning if level == "WARNING" else log.error
        write(message, slug, JOB_END_REPORT_DOC)
