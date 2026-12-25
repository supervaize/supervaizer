# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Workbench job pages: monitor, stop, status, console, history.

Calls go over HTTP on the real Cases and Jobs registries; template input is
read from the recorded TemplateResponse call.
"""

import sys
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from jinja2 import Environment
from pytest_mock import MockerFixture

from supervaizer import ActionMethod, ActionMethods, CaseNodeUpdate
from supervaizer.admin import workbench_routes
from supervaizer.contracts import ActionRequest, ActionResult
from tests.workbench_rig import AGENT_NAME, JOB_ID, WorkbenchRig


class TestJobMonitor:
    def monitor(self, rig: WorkbenchRig) -> dict[str, Any]:
        page = rig.get(rig.job_url())
        assert page.status == 200
        assert page.template == "workbench_monitor.html"
        return page.context

    def test_unknown_job_shows_a_notice(self, workbench: WorkbenchRig) -> None:
        response = workbench.get(workbench.url("/jobs/nope")).response
        assert response.status_code == 200
        assert "Job not found" in response.text

    def test_unknown_agent_is_404(self, workbench: WorkbenchRig) -> None:
        response = workbench.get(
            workbench.url(f"/jobs/{JOB_ID}", slug="nobody")
        ).response
        assert response.status_code == 404

    def test_context_names_the_job_slug_and_cases(
        self, workbench: WorkbenchRig
    ) -> None:
        context = self.monitor(workbench)
        assert context["agent_slug"] == workbench.agent.slug
        assert context["job"] is workbench.job
        [entry] = context["cases_data"]
        assert entry == {"case": workbench.case}


class TestConsole:
    @pytest.fixture(autouse=True)
    def _buffer(self, mocker: MockerFixture) -> None:
        entries = [
            {"timestamp": f"t{n}", "level": "INFO", "message": f"m{n}"}
            for n in range(3)
        ]
        mocker.patch.object(workbench_routes, "_workbench_log_buffer", entries)

    def test_returns_entries_after_last_index(self, workbench: WorkbenchRig) -> None:
        page = workbench.get(workbench.url("/console?last_index=1"))
        assert page.template == "workbench_console.html"
        assert [e["message"] for e in page.context["entries"]] == ["m1", "m2"]
        assert page.context["next_index"] == 3
        assert page.context["agent_slug"] == workbench.agent.slug

    @pytest.mark.parametrize("query", ["", "?last_index=abc", "?last_index="])
    def test_missing_or_bad_index_starts_from_the_beginning(
        self, workbench: WorkbenchRig, query: str
    ) -> None:
        page = workbench.get(workbench.url(f"/console{query}"))
        assert len(page.context["entries"]) == 3

    def test_index_past_the_end_gives_no_entries(self, workbench: WorkbenchRig) -> None:
        page = workbench.get(workbench.url("/console?last_index=9"))
        assert page.context["entries"] == []
        assert page.context["next_index"] == 3


class TestJobsList:
    def test_lists_the_agent_jobs_newest_first(self, workbench: WorkbenchRig) -> None:
        older = workbench.job
        older_dt = older.created_at
        newer = type(older).new(
            job_context=older.job_context.model_copy(update={"job_id": "wb-job-2"}),
            agent_name=AGENT_NAME,
        )
        assert newer.created_at >= older_dt
        page = workbench.get(workbench.url("/jobs"))
        assert page.template == "workbench_jobs_list.html"
        assert page.context["agent_slug"] == workbench.agent.slug
        assert [j.id for j in page.context["jobs"]] == [newer.id, older.id]

    def test_unknown_agent_is_404(self, workbench: WorkbenchRig) -> None:
        assert workbench.get(workbench.url("/jobs", slug="nobody")).status == 404


def test_every_admin_template_compiles() -> None:
    """A template with a syntax error only fails when a page renders it."""
    env = workbench_routes.templates.env
    assert isinstance(env, Environment)
    names = env.list_templates(extensions=["html"])
    assert names
    for name in names:
        env.get_template(name)


def test_monitor_renders_scheduled_step_controls(workbench: WorkbenchRig) -> None:
    workbench.case.updates = [
        CaseNodeUpdate(
            name="later",
            scheduled_at=datetime(2030, 1, 1, tzinfo=UTC),
            scheduled_status="pending",
        )
    ]
    response = workbench.get(workbench.job_url()).response
    assert response.status_code == 200
    assert "later" in response.text


@pytest.mark.parametrize(
    ("scenario", "status_code", "expected_error"),
    [
        ("success", 200, ""),
        ("exception", 500, "Scheduled action failed"),
        ("error result", 500, "Scheduled action returned an error result"),
        ("ambiguous", 500, "matches multiple actions"),
    ],
)
def test_execute_now_awaits_scheduled_handler(
    workbench: WorkbenchRig,
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    status_code: int,
    expected_error: str,
) -> None:
    module = ModuleType("workbench_scheduled_action")
    method_path = f"{module.__name__}.execute"
    custom = ActionMethod(method=method_path, params={"label": "custom"})
    workbench.agent.action_methods = ActionMethods(
        custom={
            "follow_up": custom,
            "other": ActionMethod(method=f"{module.__name__}.other"),
        },
        refresh=ActionMethod(method=method_path, params={"label": "refresh"})
        if scenario == "ambiguous"
        else None,
    )
    step = CaseNodeUpdate(
        name="follow up",
        scheduled_at=datetime(2030, 1, 1, tzinfo=UTC),
        scheduled_status="pending",
        scheduled_method=method_path,
    )
    workbench.case.updates = [step]
    calls: list[tuple[str | None, str, str | None]] = []

    async def execute(*, request: ActionRequest, label: str) -> ActionResult:
        calls.append((step.scheduled_status, label, request.case_id))
        if scenario == "exception":
            raise RuntimeError("Scheduled action failed")
        return ActionResult(status="error" if scenario == "error result" else "ok")

    module.__dict__["execute"] = execute
    monkeypatch.setitem(sys.modules, module.__name__, module)
    response = workbench.request(
        "POST", workbench.job_url(f"/steps/{workbench.case.id}/0/execute")
    ).response

    expected_calls = (
        [] if scenario == "ambiguous" else [("executing", "custom", workbench.case.id)]
    )
    expected_status = "completed" if status_code == 200 else "failed"
    assert calls == expected_calls
    assert response.status_code == status_code
    assert response.json()["status"] == step.scheduled_status == expected_status
    if scenario == "ambiguous":
        assert expected_error in response.json()["message"]
    elif expected_error:
        assert response.json()["message"] == f"Execution failed: {expected_error}"
