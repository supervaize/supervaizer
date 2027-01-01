# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from inspect import isawaitable
from typing import TYPE_CHECKING, Any

from supervaizer.case import Cases
from supervaizer.common import log
from supervaizer.contracts import (
    ActionRequest,
    ActionResult,
    ActorContext,
    MissionContext,
    WorkspaceContext,
)
from supervaizer.job import Jobs

if TYPE_CHECKING:
    from supervaizer.agent import Agent
    from supervaizer.case import Case, CaseNodeUpdate
    from supervaizer.job import Job
    from supervaizer.server import Server

SCHEDULED_STEP_POLL_SECONDS = 60
# A step normally waits for one pass at most. More than two passes is late.
LATE_STEP_SECONDS = 2 * SCHEDULED_STEP_POLL_SECONDS


def _resolve_case_job(jobs: Jobs, case: Case) -> Job | None:
    """Resolve the job that explicitly owns this case."""
    matches = [
        job
        for agent_jobs in jobs.jobs_by_agent.values()
        if (job := agent_jobs.get(case.job_id)) is not None and case.id in job.case_ids
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _action_id_for_method_path(agent: Agent, method_path: str) -> str | None:
    """Return the unique action ID for the declared method path."""
    matched_action_id = None
    for action_id in agent.action_ids:
        declared = agent.action_method_for_action(action_id)
        if declared is not None and declared.method == method_path:
            if matched_action_id is not None:
                raise ValueError(
                    f"Scheduled method {method_path!r} matches multiple actions: "
                    f"{matched_action_id!r} and {action_id!r}"
                )
            matched_action_id = action_id
    return matched_action_id


def _action_request_for_scheduled_step(
    agent: Agent,
    job: Job,
    case: Case,
    update: CaseNodeUpdate,
    action_id: str,
) -> ActionRequest:
    """Build an ActionRequest for a due scheduled step from job/case context."""
    context = job.job_context
    step_id = (
        str(update.index) if update.index is not None else update.name or "scheduled"
    )
    mission_name = getattr(context, "mission_name", None)
    return ActionRequest(
        request_id=f"scheduled:{case.id}:{step_id}:{uuid.uuid4().hex[:8]}",
        actor=ActorContext(user_id=context.started_by or "scheduled-step"),
        workspace=WorkspaceContext(id=context.workspace_id),
        mission_id=context.mission_id,
        agent_slug=agent.slug,
        surface=action_id,
        action=action_id,
        input=dict(update.scheduled_params or {}),
        job_id=job.id,
        case_id=case.id,
        step_id=step_id,
        mission=MissionContext(id=context.mission_id, name=mission_name),
    )


def _execute_scheduled_method(
    method_path: str,
    params: dict[str, Any],
    allowed_methods: set[str] | None = None,
) -> Any:
    """Execute a plain kwargs callable by its full dotted path.

    Args:
        method_path: Dotted path of the callable to invoke.
        params: Keyword arguments passed to the callable.
        allowed_methods: If provided, ``method_path`` must be a member of this
            allow-list (the agent's declared method paths); otherwise execution
            is refused. This prevents a tampered or malformed scheduled step
            from importing and calling an arbitrary dotted path (unsafe
            reflection). When ``None`` (e.g. legacy/direct callers) no
            allow-list is enforced.

    Prefer :func:`execute_scheduled_step` when an owning ``Agent`` and ``Job``
    are available so declared ``ActionMethod`` handlers receive an
    ``ActionRequest``.
    """
    if allowed_methods is not None and method_path not in allowed_methods:
        raise ValueError(
            f"Scheduled method {method_path!r} is not an allowed agent method"
        )
    module_name, func_name = method_path.rsplit(".", 1)
    module = __import__(module_name, fromlist=[func_name])
    method = getattr(module, func_name)
    return method(**params)


def execute_scheduled_step(
    *,
    agent: Agent | None,
    job: Job,
    case: Case,
    update: CaseNodeUpdate,
) -> Any:
    """Run a scheduled step against its owning agent.

    When ``scheduled_method`` matches a declared ``ActionMethod`` path, the
    handler is invoked through ``Agent.execute_action_method`` with an
    ``ActionRequest`` built from the job/case (``scheduled_params`` →
    ``input``). Otherwise the path must still be on the agent's declared
    allow-list and is called as a plain ``**params`` callable.
    """
    method_path = update.scheduled_method
    if not method_path:
        raise ValueError("Scheduled step has no scheduled_method")

    allowed = agent._declared_action_method_paths() if agent is not None else set()
    if agent is not None:
        action_id = _action_id_for_method_path(agent, method_path)
        if action_id is not None:
            request = _action_request_for_scheduled_step(
                agent, job, case, update, action_id
            )
            return agent.execute_action_method(action_id, request)

    return _execute_scheduled_method(
        method_path,
        update.scheduled_params or {},
        allowed_methods=allowed,
    )


async def check_scheduled_step_result(result: Any) -> None:
    """Wait for the handler and raise when it reports an error."""
    if isawaitable(result):
        result = await result
    status: object
    if isinstance(result, ActionResult):
        status = result.status
    elif isinstance(result, Mapping):
        status = result.get("status")
    else:
        return
    if status == "error":
        raise ValueError("Scheduled action returned an error result")


def _fail_steps_without_usable_time(cases: Cases) -> None:
    """Fail the steps whose time cannot be compared, so that the others can run."""
    for case, update in cases.get_steps_without_usable_time():
        reason = "scheduled_at must be a datetime with a time zone"
        case.finish_scheduled_step(update, "failed", error=reason)
        log.error(
            f"[Scheduled step] Not run: {update.name} in case {case.id}: {reason}"
        )


def _log_late_step(case: Case, update: CaseNodeUpdate, scheduled_at: datetime) -> None:
    delay = (datetime.now(UTC) - scheduled_at).total_seconds()
    if delay > LATE_STEP_SECONDS:
        log.warning(
            f"[Scheduled step] Late: {update.name} in case {case.id} runs "
            f"{delay:.0f} seconds after its time {scheduled_at.isoformat()}"
        )


async def _run_scheduled_step_loop(server: Server) -> None:
    """Poll for due scheduled steps and execute them."""
    while True:
        await asyncio.sleep(SCHEDULED_STEP_POLL_SECONDS)
        try:
            cases = Cases()
            _fail_steps_without_usable_time(cases)
            due_steps = cases.get_due_scheduled_steps()
            # Per-agent declared-method allow-lists. A scheduled step may only
            # invoke methods declared by the agent that owns its job, so a
            # tampered/malformed step cannot reach another agent's methods.
            agents_by_name = {agent.name: agent for agent in server.agents}
            agent_methods: dict[str, set[str]] = {
                name: agent._declared_action_method_paths()
                for name, agent in agents_by_name.items()
            }
            jobs = Jobs()
            for case, _step_index, update in due_steps:
                scheduled_at = update.scheduled_at
                if not update.scheduled_method or not update.is_due(datetime.now(UTC)):
                    continue
                # Scope the allow-list to the owning job's agent. If the owning
                # job cannot be resolved, fail the step rather than falling back
                # to a broader allow-list — an orphaned step must not be able to
                # invoke another agent's methods.
                owning_job = _resolve_case_job(jobs, case)
                if owning_job is None:
                    case.finish_scheduled_step(update, "failed")
                    log.warning(
                        f"[Scheduled step] Skipping {update.name}: owning job "
                        f"{case.job_id} for case {case.id} could not be resolved"
                    )
                    continue
                agent = agents_by_name.get(owning_job.agent_name)
                allowed_methods = agent_methods.get(owning_job.agent_name, set())
                # Stored before the action: a step that is not on disk as
                # ``executing`` could run again after a restart.
                try:
                    case.change_scheduled_step(update, scheduled_status="executing")
                except Exception as exc:
                    log.error(
                        f"[Scheduled step] Not run: {update.name} in case {case.id}, "
                        f"its status was not stored: {exc}"
                    )
                    continue
                try:
                    log.info(f"[Scheduled step] Executing: {update.name}")
                    _log_late_step(case, update, scheduled_at)
                    # Real Agents expose execute_action_method; characterization
                    # doubles only expose the allow-list and use the plain path.
                    if agent is not None and hasattr(agent, "execute_action_method"):
                        result = execute_scheduled_step(
                            agent=agent,
                            job=owning_job,
                            case=case,
                            update=update,
                        )
                    else:
                        result = _execute_scheduled_method(
                            update.scheduled_method,
                            update.scheduled_params or {},
                            allowed_methods=allowed_methods,
                        )
                    await check_scheduled_step_result(result)
                    case.finish_scheduled_step(update, "completed")
                    log.info(f"[Scheduled step] Completed: {update.name}")
                except Exception as exc:
                    case.finish_scheduled_step(update, "failed")
                    log.error(f"[Scheduled step] Failed: {update.name}: {exc}")
        except Exception as exc:
            log.error(f"[Scheduled step loop] Error: {exc}")
