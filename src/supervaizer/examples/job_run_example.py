# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A job that runs in the background and reports its end with ``start_job_run``.

``register_job_run_example(controller, agent_slug)`` adds ``job.start`` and
``job.stop`` to a controller that has an account. Declare the agent with
``job_end_report="sdk"``.
"""

from __future__ import annotations

from supervaizer import Controller, JobFinalError, start_job_run
from supervaizer.contracts import (
    ActionRequest,
    ActionResult,
    CaseSnapshot,
    JobSnapshot,
    JobSource,
    JobStateSnapshot,
    StepSnapshot,
)


def register_job_run_example(controller: Controller, agent_slug: str) -> None:
    # The case of each job. Keep it durably if a job must survive a restart.
    cases: dict[str, CaseSnapshot] = {}
    stopped: set[str] = set()

    async def push_case(request: ActionRequest) -> None:
        job_id = request.job_id or ""
        account = controller.account
        assert account is not None  # start_job_run refuses to start without one
        # Send the full snapshot each time: Studio resets the fields left out.
        # An outbound controller posts to the workspace of the job (None: HTTP).
        await account.push_job_update(
            job_id,
            cases=[cases[job_id]],
            revision=account.next_job_revision(job_id),
            workspace=account.job_workspace(request),
        )

    async def start(request: ActionRequest) -> ActionResult:
        job_id = request.job_id or ""

        async def work() -> None:
            case = cases[job_id] = CaseSnapshot(
                id=f"{job_id}-case", title="Report", status="in_progress", steps=[]
            )
            for name in ("extract", "report"):
                # Your work goes here. A push after a stop can reopen the job.
                if job_id in stopped:
                    return
                case.steps.append(
                    StepSnapshot(id=name, activity="operation", status="completed")
                )
                await push_case(request)
            # A stop can answer while the push above is on its way.
            if job_id in stopped:
                return
            case.status = "completed"
            await push_case(request)

        stopped.discard(job_id)
        return start_job_run(controller, request, work)

    async def stop(request: ActionRequest) -> ActionResult:
        job_id = request.job_id or ""
        stopped.add(job_id)
        case = cases.get(job_id)
        if case is not None:
            case.status = "cancelled"
            # The last case state goes out before the answer: after it, Studio
            # can refuse every push of this job.
            try:
                await push_case(request)
            except JobFinalError:
                pass  # Studio already closed the job.
        # The stop answer carries the final state of the job.
        return ActionResult(
            status="ok",
            job_state=JobStateSnapshot(
                job=JobSnapshot(
                    id=job_id,
                    agent_slug=request.agent_slug,
                    mission_id=request.mission_id,
                    status="cancelled",
                    source=JobSource(type="fresh_start"),
                ),
                cases=[] if case is None else [case],
            ),
        )

    controller.register_action("job.start", start, agent_slug=agent_slug)
    controller.register_action("job.stop", stop, agent_slug=agent_slug)
