# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Characterize local scheduled-step polling and case scheduling behavior."""

import asyncio
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import pytest

from supervaizer import (
    Account,
    ActionMethod,
    ActionMethods,
    Agent,
    Case,
    CaseNodeUpdate,
    EntityStatus,
    Job,
    JobContext,
    build_agent_registration,
)
from supervaizer.case import Cases
from supervaizer.contracts import ActionRequest, ActionResult
from supervaizer.job import Jobs
from supervaizer.scheduled_steps import (
    _execute_scheduled_method,
    _run_scheduled_step_loop,
    check_scheduled_step_result,
    execute_scheduled_step,
)
from supervaizer.server import Server
from supervaizer.storage import StorageManager


@dataclass
class _ScheduledAgent:
    """Minimal agent shape used by the scheduled-loop boundary."""

    name: str
    allowed_methods: set[str]

    def _declared_action_method_paths(self) -> set[str]:
        """Return the agent method allow-list."""
        return self.allowed_methods


@dataclass
class _ScheduledServer:
    """Minimal server shape used by the scheduled-loop boundary."""

    agents: list[_ScheduledAgent]


@pytest.fixture
def isolated_scheduled_state(storage_manager: StorageManager) -> Iterator[None]:
    """Reset real singleton registries and storage for each characterization."""
    del storage_manager
    Jobs().reset()
    Cases().reset()
    yield
    Jobs().reset()
    Cases().reset()


def _new_job(job_id: str, agent_name: str) -> Job:
    """Create a real in-memory job with a stable owner agent."""
    return Job.new(
        job_context=JobContext(
            workspace_id="workspace",
            job_id=job_id,
            started_by="tester",
            started_at=datetime.now(UTC),
            mission_id="mission",
            mission_name="Mission",
        ),
        agent_name=agent_name,
    )


def _new_case(account: Account, job_id: str, case_id: str = "scheduled-case") -> Case:
    """Create a real registered case with one scheduled update slot."""
    return Case(
        id=case_id,
        job_id=job_id,
        account=account,
        status=EntityStatus.IN_PROGRESS,
        name="Scheduled case",
        description="A scheduled case",
    )


def _due_update(
    *,
    method: str | None = "agent.run",
    params: dict[str, Any] | None = None,
    status: str | None = "pending",
) -> CaseNodeUpdate:
    """Build a pending update that is due immediately."""
    return CaseNodeUpdate(
        name="Scheduled step",
        scheduled_at=datetime.now(UTC) - timedelta(seconds=1),
        scheduled_method=method,
        scheduled_params=params,
        scheduled_status=status,
    )


def _server_for(agent_name: str, allowed_methods: set[str]) -> _ScheduledServer:
    """Create a server boundary with one declared agent."""
    return _ScheduledServer([_ScheduledAgent(agent_name, allowed_methods)])


def _as_server(server: _ScheduledServer) -> Server:
    """Cast the minimal runtime boundary to the loop's server contract."""
    return cast(Server, server)


def _cancel_after_iterations(
    iterations: int = 1,
) -> tuple[Callable[[float], Any], list[float]]:
    """Return a sleep coroutine that stops polling after the given passes."""
    sleep_calls: list[float] = []

    async def sleep_once_then_cancel(delay: float) -> None:
        sleep_calls.append(delay)
        if len(sleep_calls) == iterations + 1:
            raise asyncio.CancelledError

    return sleep_once_then_cancel, sleep_calls


@pytest.mark.asyncio
async def test_scheduled_loop_logs_unresolved_job_context(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del isolated_scheduled_state
    case = _new_case(account_fixture, "missing-job", "missing-job-case")
    update = _due_update(method="owner.run")
    case.updates = [update]
    messages: list[str] = []
    sleep, _ = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)
    monkeypatch.setattr("supervaizer.scheduled_steps.log.warning", messages.append)

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(_as_server(_server_for("owner-agent", set())))

    assert update.scheduled_status == "failed"
    assert len(messages) == 1
    assert all(
        value in messages[0]
        for value in ("Scheduled step", "missing-job", "missing-job-case")
    )


def test_cases_returns_only_pending_due_scheduled_steps(
    isolated_scheduled_state: None, account_fixture: Account
) -> None:
    """Only pending updates at or before the current UTC time are due."""
    del isolated_scheduled_state
    case = _new_case(account_fixture, "due-job")
    due = _due_update()
    case.updates = [
        due,
        CaseNodeUpdate(
            name="Future step",
            scheduled_at=datetime.now(UTC) + timedelta(seconds=1),
            scheduled_status="pending",
        ),
        CaseNodeUpdate(
            name="Completed step",
            scheduled_at=datetime.now(UTC) - timedelta(seconds=1),
            scheduled_status="completed",
        ),
        CaseNodeUpdate(name="Ordinary step"),
    ]

    assert Cases().get_due_scheduled_steps() == [(case, 0, due)]


def test_cancel_scheduled_steps_cancels_each_pending_scheduled_update(
    isolated_scheduled_state: None, account_fixture: Account
) -> None:
    """Cancellation affects pending scheduled updates, regardless of due time."""
    del isolated_scheduled_state
    case = _new_case(account_fixture, "cancel-job")
    due = _due_update()
    future = CaseNodeUpdate(
        name="Future step",
        scheduled_at=datetime.now(UTC) + timedelta(hours=1),
        scheduled_status="pending",
    )
    executing = _due_update(status="executing")
    unscheduled = CaseNodeUpdate(name="Ordinary step", scheduled_status="pending")
    case.updates = [due, future, executing, unscheduled]

    case.cancel_scheduled_steps()

    assert due.scheduled_status == "cancelled"
    assert future.scheduled_status == "cancelled"
    assert executing.scheduled_status == "executing"
    assert unscheduled.scheduled_status == "pending"


@pytest.mark.asyncio
async def test_scheduled_loop_completes_owned_allowed_step_with_default_params(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The loop passes an empty parameter map to the owning agent allow-list."""
    del isolated_scheduled_state
    job = _new_job("allowed-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    job.add_case_id(case.id)
    update = _due_update(method="owner.run")
    case.updates = [update]
    calls: list[tuple[str, dict[str, Any], set[str] | None]] = []

    def execute(
        method: str, params: dict[str, Any], allowed_methods: set[str] | None
    ) -> None:
        calls.append((method, params, allowed_methods))

    sleep, sleep_calls = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)
    monkeypatch.setattr(
        "supervaizer.scheduled_steps._execute_scheduled_method", execute
    )

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(
            _as_server(_server_for("owner-agent", {"owner.run"}))
        )

    assert sleep_calls == [60, 60]
    assert calls == [("owner.run", {}, {"owner.run"})]
    assert update.scheduled_status == "completed"


@pytest.mark.asyncio
async def test_scheduled_loop_skips_a_due_step_without_a_method(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A due update without a method remains pending and never executes."""
    del isolated_scheduled_state
    job = _new_job("missing-method-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    job.add_case_id(case.id)
    update = _due_update(method=None)
    case.updates = [update]
    sleep, _sleep_calls = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)

    def should_not_execute(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("A missing scheduled method must not execute")

    monkeypatch.setattr(
        "supervaizer.scheduled_steps._execute_scheduled_method", should_not_execute
    )

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(_as_server(_server_for("owner-agent", set())))

    assert update.scheduled_status == "pending"


@pytest.mark.asyncio
@pytest.mark.parametrize("ambiguous", [False, True])
async def test_scheduled_loop_fails_orphaned_or_ambiguous_job_ownership(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
    ambiguous: bool,
) -> None:
    """A step fails when no single registered job owns its case."""
    del isolated_scheduled_state
    job_id = "ambiguous-job" if ambiguous else "orphan-job"
    case = _new_case(account_fixture, job_id)
    update = _due_update(method="owner.run")
    case.updates = [update]
    if ambiguous:
        first_job = _new_job(job_id, "first-agent")
        second_job = _new_job(job_id, "second-agent")
        first_job.add_case_id(case.id)
        second_job.add_case_id(case.id)
    sleep, _sleep_calls = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)

    def should_not_execute(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("An unresolved job must not execute")

    monkeypatch.setattr(
        "supervaizer.scheduled_steps._execute_scheduled_method", should_not_execute
    )

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(
            _as_server(_server_for("owner-agent", {"owner.run"}))
        )

    assert update.scheduled_status == "failed"


@pytest.mark.asyncio
async def test_scheduled_loop_marks_a_step_failed_when_execution_raises(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An execution exception becomes a failed scheduled-step state."""
    del isolated_scheduled_state
    job = _new_job("failed-step-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    job.add_case_id(case.id)
    update = _due_update(method="owner.run", params={"value": "input"})
    case.updates = [update]
    sleep, _sleep_calls = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)

    def fail_execute(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("execution failed")

    monkeypatch.setattr(
        "supervaizer.scheduled_steps._execute_scheduled_method", fail_execute
    )

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(
            _as_server(_server_for("owner-agent", {"owner.run"}))
        )

    assert update.scheduled_status == "failed"


@pytest.mark.asyncio
async def test_scheduled_loop_recovers_after_a_polling_error(
    isolated_scheduled_state: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A polling error does not stop the next loop iteration."""
    del isolated_scheduled_state
    calls = 0

    def get_due_steps_after_one_error() -> list[tuple[Any, ...]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary storage error")
        return []

    sleep, sleep_calls = _cancel_after_iterations(iterations=2)
    monkeypatch.setattr(
        Cases(), "get_due_scheduled_steps", get_due_steps_after_one_error
    )
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(_as_server(_server_for("owner-agent", set())))

    assert calls == 2
    assert sleep_calls == [60, 60, 60]


@pytest.mark.asyncio
@pytest.mark.parametrize("first_problem", ["missing-method", "orphan"])
async def test_scheduled_loop_continues_after_unrunnable_step(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
    first_problem: str,
) -> None:
    del isolated_scheduled_state
    first_case = _new_case(account_fixture, "orphan-job", "first-case")
    first = _due_update(
        method=None if first_problem == "missing-method" else "owner.run"
    )
    first_case.updates = [first]
    job = _new_job("next-job", "owner-agent")
    next_case = _new_case(account_fixture, job.id, "next-case")
    job.add_case_id(next_case.id)
    next_step = _due_update(method="owner.run", params={"value": "ok"})
    next_case.updates = [next_step]
    observed: list[tuple[str, dict[str, Any], set[str] | None, str | None]] = []

    def execute(
        method: str, params: dict[str, Any], allowed_methods: set[str] | None
    ) -> None:
        observed.append((method, params, allowed_methods, next_step.scheduled_status))

    sleep, _calls = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)
    monkeypatch.setattr(
        "supervaizer.scheduled_steps._execute_scheduled_method", execute
    )

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(
            _as_server(_server_for("owner-agent", {"owner.run"}))
        )

    assert first.scheduled_status == (
        "pending" if first_problem == "missing-method" else "failed"
    )
    assert next_step.scheduled_status == "completed"
    assert observed == [("owner.run", {"value": "ok"}, {"owner.run"}, "executing")]


@pytest.mark.asyncio
@pytest.mark.parametrize("owner_is_registered", [True, False])
async def test_scheduled_loop_rejects_methods_not_declared_by_owner(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
    owner_is_registered: bool,
) -> None:
    del isolated_scheduled_state
    invoked: list[bool] = []
    module = ModuleType("unlisted_scheduled_method")
    module.__dict__["run"] = lambda: invoked.append(True)
    monkeypatch.setitem(sys.modules, module.__name__, module)

    job = _new_job("restricted-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    job.add_case_id(case.id)
    step = _due_update(method=f"{module.__name__}.run")
    case.updates = [step]
    server = (
        _server_for("owner-agent", {"different.method"})
        if owner_is_registered
        else _server_for("other-agent", {f"{module.__name__}.run"})
    )
    sleep, _calls = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(_as_server(server))

    assert step.scheduled_status == "failed"
    assert invoked == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("new_status", "scheduled_minutes"),
    [
        ("cancelled", -1),
        ("completed", -1),
        ("pending", 5),
        ("pending", None),
        ("pending", 0),
    ],
)
async def test_scheduled_loop_rechecks_later_steps_after_awaiting(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
    new_status: str,
    scheduled_minutes: int | None,
) -> None:
    del isolated_scheduled_state
    module = ModuleType("scheduled_queue_changes")
    first_method = f"{module.__name__}.first"
    later_method = f"{module.__name__}.later"
    job = _new_job("queued-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    job.add_case_id(case.id)
    first_step = _due_update(method=first_method)
    later_step = _due_update(method=later_method)
    case.updates = [first_step, later_step]
    now = datetime.now(UTC)
    new_schedule = (
        now + timedelta(minutes=scheduled_minutes)
        if scheduled_minutes is not None
        else None
    )
    monkeypatch.setattr(
        "supervaizer.scheduled_steps.datetime", SimpleNamespace(now=lambda _tz: now)
    )
    invoked: list[str] = []

    async def first() -> None:
        invoked.append("first")
        object.__setattr__(later_step, "scheduled_status", new_status)
        object.__setattr__(later_step, "scheduled_at", new_schedule)

    module.__dict__["first"] = first
    module.__dict__["later"] = lambda: invoked.append("later")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    sleep, _calls = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)
    server = _server_for(job.agent_name, {first_method, later_method})

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(_as_server(server))

    still_due = scheduled_minutes == 0
    assert invoked == (["first", "later"] if still_due else ["first"])
    assert first_step.scheduled_status == "completed"
    assert later_step.scheduled_status == ("completed" if still_due else new_status)
    assert later_step.scheduled_at == new_schedule


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("index", "expected_step_id"),
    [(0, "0"), (None, "Scheduled step")],
    ids=["indexed", "named"],
)
@pytest.mark.parametrize(
    ("via_poll_loop", "error_result"),
    [
        (False, None),
        (True, None),
        (True, ActionResult(status="error")),
        (True, {"status": "error"}),
    ],
    ids=["direct", "polling-success", "polling-action-error", "polling-dict-error"],
)
async def test_execute_scheduled_step_dispatches_action_request(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
    index: int | None,
    expected_step_id: str,
    via_poll_loop: bool,
    error_result: ActionResult | dict[str, str] | None,
) -> None:
    """Each declared-action dispatch path provides the handler request context."""
    del isolated_scheduled_state

    seen: list[ActionRequest] = []
    module = ModuleType("scheduled_action_dispatch")

    def follow_up(*, request: ActionRequest) -> dict[str, str]:
        seen.append(request)
        return {"status": "ok", "note": request.input.get("note", "")}

    async def async_follow_up(
        *, request: ActionRequest
    ) -> ActionResult | dict[str, str]:
        assert update.scheduled_status == "executing"
        result = follow_up(request=request)
        return error_result if error_result is not None else result

    module.__dict__["follow_up"] = async_follow_up if via_poll_loop else follow_up
    monkeypatch.setitem(sys.modules, module.__name__, module)

    agent = Agent(
        name="Scheduler Agent",
        version="1.0.0",
        description="scheduled dispatch",
        registration=build_agent_registration(
            agent_slug="scheduler-agent",
            display_name="Scheduler Agent",
            a2ui_catalog_version="scheduler.1",
            actions=["agent.custom.follow_up"],
            surfaces=["agent.custom.follow_up"],
        ),
        action_methods=ActionMethods(
            custom={
                "follow_up": ActionMethod(
                    method=f"{module.__name__}.follow_up",
                    params={},
                )
            }
        ),
    )
    job = _new_job("action-job", agent.name)
    case = _new_case(account_fixture, job.id)
    job.add_case_id(case.id)
    update = _due_update(
        method=f"{module.__name__}.follow_up",
        params={"note": "later"},
    )
    update.index = index

    if not via_poll_loop:
        result = execute_scheduled_step(
            agent=agent,
            job=job,
            case=case,
            update=update,
        )
        assert result == {"status": "ok", "note": "later"}
    else:
        case.updates = [update]
        sleep, _sleep_calls = _cancel_after_iterations()
        monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)

        with pytest.raises(asyncio.CancelledError):
            await _run_scheduled_step_loop(
                _as_server(_ScheduledServer([cast(_ScheduledAgent, agent)]))
            )

        assert update.scheduled_status == (
            "failed" if error_result is not None else "completed"
        )
    assert len(seen) == 1

    request = seen[0]
    assert request.action == "agent.custom.follow_up"
    assert request.surface == "agent.custom.follow_up"
    assert request.job_id == job.id
    assert request.case_id == case.id
    assert request.step_id == expected_step_id
    assert request.input == {"note": "later"}
    assert request.actor.user_id == "tester"
    assert request.workspace.id == "workspace"
    assert request.mission_id == "mission"
    assert request.mission is not None
    assert request.mission.id == "mission"
    assert request.mission.name == "Mission"


@pytest.mark.parametrize("allowed", [True, False])
def test_scheduled_method_enforces_owning_agent_allowlist(
    monkeypatch: pytest.MonkeyPatch, allowed: bool
) -> None:
    called: list[str] = []
    module = ModuleType("scheduled_allowlist_test")

    def run(value: str) -> str:
        called.append(value)
        return "done"

    module.__dict__["run"] = run
    monkeypatch.setitem(sys.modules, module.__name__, module)
    method = "scheduled_allowlist_test.run"
    allowlist = {method} if allowed else set()

    if allowed:
        assert _execute_scheduled_method(method, {"value": "safe"}, allowlist) == "done"
        assert called == ["safe"]
    else:
        with pytest.raises(ValueError, match="not an allowed agent method"):
            _execute_scheduled_method(method, {"value": "unsafe"}, allowlist)
        assert called == []


def test_scheduled_action_uses_fallback_identifiers(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unnamed steps and jobs without a starter still identify their action."""
    del isolated_scheduled_state
    seen: list[ActionRequest] = []
    module = ModuleType("scheduled_fallback_identifiers")

    def follow_up(*, request: ActionRequest) -> None:
        seen.append(request)

    module.__dict__["follow_up"] = follow_up
    monkeypatch.setitem(sys.modules, module.__name__, module)
    agent = Agent(
        name="Scheduler Agent",
        version="1.0.0",
        description="scheduled dispatch",
        registration=build_agent_registration(
            agent_slug="scheduler-agent",
            display_name="Scheduler Agent",
            a2ui_catalog_version="scheduler.1",
            actions=["agent.custom.follow_up"],
            surfaces=["agent.custom.follow_up"],
        ),
        action_methods=ActionMethods(
            custom={
                "follow_up": ActionMethod(
                    method=f"{module.__name__}.follow_up", params={}
                )
            }
        ),
    )
    job = _new_job("fallback-job", agent.name)
    job.job_context.started_by = ""
    case = _new_case(account_fixture, job.id)
    update = _due_update(method=f"{module.__name__}.follow_up")
    update.name = None

    execute_scheduled_step(agent=agent, job=job, case=case, update=update)

    assert len(seen) == 1
    assert seen[0].step_id == "scheduled"
    assert seen[0].actor.user_id == "scheduled-step"


def test_execute_scheduled_step_runs_declared_plain_method(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del isolated_scheduled_state
    module = ModuleType("scheduled_plain_method")
    module.__dict__["run"] = lambda value: f"received:{value}"
    monkeypatch.setitem(sys.modules, module.__name__, module)
    method = f"{module.__name__}.run"
    agent = SimpleNamespace(
        action_ids=[], _declared_action_method_paths=lambda: {method}
    )
    job = _new_job("plain-method-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    update = _due_update(method=method, params={"value": "input"})

    assert (
        execute_scheduled_step(
            agent=cast(Agent, agent), job=job, case=case, update=update
        )
        == "received:input"
    )


def test_execute_scheduled_step_runs_plain_method_in_nested_module(
    isolated_scheduled_state: None,
    account_fixture: Account,
) -> None:
    del isolated_scheduled_state
    method = "urllib.parse.quote"
    agent = SimpleNamespace(
        action_ids=[], _declared_action_method_paths=lambda: {method}
    )
    job = _new_job("nested-method-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    update = _due_update(method=method, params={"string": "a b"})

    assert (
        execute_scheduled_step(
            agent=cast(Agent, agent), job=job, case=case, update=update
        )
        == "a%20b"
    )


def test_execute_scheduled_step_rejects_plain_method_without_owner(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del isolated_scheduled_state
    called: list[bool] = []
    module = ModuleType("scheduled_unowned_method")
    module.__dict__["run"] = lambda: called.append(True)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    job = _new_job("unowned-method-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    update = _due_update(method=f"{module.__name__}.run")

    with pytest.raises(ValueError, match="not an allowed agent method"):
        execute_scheduled_step(agent=None, job=job, case=case, update=update)

    assert called == []


def test_scheduled_step_ignores_actions_for_other_methods(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del isolated_scheduled_state
    module = ModuleType("scheduled_other_action")
    module.__dict__["run"] = lambda: "plain result"
    monkeypatch.setitem(sys.modules, module.__name__, module)
    method = f"{module.__name__}.run"
    agent = SimpleNamespace(
        action_ids=["other"],
        action_method_for_action=lambda _action: SimpleNamespace(method="other.run"),
        _declared_action_method_paths=lambda: {method},
    )
    job = _new_job("other-action-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    update = _due_update(method=method)

    assert (
        execute_scheduled_step(
            agent=cast(Agent, agent), job=job, case=case, update=update
        )
        == "plain result"
    )


def test_scheduled_step_reports_conflicting_action_methods(
    isolated_scheduled_state: None, account_fixture: Account
) -> None:
    del isolated_scheduled_state
    method = "agent.follow_up"
    agent = SimpleNamespace(
        action_ids=["first", "second"],
        action_method_for_action=lambda _action: SimpleNamespace(method=method),
        _declared_action_method_paths=lambda: {method},
    )
    job = _new_job("conflicting-action-job", "owner-agent")
    case = _new_case(account_fixture, job.id)

    with pytest.raises(ValueError) as error:
        execute_scheduled_step(
            agent=cast(Agent, agent),
            job=job,
            case=case,
            update=_due_update(method=method),
        )

    assert all(value in str(error.value) for value in (method, "first", "second"))


@pytest.mark.asyncio
async def test_scheduled_loop_reports_step_execution_failure(
    isolated_scheduled_state: None,
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del isolated_scheduled_state
    job = _new_job("logging-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    job.add_case_id(case.id)
    step = _due_update(method="owner.run")
    case.updates = [step]
    messages: list[str] = []

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("handler unavailable")

    sleep, _ = _cancel_after_iterations()
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)
    monkeypatch.setattr("supervaizer.scheduled_steps._execute_scheduled_method", fail)
    monkeypatch.setattr("supervaizer.scheduled_steps.log.error", messages.append)

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(
            _as_server(_server_for("owner-agent", {"owner.run"}))
        )

    assert step.scheduled_status == "failed"
    assert len(messages) == 1
    assert "Scheduled step" in messages[0]
    assert "handler unavailable" in messages[0]


@pytest.mark.asyncio
async def test_scheduled_loop_reports_polling_failure(
    isolated_scheduled_state: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    del isolated_scheduled_state
    messages: list[str] = []

    def fail_poll() -> list[tuple[Any, ...]]:
        raise RuntimeError("storage unavailable")

    sleep, _ = _cancel_after_iterations()
    monkeypatch.setattr(Cases(), "get_due_scheduled_steps", fail_poll)
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)
    monkeypatch.setattr("supervaizer.scheduled_steps.log.error", messages.append)

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(_as_server(_server_for("owner-agent", set())))

    assert len(messages) == 1
    assert "Scheduled step loop" in messages[0]
    assert "storage unavailable" in messages[0]


def test_execute_scheduled_step_reports_missing_method(
    isolated_scheduled_state: None, account_fixture: Account
) -> None:
    del isolated_scheduled_state
    job = _new_job("missing-method-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    update = _due_update(method=None)

    with pytest.raises(ValueError) as error:
        execute_scheduled_step(agent=None, job=job, case=case, update=update)

    assert str(error.value) == "Scheduled step has no scheduled_method"


def test_scheduled_action_accepts_context_without_mission_name(
    isolated_scheduled_state: None, account_fixture: Account
) -> None:
    del isolated_scheduled_state
    requests: list[ActionRequest] = []
    method = "agent.follow_up"
    agent = SimpleNamespace(
        slug="agent",
        action_ids=["agent.custom.follow_up"],
        action_method_for_action=lambda _action: SimpleNamespace(method=method),
        _declared_action_method_paths=lambda: {method},
        execute_action_method=lambda _action, request: requests.append(request),
    )
    job = _new_job("legacy-context-job", "owner-agent")
    case = _new_case(account_fixture, job.id)
    object.__setattr__(
        job,
        "job_context",
        SimpleNamespace(
            started_by="tester", workspace_id="workspace", mission_id="mission"
        ),
    )

    execute_scheduled_step(
        agent=cast(Agent, agent), job=job, case=case, update=_due_update(method=method)
    )

    assert len(requests) == 1
    assert requests[0].mission is not None
    assert requests[0].mission.id == "mission"
    assert requests[0].mission.name is None


@pytest.mark.asyncio
@pytest.mark.parametrize("result", [ActionResult(status="error"), {"status": "error"}])
async def test_scheduled_result_reports_action_failure(result: Any) -> None:
    with pytest.raises(ValueError) as error:
        await check_scheduled_step_result(result)

    assert str(error.value) == "Scheduled action returned an error result"
