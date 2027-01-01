# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Scheduled steps when the registry holds a case reloaded from storage."""

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from supervaizer import (
    Account,
    Case,
    CaseNodeUpdate,
    EntityStatus,
    Job,
    JobContext,
)
from supervaizer.case import Cases
from supervaizer.job import Jobs
from supervaizer.scheduled_steps import _run_scheduled_step_loop
from supervaizer.server import Server
from supervaizer.storage import StorageManager, load_running_entities_on_startup

pytestmark = pytest.mark.usefixtures("isolated_registries")


def _running_case(account: Account, name: str, step: CaseNodeUpdate) -> Case:
    """A stored running case with one step, and its job."""
    job = Job.new(
        job_context=JobContext(
            workspace_id="workspace",
            job_id=f"{name}-job",
            started_by="tester",
            started_at=datetime.now(UTC),
            mission_id="mission",
            mission_name="Mission",
        ),
        agent_name="agent",
    )
    case = Case(
        id=f"{name}-case",
        job_id=job.id,
        account=account,
        status=EntityStatus.IN_PROGRESS,
        name=name,
        description="A running case",
    )
    job.add_case_id(case.id)
    case.updates.append(step)
    case._persist()
    # The store of ``supervaizer.job`` is not the one of the test.
    StorageManager().save_object("Job", job.to_dict)
    return case


def _due_step() -> CaseNodeUpdate:
    return CaseNodeUpdate(
        name="Due step",
        scheduled_at=datetime.now(UTC) - timedelta(seconds=1),
        scheduled_method="restored_case_agent.run",
        scheduled_status="pending",
    )


def _restore(case: Case) -> Case:
    """The case as a controller restart rebuilds it from storage."""
    # A restart starts with empty registries.
    Jobs().reset()
    Cases().reset()
    load_running_entities_on_startup()
    restored = Cases().get_case(case.id)
    assert restored is not None
    assert restored is not case
    assert isinstance(restored.updates[0], CaseNodeUpdate)
    return restored


@pytest.mark.asyncio
@pytest.mark.parametrize("scheduled", [False, True], ids=["ordinary", "scheduled"])
async def test_restored_case_does_not_block_the_steps_of_other_cases(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, scheduled: bool
) -> None:
    step = _due_step() if scheduled else CaseNodeUpdate(name="Ordinary step", cost=1.0)
    restored = _restore(_running_case(account_fixture, "restored", step))
    healthy = _running_case(account_fixture, "healthy", _due_step())
    runs: list[str] = []
    errors: list[str] = []
    passes = 0

    async def one_pass(_delay: float) -> None:
        nonlocal passes
        passes += 1
        if passes == 2:
            raise asyncio.CancelledError

    monkeypatch.setitem(
        sys.modules,
        "restored_case_agent",
        cast(Any, SimpleNamespace(run=lambda: runs.append("run"))),
    )
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", one_pass)
    monkeypatch.setattr("supervaizer.scheduled_steps.log.error", errors.append)
    agent = SimpleNamespace(
        name="agent",
        _declared_action_method_paths=lambda: {"restored_case_agent.run"},
    )

    with pytest.raises(asyncio.CancelledError):
        await _run_scheduled_step_loop(cast(Server, SimpleNamespace(agents=[agent])))

    assert errors == []
    assert healthy.updates[0].scheduled_status == "completed"
    # The step of the restored case runs too: this release stored that it waits.
    assert runs == (["run", "run"] if scheduled else ["run"])
    restored_step = restored.updates[0]
    assert restored_step.scheduled_status == ("completed" if scheduled else None)


def test_cancel_scheduled_steps_accepts_a_restored_case(
    account_fixture: Account,
) -> None:
    restored = _restore(_running_case(account_fixture, "restored", _due_step()))
    new_step = _due_step()
    restored.updates.append(new_step)
    old_step = restored.updates[0]

    restored.cancel_scheduled_steps()

    assert new_step.scheduled_status == "cancelled"
    assert old_step.scheduled_status == "cancelled"
