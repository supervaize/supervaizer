# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Minimal Hello World agent implementation for local test mode.

Used when running `supervaizer start --local` without Studio credentials.
Provides job_start, job_stop, job_status that work without Case/Account.
"""

import random
import time
from typing import Any

import shortuuid

from supervaizer.account import Account
from supervaizer.case import Case, CaseNodeUpdate
from supervaizer.common import ApiSuccess, log
from supervaizer.contracts import SUPERVAIZER_A2UI_VERSION, BillingCatalogItem
from supervaizer.job import JobInstructions, JobResponse, Jobs
from supervaizer.lifecycle import EntityStatus

STEPS_WITH_HITL = ["Begin", "Progress", "Human Review", "End"]
STEPS_WITHOUT_HITL = ["Begin", "Progress", "End"]
HITL_POLL_INTERVAL = 1.0  # seconds between polls while waiting for human input
HELLO_WORLD_A2UI_CATALOG_VERSION = "supervaizer-v2-local.0"

# Billing catalog example: one SKU, no price (the owner workspace prices it in
# Studio). An agent declares it with Agent(billing_catalog=...) and reports use
# with Account.report_consumption. The built-in local agent does not pass it, so
# its registration stays byte-identical to tests/fixtures/.../registration_baseline.json.
HELLO_WORLD_BILLING_CATALOG = [
    BillingCatalogItem(sku="hello_message", unit="message", description="One hello"),
]


class _LocalAccount(Account):
    """No-op account for local mode — skips all Studio HTTP calls."""

    async def send_event(
        self, sender: Any, event: Any, *, workspace: str | None = None
    ) -> ApiSuccess:
        return ApiSuccess(message="local-noop", detail=None)

    def send_event_sync(
        self, sender: Any, event: Any, *, workspace: str | None = None
    ) -> ApiSuccess:
        return ApiSuccess(message="local-noop", detail=None)


_local_account = _LocalAccount(
    workspace_id="local",
    api_key="local",
    api_url="http://localhost",
)


def _job_id_from_params(params: dict) -> str:
    context = params.get("context")
    if context is None:
        return "local-job"
    if hasattr(context, "job_id"):
        return context.job_id
    if isinstance(context, dict):
        return context.get("job_id", "local-job")
    return "local-job"


def _job_options(params: dict[str, Any]) -> tuple[str, int, bool, list[str]]:
    """Read the local job options from handler parameters."""
    job_id = _job_id_from_params(params)
    fields = params.get("fields") or {}
    n = int(fields.get("How many times to say hello", 1))
    n = max(0, min(n, 100))
    enable_hitl = str(fields.get("Enable human review", False)).lower() in (
        "true",
        "on",
        "1",
        "yes",
    )
    steps = STEPS_WITH_HITL if enable_hitl else STEPS_WITHOUT_HITL
    return job_id, n, enable_hitl, steps


def _is_job_stopped(job_id: str) -> bool:
    """Return whether the job has stopped or been cancelled externally."""
    job = Jobs().get_job(job_id)
    return job is not None and job.status in (
        EntityStatus.STOPPED,
        EntityStatus.CANCELLED,
    )


def _create_case(job_id: str, case_idx: int, total_cases: int) -> Case:
    """Create a local case and link it to its job when present."""
    case = Case(
        id=shortuuid.uuid(),
        job_id=job_id,
        name=f"Hello case {case_idx}",
        account=_local_account,
        description=f"Greeting case {case_idx} of {total_cases}",
        status=EntityStatus.IN_PROGRESS,
    )
    job = Jobs().get_job(job_id)
    if job:
        job.add_case_id(case.id)
    return case


def _human_review_update(case_idx: int) -> CaseNodeUpdate:
    """Build the local human-review request for a case."""
    return CaseNodeUpdate(
        name="Human Review",
        payload={
            "supervaizer_form": {
                "question": f"Review case {case_idx}: should we continue?",
                "answer": {
                    "fields": [
                        {
                            "name": "approved",
                            "description": "Approve this case to continue",
                            "type": "bool",
                            "field_type": "BooleanField",
                            "required": True,
                        },
                        {
                            "name": "comment",
                            "description": "Optional reviewer comment",
                            "type": "str",
                            "field_type": "CharField",
                            "required": False,
                        },
                    ]
                },
            },
            "message": f"Waiting for human review on case {case_idx}",
        },
    )


def _wait_for_human_review(case: Case, case_idx: int, job_id: str) -> bool:
    """Wait for input and return whether the job stopped while waiting."""
    log.info(f"Case {case_idx}: requesting human input")
    case.request_human_input_sync(
        _human_review_update(case_idx), message=f"Review case {case_idx}"
    )
    while case.status == EntityStatus.AWAITING:
        if _is_job_stopped(job_id):
            log.info(f"Job stopped while awaiting HITL on case {case_idx}")
            return True
        time.sleep(HITL_POLL_INTERVAL)
    log.info(f"Case {case_idx}: human input received, continuing")
    return False


def _run_standard_step(
    case: Case, case_idx: int, step_idx: int, step_name: str
) -> None:
    """Run one simulated local step and record its duration."""
    duration = round(random.uniform(0.5, 3.0), 2)
    log.info(f"Case {case_idx}: starting step {step_idx} ({step_name})")
    time.sleep(duration)
    msg = f"The step {step_idx} ({step_name}) in case {case_idx} lasted {duration} s"
    log.info(msg)
    case.update_sync(
        CaseNodeUpdate(
            name=step_name,
            payload={"message": msg, "duration": duration},
        )
    )


def _run_case_steps(case: Case, job_id: str, case_idx: int, steps: list[str]) -> bool:
    """Run case steps and return whether the case was interrupted."""
    for step_idx, step_name in enumerate(steps, start=1):
        if _is_job_stopped(job_id):
            log.info(f"Job stopped during case {case_idx} at step {step_name}")
            return True
        if step_name == "Human Review":
            if _wait_for_human_review(case, case_idx, job_id):
                return True
        else:
            _run_standard_step(case, case_idx, step_idx, step_name)
    return False


def job_start(**kwargs: Any) -> JobResponse:
    """Run a multi-case greeting job with simulated step durations."""
    job_id, n, enable_hitl, steps = _job_options(kwargs)

    log.info(f"Starting job with {n} cases (HITL: {enable_hitl})")

    job_instructions = JobInstructions(max_cases=n)
    cases_done = 0
    stopped = False

    for case_idx in range(1, n + 1):
        # Check job instructions before each case
        can_continue, explanation = job_instructions.check(cases=cases_done, cost=0)
        if not can_continue or _is_job_stopped(job_id):
            log.info(
                f"Job stopped before case {case_idx}: {explanation or 'stopped by user'}"
            )
            stopped = True
            break

        log.info(f"--- Case {case_idx}/{n} ---")
        case = _create_case(job_id, case_idx, n)
        case_interrupted = _run_case_steps(case, job_id, case_idx, steps)

        if case_interrupted:
            log.info(f"Case {case_idx} interrupted")
            stopped = True
            break

        case.close_sync({"result": f"Case {case_idx} completed"})
        cases_done += 1

    if stopped:
        log.info(f"Job stopped: {cases_done}/{n} cases completed")
        return JobResponse(
            job_id=job_id,
            status=EntityStatus.STOPPED,
            message=f"Stopped after {cases_done}/{n} cases",
        )

    log.info(f"Job completed: {n} cases processed")
    return JobResponse(
        job_id=job_id,
        status=EntityStatus.COMPLETED,
        message=f"Completed {n} cases",
    )


def human_answer(**kwargs: Any) -> JobResponse:
    """Handle HITL answer submission."""
    job_id = kwargs.get("job_id") or _job_id_from_params(kwargs)
    case_id = kwargs.get("case_id", "")
    fields = kwargs.get("fields") or {}
    log.info(f"Human answer received for case {case_id}: {fields}")
    return JobResponse(
        job_id=job_id,
        status=EntityStatus.IN_PROGRESS,
        message="Human answer processed",
        payload={"case_id": case_id, "answer": fields},
    )


def _control_hook_response(
    params: dict[str, Any], action: str, message: str
) -> JobResponse:
    """Build a local control-hook response with the resolved job identifier."""
    job_id = params.get("job_id") or _job_id_from_params(params)
    log.info(f"{action}: {job_id}")
    return JobResponse(
        job_id=job_id,
        status=EntityStatus.STOPPED,
        message=message,
    )


def job_stop(**kwargs: Any) -> JobResponse:
    """Stop handler for local Hello World agent."""
    return _control_hook_response(kwargs, "Job stopped", "Stopped")


def job_status(**kwargs: Any) -> JobResponse:
    """Status handler for local Hello World agent."""
    return _control_hook_response(kwargs, "Job status", "idle")


def handle_surface(surface_request: Any) -> dict[str, Any]:
    """Return local Hello World A2UI documents."""
    request = _request_dict(surface_request)
    surface = str(request.get("surface") or "").strip()
    if surface == "case.step.awaiting":
        return _awaiting_surface(request)
    if surface != "job.start":
        return {
            "surface": surface,
            "a2ui_version": SUPERVAIZER_A2UI_VERSION,
            "a2ui_catalog_version": HELLO_WORLD_A2UI_CATALOG_VERSION,
            "document": {"type": "UnsupportedSurface", "surface": surface},
        }
    return {
        "surface": surface,
        "a2ui_version": SUPERVAIZER_A2UI_VERSION,
        "a2ui_catalog_version": HELLO_WORLD_A2UI_CATALOG_VERSION,
        "document": {
            "type": "Form",
            "id": "supervaizer.local.hello_world.job.start",
            "title": "Start Hello World",
            "fields": [
                {
                    "id": "count",
                    "label": "How many times to say hello",
                    "type": "number",
                    "required": True,
                    "default": 3,
                },
                {
                    "id": "enable_human_review",
                    "label": "Enable human review",
                    "type": "boolean",
                    "required": False,
                    "default": False,
                },
            ],
            "submit": {"action": "job.start", "label": "Start"},
            "preview": {"action": "job.start.preview"},
            "state": {"draft_session_id": request.get("draft_session_id")},
        },
    }


def handle_action(action_request: Any) -> dict[str, Any]:
    """Dispatch minimal v2 actions for the local Hello World agent."""
    request = _request_dict(action_request)
    action = str(request.get("action") or "").strip()
    if action == "job.start.preview":
        return _ok_result("job.start.previewed", request_id=request.get("request_id"))
    if action == "job.start":
        return _job_start_result(request)
    if action == "job.sync":
        return _job_sync_result(request)
    if action == "step.awaiting.submit":
        return _awaiting_submit_result(request)
    if action == "resource.hello_messages.list":
        return _hello_messages_result()
    return {
        "status": "error",
        "effects": [{"type": "action.unsupported", "action": action}],
    }


def _awaiting_surface(request: dict[str, Any]) -> dict[str, Any]:
    return {
        "surface": "case.step.awaiting",
        "a2ui_version": SUPERVAIZER_A2UI_VERSION,
        "a2ui_catalog_version": HELLO_WORLD_A2UI_CATALOG_VERSION,
        "document": {
            "type": "Form",
            "id": "supervaizer.local.hello_world.case.step.awaiting",
            "title": "Human Review",
            "fields": _human_review_fields(),
            "submit": {"action": "step.awaiting.submit", "label": "Submit"},
            "state": {
                "job_id": request.get("job_id"),
                "case_id": request.get("case_id"),
                "step_id": request.get("step_id"),
            },
        },
    }


def _job_start_result(request: dict[str, Any]) -> dict[str, Any]:
    action_input = _action_input(request)
    job_id = str(request.get("job_id") or "local-v2-job")
    if _human_review_enabled(action_input):
        return {
            "status": "ok",
            "effects": [
                {
                    "type": "job.started",
                    "job_id": job_id,
                    "status": "awaiting",
                    "message": "Awaiting human review",
                }
            ],
            "job_state": _awaiting_job_state(request),
        }

    count = _bounded_count(action_input)
    return {
        "status": "ok",
        "effects": [
            {
                "type": "job.started",
                "job_id": job_id,
                "status": "completed",
                "message": f"Completed {count} cases",
            }
        ],
        "job_state": _completed_job_state(request),
    }


def _job_sync_result(request: dict[str, Any]) -> dict[str, Any]:
    action_input = _action_input(request)
    if _human_review_enabled(action_input):
        return {
            "status": "ok",
            "effects": [
                {
                    "type": "job.synced",
                    "job_id": request.get("job_id"),
                    "status": "awaiting",
                    "message": "Awaiting human review",
                }
            ],
            "job_state": _awaiting_job_state(request),
        }
    return {
        "status": "ok",
        "effects": [
            {
                "type": "job.synced",
                "job_id": request.get("job_id"),
                "status": "completed",
                "message": "Completed",
            }
        ],
        "job_state": _completed_job_state(request),
    }


def _awaiting_submit_result(request: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "ok",
        "effects": [
            {
                "type": "step.awaiting.submitted",
                "job_id": request.get("job_id"),
                "case_id": request.get("case_id"),
                "step_id": request.get("step_id"),
                "status": "completed",
            }
        ],
        "job_state": _completed_review_job_state(request),
    }


def _hello_messages_result() -> dict[str, Any]:
    return {
        "status": "ok",
        "effects": [
            {
                "type": "resource.listed",
                "resource": "hello_messages",
                "items": [
                    {
                        "id": "hello-1",
                        "message": "Hello from Supervaizer v2",
                    }
                ],
            }
        ],
    }


def _human_review_enabled(action_input: dict[str, Any]) -> bool:
    value = action_input.get("enable_human_review", False)
    return str(value).lower() in ("true", "on", "1", "yes")


def _bounded_count(action_input: dict[str, Any]) -> int:
    value = action_input.get("count", 1)
    try:
        count = int(value)
    except (TypeError, ValueError):
        count = 1
    return max(0, min(count, 100))


def _awaiting_job_state(request: dict[str, Any]) -> dict[str, Any]:
    return _job_state(
        request,
        status="awaiting",
        cases=[
            {
                "id": "hello-review-1",
                "lane": "work",
                "title": "Hello review",
                "status": "awaiting",
                "steps": [
                    {
                        "id": "human-review",
                        "activity": "operation",
                        "status": "awaiting",
                        "title": "Human Review",
                        "awaiting": {
                            "reason": "human_input",
                            "surface": "case.step.awaiting",
                            "action": "step.awaiting.submit",
                            "fields": _human_review_fields(),
                        },
                        "outputs": [],
                    }
                ],
            }
        ],
    )


def _completed_review_job_state(request: dict[str, Any]) -> dict[str, Any]:
    return _job_state(
        request,
        status="completed",
        cases=[
            {
                "id": request.get("case_id") or "hello-review-1",
                "lane": "work",
                "title": "Hello review",
                "status": "completed",
                "steps": [
                    {
                        "id": request.get("step_id") or "human-review",
                        "activity": "operation",
                        "status": "completed",
                        "title": "Human Review",
                        "outputs": [
                            {
                                "id": "review-decision",
                                "type": "decision",
                                "title": "Review decision",
                            }
                        ],
                    }
                ],
            }
        ],
    )


def _completed_job_state(request: dict[str, Any]) -> dict[str, Any]:
    action_input = _action_input(request)
    cases = []
    for index in range(1, _bounded_count(action_input) + 1):
        cases.append({
            "id": f"hello-case-{index}",
            "lane": "work",
            "title": f"Hello case {index}",
            "status": "completed",
            "steps": [
                {
                    "id": f"hello-case-{index}-complete",
                    "activity": "operation",
                    "status": "completed",
                    "title": "Say hello",
                    "outputs": [
                        {
                            "id": f"hello-case-{index}-message",
                            "type": "message",
                            "title": f"Hello case {index}",
                        }
                    ],
                }
            ],
        })
    return _job_state(request, status="completed", cases=cases)


def _job_state(
    request: dict[str, Any],
    *,
    status: str,
    cases: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "job": {
            "id": str(request.get("job_id") or "local-v2-job"),
            "agent_slug": str(request.get("agent_slug") or "hello-world-ai-agent"),
            "mission_id": str(request.get("mission_id") or "local-mission"),
            "status": status,
            "source": {"type": "fresh_start"},
        },
        "cases": cases,
    }


def _human_review_fields() -> list[dict[str, Any]]:
    return [
        {
            "id": "approved",
            "label": "Approve this case",
            "type": "boolean",
            "required": True,
        },
        {
            "id": "comment",
            "label": "Comment",
            "type": "string",
            "required": False,
        },
    ]


def _ok_result(effect_type: str, **effect: Any) -> dict[str, Any]:
    return {
        "status": "ok",
        "effects": [{"type": effect_type, **effect}],
    }


def _action_input(request: dict[str, Any]) -> dict[str, Any]:
    value = request.get("input")
    return value if isinstance(value, dict) else {}


def _request_dict(request: Any) -> dict[str, Any]:
    if isinstance(request, dict):
        return request
    if hasattr(request, "model_dump"):
        return request.model_dump(mode="python")
    raise TypeError(f"Unsupported request type: {type(request).__name__}")
