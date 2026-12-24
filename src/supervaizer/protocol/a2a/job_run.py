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
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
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

    def __init__(
        self,
        job_run: int | None,
        *,
        report: bool = False,
        start_key: str | None = None,
        workspace: str | None = None,
    ) -> None:
        self.job_run = job_run
        # Slug of the workspace of the job, for the pushes of the run. None only
        # for an HTTP controller whose request names no workspace: it posts to
        # the workspace of its account.
        self.workspace = workspace
        # True for the push of a final job_state that a handler answered.
        self.report = report
        # ``idempotency_key`` of the call that was answered.
        self.start_key = start_key
        # True when the run is over in Studio, so its end must change nothing.
        self.over = False
        # The handlers that hold the final push: ``held`` or ``free`` is set.
        self.holds = 0
        self.held = asyncio.Event()
        self.free = asyncio.Event()
        self.free.set()
        # Clear while a final push is on its way to Studio.
        self.sent = asyncio.Event()
        self.sent.set()
        self.push: asyncio.Task[None] | None = None
        # Set when the push of a replaced run has landed, if one was on its way.
        self.old_push: asyncio.Event | None = None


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
            ``job.start``, or it has no ``job_id``; for an outbound controller,
            also when the request has no ``workspace.slug``.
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
    workspace = account.job_workspace(request)

    request._reports_run = True
    answer = ActionResult(
        status="ok", effects=[Effect(type="job.started", job_id=job_id)]
    )
    key = (request.agent_slug, job_id)
    active = controller.job_runs.get(key)
    if active is not None and not active.over:
        same = request.job_run is not None and active.job_run == request.job_run
        if same and not active.report:
            return answer
        active.over = True

    run = JobRun(request.job_run, workspace=workspace)
    if active is not None:
        run.old_push = _push_on_its_way(active)
    controller.job_runs[key] = run
    task = asyncio.get_running_loop().create_task(
        _execute(
            controller,
            account,
            job_id,
            run,
            work,
            traceback=not request.agent_parameters,
        )
    )
    controller.job_tasks.add(task)

    def drop(_: asyncio.Task[None] | None = None) -> None:
        if controller.job_runs.get(key) is run:
            del controller.job_runs[key]

    def forget(done: asyncio.Task[None]) -> None:
        controller.job_tasks.discard(done)
        # The run stays known while its final push is not over.
        if run.push is None or run.push.done():
            drop()
        else:
            run.push.add_done_callback(drop)

    task.add_done_callback(forget)
    return answer


def _push_on_its_way(run: JobRun) -> asyncio.Event | None:
    """The ``sent`` event of a request that cannot be called back, if there is one."""
    for sent in (run.sent, run.old_push):
        if sent is not None and not sent.is_set():
            return sent
    return None


def _starts_a_new_run(request: ActionRequest, run: JobRun) -> bool:
    """Whether a ``job.start`` is another run than the one that ``run`` reports."""
    if request.job_run is not None and run.job_run is not None:
        return request.job_run > run.job_run
    return request.idempotency_key is None or request.idempotency_key != run.start_key


@asynccontextmanager
async def closing_job_run(
    controller: Controller, request: ActionRequest
) -> AsyncIterator[Callable[[ActionResult], None]]:
    """Hold the final push of a run while its ``job.stop`` or ``job.complete`` runs.

    A new ``job.start`` of the job also holds the push of an answered final
    ``job_state``, so that the report of the old run cannot close the new one.
    When that push is already on its way, the job is opened again.

    A push that is already on its way ends first, so that Studio gets it before
    the answer of the handler. The task of the work never waits for the handler,
    so the handler can wait for that task.

    Yields the function that takes the answer of the handler.
    """
    run = None
    if request.job_id:
        run = controller.job_runs.get((request.agent_slug, request.job_id))
    new_start = (
        run is not None
        and run.report
        and request.action == "job.start"
        and _starts_a_new_run(request, run)
    )
    if run is None or not (new_start or request.action in _CLOSING_ACTIONS):
        yield lambda result: None
        return

    def answered(result: ActionResult) -> None:
        if _closes(request, result, run):
            run.over = True

    on_its_way = _push_on_its_way(run) is not None
    run.holds += 1
    run.free.clear()
    run.held.set()
    try:
        await run.sent.wait()
        if run.old_push is not None:
            await run.old_push.wait()
        account = controller.account
        if new_start and on_its_way and account is not None and request.job_id:
            again = JobRun(request.job_run, workspace=account.job_workspace(request))
            patch = {"status": "in_progress"}
            await _push(account, request.job_id, again, patch, None)
        yield answered
    finally:
        run.holds -= 1
        if not run.holds:
            run.held.clear()
            run.free.set()


def _closes(request: ActionRequest, result: ActionResult, run: JobRun) -> bool:
    """Whether the answer to a stop or complete ends this run in Studio."""
    if result.status != "ok" or result.stale_run:
        return False
    if request.action == "job.start":
        return _starts_a_new_run(request, run)
    if request.job_run is None or run.job_run is None:
        return True
    return request.job_run >= run.job_run


async def _execute(
    controller: Controller,
    account: Account,
    job_id: str,
    run: JobRun,
    work: JobWork,
    *,
    traceback: bool,
) -> None:
    reason = None
    try:
        if run.old_push is not None:
            # The push of the replaced run can close this one: open it again.
            await run.old_push.wait()
            again = {"status": "in_progress"}
            await _report(controller, run, _push(account, job_id, run, again, None))
            if run.over:
                return
        patch = _job_patch(await _run(work))
    except JobFinalError:
        return
    except asyncio.CancelledError:
        reason = _failed(asyncio.CancelledError)
        await _report(controller, run, _push(account, job_id, run, _FAILED, reason))
        raise
    except Exception as error:
        # Handler exceptions can contain values supplied to provider SDKs.
        log.opt(exception=traceback).error(
            "[Job run] The work failed: job_id={}", job_id
        )
        patch, reason = _FAILED, _failed(type(error))
    await _report(controller, run, _push(account, job_id, run, patch, reason))


async def _report(
    controller: Controller, run: JobRun, push: Coroutine[Any, Any, None]
) -> None:
    """Send the final push in its own task, and wait for it while nothing holds it.

    A handler that holds the run can wait for the task of the work, or cancel it:
    this function then returns or raises at once, and the push stays.
    """
    previous = run.push

    async def in_order() -> None:
        if previous is not None:
            await asyncio.wait({previous})
        await push

    task = run.push = asyncio.create_task(in_order())
    controller.job_pushes.add(task)
    task.add_done_callback(controller.job_pushes.discard)
    held = asyncio.create_task(run.held.wait())
    try:
        await asyncio.wait({task, held}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        held.cancel()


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
    cases: list[Any] | None = None,
    removed_cases: list[Any] | None = None,
) -> None:
    # The workspace goes only when set: without it, the push of an HTTP
    # controller is the push of before.
    scope = {} if run.workspace is None else {"workspace": run.workspace}
    try:
        for _ in range(_FINAL_PUSH_ATTEMPTS):
            # A second handler can clear the event again before this task resumes.
            while not run.free.is_set():
                await run.free.wait()
            if run.over:
                return
            run.sent.clear()
            try:
                result = await account.push_job_update(
                    job_id,
                    job=patch,
                    cases=cases,
                    removed_cases=removed_cases,
                    reason=reason,
                    revision=account.next_job_revision(job_id),
                    **scope,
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
        run.over = True
    except Exception as error:
        log.error(
            "[Job run] The final push failed, the job stays open: job_id={} error={}",
            job_id,
            type(error).__name__,
        )
