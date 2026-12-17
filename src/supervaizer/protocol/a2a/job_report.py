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

from ...common import log
from ...contracts import ActionRequest, ActionResult
from ...controller_registry import (
    JOB_END_REPORT_DOC,
    Controller,
    agent_capabilities,
)
from .job_run import JobRun, _push, _push_on_its_way, closing_job_run

# The actions whose answer can end a run. The answer of a stop or complete is
# applied by Studio, and a sync only reads.
_REPORTING_ACTIONS = frozenset({"job.start", "step.awaiting.submit"})
# ``stopped`` is not here: it means "not started".
_FINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})


@dataclass
class JobOrder:
    """In which order the calls of one job came, to tell an old answer."""

    calls: int = 0
    # Highest call of a start, stop or complete that was answered ``ok``.
    accepted: int = 0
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


@asynccontextmanager
async def reporting_job_end(
    controller: Controller, request: ActionRequest
) -> AsyncIterator[Callable[[ActionResult], None]]:
    """``closing_job_run``, and then report the end that the answer holds."""
    key = (request.agent_slug, request.job_id or "")
    order = controller.job_orders.setdefault(key, JobOrder())
    started = None
    call = order.accepted
    if request.action == "job.start":
        call = order.receive_start(request)
        started = (call, asyncio.Event())
        order.pending.append(started)
    try:
        async with closing_job_run(controller, request) as closing:

            def answered(result: ActionResult) -> None:
                closing(result)
                if result.status != "ok" or result.stale_run:
                    return
                if request.action in ("job.stop", "job.complete"):
                    order.calls += 1
                    order.accepted = order.calls
                    return
                # A newer start, stop or complete makes this answer old.
                if order.accepted > call:
                    return
                if request.action == "job.start":
                    order.accepted = call
                if _declared(controller, request.agent_slug) == "sdk":
                    _report_answer(controller, request, result, order, call)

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
) -> None:
    if request.action not in _REPORTING_ACTIONS or request._reports_run:
        return
    state = result.job_state
    job_id = request.job_id or (state.job.id if state else None)
    if not job_id:
        return
    key = (request.agent_slug, job_id)
    active = controller.job_runs.get(key)
    if active is not None and not active.over and not active.report:
        return  # the run of start_job_run reports its own end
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
        return
    if state.job.id != job_id:
        log.error(
            "[Job report] The job_state is of another job, its end is not pushed: "
            "job_id={}",
            job_id,
        )
        return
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
        return

    run = JobRun(request.job_run, report=True, start_key=request.idempotency_key)
    if active is not None:
        active.over = True
        run.old_push = _push_on_its_way(active)
    controller.job_runs[key] = run
    cases = state.cases or None

    async def send() -> None:
        if run.old_push is not None:
            await run.old_push.wait()
        # A newer start that is not answered yet can still replace this run.
        while newer := [done for other, done in order.pending if other > call]:
            await newer[0].wait()
        if order.accepted > call:
            return
        await _push(account, job_id, run, {"status": status}, None, cases)

    def drop(_: asyncio.Task[None]) -> None:
        if controller.job_runs.get(key) is run:
            del controller.job_runs[key]

    task = run.push = asyncio.get_running_loop().create_task(send())
    controller.job_pushes.add(task)
    task.add_done_callback(controller.job_pushes.discard)
    task.add_done_callback(drop)


def _warn_once(
    controller: Controller, slug: str, kind: str, message: str, level: str = "ERROR"
) -> None:
    if (slug, kind) not in controller.job_report_warnings:
        controller.job_report_warnings.add((slug, kind))
        write = log.warning if level == "WARNING" else log.error
        write(message, slug, JOB_END_REPORT_DOC)
