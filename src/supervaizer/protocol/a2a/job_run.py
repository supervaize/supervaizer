# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Run the work of a ``job.start`` and push how it ended.

Studio does not poll, so a job that ends in the background stays open until the
controller pushes its status. The runs are kept in memory on the controller: a
process that dies pushes nothing. The helper never asks for a refresh.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from inspect import isawaitable, iscoroutinefunction
from typing import TYPE_CHECKING, Any

from ...common import log
from ...contracts import ActionRequest, ActionResult, Effect
from ...controller_registry import Controller, resolve_controller
from ...job_push import JobFinalError, StaleRevisionResult

if TYPE_CHECKING:
    from ...account import Account
    from ...server import Server

JobWork = Callable[[], Any | Awaitable[Any]]

# The first send, and 3 more when Studio holds a newer revision.
_FINAL_PUSH_ATTEMPTS = 4
_CLOSING_ACTIONS = frozenset({"job.stop", "job.complete"})
_FAILED = {"status": "failed"}


class JobRun:
    """One run that the helper started and has not yet reported."""

    def __init__(self, job_run: int | None) -> None:
        self.job_run = job_run
        # True when the run is over in Studio, so its end must change nothing.
        self.over = False
        self.stops = 0
        self.no_stop = asyncio.Event()
        self.no_stop.set()
        # Clear while a final push is on its way to Studio.
        self.sent = asyncio.Event()
        self.sent.set()


def start_job_run(
    target: Controller | Server, request: ActionRequest, work: JobWork
) -> ActionResult:
    """Start ``work`` in the background and push the status of the job at its end.

    Call it in a ``job.start`` handler and return its result unchanged. The
    result names no job status on purpose: Studio could apply it after the final
    push and reopen the job.

    Args:
        target: The controller or the server. It needs an account.
        request: The ``job.start`` request.
        work: A callable with no argument. A sync one runs in a thread. It
            returns None (the job is ``completed``) or a job patch such as
            ``{"status": "awaiting"}``. An exception makes the job ``failed``.

    Returns:
        The answer to ``job.start``: ``ok`` with a ``job.started`` effect.

    Raises:
        ValueError: when the controller has no account, the request is not a
            ``job.start``, or it has no ``job_id``.
    """
    controller = resolve_controller(target)
    account = controller.account
    if account is None:
        raise ValueError("start_job_run needs a controller with an account")
    if request.action != "job.start":
        raise ValueError("start_job_run is for the job.start action only")
    job_id = request.job_id
    if not job_id:
        raise ValueError("start_job_run needs the job_id of the request")

    answer = ActionResult(
        status="ok", effects=[Effect(type="job.started", job_id=job_id)]
    )
    key = (request.agent_slug, job_id)
    active = controller.job_runs.get(key)
    if active is not None and not active.over:
        if request.job_run is not None and active.job_run == request.job_run:
            return answer
        active.over = True

    run = controller.job_runs[key] = JobRun(request.job_run)
    task = asyncio.get_running_loop().create_task(
        _execute(account, job_id, run, work, traceback=not request.agent_parameters)
    )
    controller.job_tasks.add(task)

    def forget(done: asyncio.Task[None]) -> None:
        controller.job_tasks.discard(done)
        if controller.job_runs.get(key) is run:
            del controller.job_runs[key]

    task.add_done_callback(forget)
    return answer


@asynccontextmanager
async def closing_job_run(
    controller: Controller, request: ActionRequest
) -> AsyncIterator[Callable[[ActionResult], None]]:
    """Hold the final push of a run while its ``job.stop`` or ``job.complete`` runs.

    A push that is already on its way ends first, so that Studio gets it before
    the answer of the handler.

    Yields the function that takes the answer of the handler.
    """
    run = None
    if request.action in _CLOSING_ACTIONS and request.job_id:
        run = controller.job_runs.get((request.agent_slug, request.job_id))
    if run is None:
        yield lambda result: None
        return

    def answered(result: ActionResult) -> None:
        if _closes(request, result, run):
            run.over = True

    run.stops += 1
    run.no_stop.clear()
    try:
        await run.sent.wait()
        yield answered
    finally:
        run.stops -= 1
        if not run.stops:
            run.no_stop.set()


def _closes(request: ActionRequest, result: ActionResult, run: JobRun) -> bool:
    """Whether the answer to a stop or complete ends this run in Studio."""
    if result.status != "ok" or result.stale_run:
        return False
    if request.job_run is None or run.job_run is None:
        return True
    return request.job_run >= run.job_run


async def _execute(
    account: Account,
    job_id: str,
    run: JobRun,
    work: JobWork,
    *,
    traceback: bool,
) -> None:
    reason = None
    try:
        patch = _job_patch(await _run(work))
    except JobFinalError:
        return
    except asyncio.CancelledError:
        await _push(account, job_id, run, _FAILED, _failed(asyncio.CancelledError))
        raise
    except Exception as error:
        # Handler exceptions can contain values supplied to provider SDKs.
        log.opt(exception=traceback).error(
            "[Job run] The work failed: job_id={}", job_id
        )
        patch, reason = _FAILED, _failed(type(error))
    await _push(account, job_id, run, patch, reason)


def _failed(error: type[BaseException]) -> str:
    return f"Job run failed: {error.__name__}"


async def _run(work: JobWork) -> Any:
    if iscoroutinefunction(work):
        return await work()
    value = await asyncio.to_thread(work)
    return await value if isawaitable(value) else value


def _job_patch(value: Any) -> dict[str, Any]:
    if value is None:
        return {"status": "completed"}
    if not isinstance(value, dict):
        raise TypeError("The work of a job returns None or a job patch dict")
    return {"status": "completed", **value}


async def _push(
    account: Account,
    job_id: str,
    run: JobRun,
    patch: dict[str, Any],
    reason: str | None,
) -> None:
    try:
        for _ in range(_FINAL_PUSH_ATTEMPTS):
            # A second stop can clear the event again before this task resumes.
            while not run.no_stop.is_set():
                await run.no_stop.wait()
            if run.over:
                return
            run.sent.clear()
            try:
                result = await account.push_job_update(
                    job_id,
                    job=patch,
                    reason=reason,
                    revision=account.next_job_revision(job_id),
                )
            finally:
                run.sent.set()
            if not isinstance(result, StaleRevisionResult):
                return
        log.error(
            "[Job run] The final push stays stale, the job stays open: job_id={}",
            job_id,
        )
    except JobFinalError:
        return
    except Exception as error:
        log.error(
            "[Job run] The final push failed, the job stays open: job_id={} error={}",
            job_id,
            type(error).__name__,
        )
