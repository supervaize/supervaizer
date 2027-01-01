# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Shared rig for restart tests: a stored case, a new load and one scheduler pass."""

import asyncio
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from supervaizer import Account, Case, CaseNodeUpdate, EntityStatus, Job, JobContext
from supervaizer.case import Cases
from supervaizer.job import Jobs
from supervaizer.scheduled_steps import _run_scheduled_step_loop
from supervaizer.server import Server
from supervaizer.storage import StorageManager, load_running_entities_on_startup
from tests.conftest import clear_storage_singleton

METHOD = "restart_agent.run"
AGENT = "agent"


def scheduled_step(minutes: float = -1, **values: Any) -> CaseNodeUpdate:
    """A waiting step, by default one minute after its time."""
    return CaseNodeUpdate(**{
        "name": "Follow up",
        "scheduled_at": datetime.now(UTC) + timedelta(minutes=minutes),
        "scheduled_method": METHOD,
        "scheduled_status": "pending",
        **values,
    })


def stored_case(
    account: Account,
    *steps: CaseNodeUpdate,
    name: str = "one",
    agent_name: str = AGENT,
    status: EntityStatus = EntityStatus.IN_PROGRESS,
) -> Case:
    """A running job ``<name>-job`` with the case ``<name>-case``, both stored."""
    job = Job.new(
        job_context=JobContext(
            workspace_id="workspace",
            job_id=f"{name}-job",
            started_by="tester",
            started_at=datetime.now(UTC),
            mission_id="mission",
            mission_name="Mission",
        ),
        agent_name=agent_name,
    )
    case = Case(
        id=f"{name}-case",
        job_id=job.id,
        account=account,
        status=status,
        name=name,
        description="A running case",
    )
    job.add_case_id(case.id)
    for index, step in enumerate(steps, start=1):
        step.index = index
        case.updates.append(step)
    case._persist()
    # The store of ``supervaizer.job`` is not the one of the test.
    StorageManager().save_object("Job", job.to_dict)
    return case


def restart(account: Account | None = None) -> None:
    """Forget the memory of the process, open the file again and load it."""
    path = str(StorageManager().db_path)
    StorageManager().close()
    clear_storage_singleton()
    StorageManager(db_path=path)
    Jobs().reset()
    Cases().reset()
    load_running_entities_on_startup(account)


def loaded_case(name: str = "one") -> Case:
    case = Cases().get_case(f"{name}-case", job_id=f"{name}-job")
    assert case is not None
    return case


def disk_record(table: str, record_id: str) -> dict[str, Any]:
    """A record in the file itself, not through ``StorageManager``."""
    records = json.loads(StorageManager().db_path.read_text())[table].values()
    [record] = [record for record in records if record["id"] == record_id]
    return cast(dict[str, Any], record)


def disk_step(name: str = "one") -> dict[str, Any]:
    return cast(dict[str, Any], disk_record("Case", f"{name}-case")["updates"][0])


def edit_record(table: str, record_id: str, change: Callable[[Any], None]) -> None:
    """Change a stored record, as another release or a fault would have left it."""
    record = disk_record(table, record_id)
    change(record)
    with StorageManager()._lock:
        StorageManager()._db.table(table).remove(lambda doc: doc["id"] == record_id)
    StorageManager().save_object(table, record)


def scheduler_passes(
    monkeypatch: pytest.MonkeyPatch, action: Callable[[], Any], passes: int = 1
) -> None:
    """Run the scheduler loop with ``action`` as the method of the agent."""
    sleeps = 0

    async def sleep(_delay: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps > passes:
            raise asyncio.CancelledError

    module = cast(Any, SimpleNamespace(run=action))
    monkeypatch.setitem(sys.modules, "restart_agent", module)
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)
    agent = SimpleNamespace(name=AGENT, _declared_action_method_paths=lambda: {METHOD})
    server = cast(Server, SimpleNamespace(agents=[agent]))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_run_scheduled_step_loop(server))
