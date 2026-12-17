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


@asynccontextmanager
async def reporting_job_end(
    controller: Controller, request: ActionRequest
) -> AsyncIterator[Callable[[ActionResult], None]]:
    """``closing_job_run``, and then report the end that the answer holds."""
    key = (request.agent_slug, request.job_id or "")
    if request.action == "job.start":
        controller.job_epochs[key] = controller.job_epochs.get(key, 0) + 1
    epoch = controller.job_epochs.get(key, 0)

    async with closing_job_run(controller, request) as closing:

        def answered(result: ActionResult) -> None:
            closing(result)
            if result.status != "ok" or result.stale_run:
                return
            if request.action in ("job.stop", "job.complete"):
                controller.job_epochs[key] = controller.job_epochs.get(key, 0) + 1
                return
            # A later start, stop or complete of this job makes this answer old.
            if controller.job_epochs.get(key, 0) != epoch:
                return
            if _declared(controller, request.agent_slug) == "sdk":
                _report_answer(controller, request, result)

        yield answered


def _declared(controller: Controller, slug: str) -> str | None:
    for agent in controller.agents:
        if agent.slug == slug:
            capabilities = agent_capabilities(agent)
            return getattr(capabilities, "job_end_report", None)
    return None


def _report_answer(
    controller: Controller, request: ActionRequest, result: ActionResult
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
