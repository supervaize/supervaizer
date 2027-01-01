# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The state of a scheduled step in the storage file, read from the disk."""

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
from supervaizer.event import CaseUpdateEvent
from supervaizer.scheduled_steps import _run_scheduled_step_loop
from supervaizer.server import Server
from supervaizer.storage import (
    StorageManager,
    create_case_repository,
    load_running_entities_on_startup,
)
from tests.conftest import clear_storage_singleton
from tests.workbench_rig import WorkbenchRig

pytestmark = pytest.mark.usefixtures("isolated_registries")

METHOD = "stored_step_agent.run"
DISK_FULL = "No space left on device"


def _step(minutes: int = -1, method: str | None = METHOD) -> CaseNodeUpdate:
    return CaseNodeUpdate(
        name="Follow up",
        index=1,
        scheduled_at=datetime.now(UTC) + timedelta(minutes=minutes),
        scheduled_method=method,
        scheduled_status="pending",
    )


def _stored_case(
    account: Account, *steps: CaseNodeUpdate, case_id: str = "case"
) -> Case:
    """A running case with its job, saved with ``steps``."""
    job = Job.new(
        job_context=JobContext(
            workspace_id="workspace",
            job_id=f"{case_id}-job",
            started_by="tester",
            started_at=datetime.now(UTC),
            mission_id="mission",
            mission_name="Mission",
        ),
        agent_name="agent",
    )
    case = Case(
        id=case_id,
        job_id=job.id,
        account=account,
        status=EntityStatus.IN_PROGRESS,
        name="Case",
        description="A running case",
    )
    job.add_case_id(case.id)
    case.updates.extend(steps)
    case._persist()
    return case


def _disk_case(case_id: str = "case") -> dict[str, Any] | None:
    """The record of a case in the file itself, not through ``StorageManager``."""
    tables = json.loads(StorageManager().db_path.read_text())
    records = tables.get("Case", {}).values()
    return next((record for record in records if record["id"] == case_id), None)


def _disk_step(case_id: str = "case") -> dict[str, Any]:
    record = _disk_case(case_id)
    assert record is not None
    return cast(dict[str, Any], record["updates"][0])


def _refuse_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    def write(*_args: object) -> None:
        raise OSError(DISK_FULL)

    monkeypatch.setattr("tinydb.storages.JSONStorage.write", write)


def _one_pass(monkeypatch: pytest.MonkeyPatch, action: Callable[[], Any]) -> list[str]:
    """Run one pass of the loop with ``action`` as the agent method. Return the errors."""
    passes = 0
    errors: list[str] = []

    async def sleep(_delay: float) -> None:
        nonlocal passes
        passes += 1
        if passes == 2:
            raise asyncio.CancelledError

    module = cast(Any, SimpleNamespace(run=action))
    monkeypatch.setitem(sys.modules, "stored_step_agent", module)
    monkeypatch.setattr("supervaizer.scheduled_steps.asyncio.sleep", sleep)
    monkeypatch.setattr("supervaizer.scheduled_steps.log.error", errors.append)
    agent = SimpleNamespace(
        name="agent", _declared_action_method_paths=lambda: {METHOD}
    )
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            _run_scheduled_step_loop(cast(Server, SimpleNamespace(agents=[agent])))
        )
    return errors


@pytest.mark.parametrize("final", ["completed", "failed"])
def test_loop_stores_executing_then_the_final_status(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, final: str
) -> None:
    case = _stored_case(account_fixture, _step())
    during: list[str] = []

    def action() -> dict[str, str]:
        during.append(_disk_step()["scheduled_status"])
        return {"status": "error" if final == "failed" else "ok"}

    _one_pass(monkeypatch, action)

    assert during == ["executing"]
    assert _disk_step()["scheduled_status"] == final
    assert case.updates[0].scheduled_status == final


def test_loop_runs_a_step_without_file_storage(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    clear_storage_singleton()
    try:
        storage = StorageManager(db_path=":memory:")
        case = _stored_case(account_fixture, _step())
        runs: list[str] = []

        assert _one_pass(monkeypatch, lambda: runs.append("run")) == []

        assert runs == ["run"]
        assert case.updates[0].scheduled_status == "completed"
        [record] = storage.get_objects("Case")
        assert record["updates"][0]["scheduled_status"] == "completed"
    finally:
        clear_storage_singleton()


def test_loop_stores_the_failure_of_a_step_without_a_job(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _stored_case(account_fixture, _step())
    case.job_id = "gone"

    _one_pass(monkeypatch, lambda: pytest.fail("the step ran"))

    assert _disk_step()["scheduled_status"] == "failed"


def test_loop_does_not_run_a_step_when_the_first_save_fails(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _stored_case(account_fixture, _step())
    runs: list[str] = []

    with monkeypatch.context() as full_disk:
        _refuse_writes(full_disk)
        errors = _one_pass(full_disk, lambda: runs.append("run"))

    assert runs == []
    assert case.updates[0].scheduled_status == "pending"
    assert _disk_step()["scheduled_status"] == "pending"
    assert errors == [
        (
            "[Scheduled step] Not run: Follow up in case case, "
            f"its status was not stored: {DISK_FULL}"
        )
    ]

    _one_pass(monkeypatch, lambda: runs.append("run"))
    assert runs == ["run"]
    assert _disk_step()["scheduled_status"] == "completed"


def test_step_keeps_its_final_status_when_the_last_save_fails(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _stored_case(account_fixture, _step())

    errors = _one_pass(monkeypatch, lambda: _refuse_writes(monkeypatch))

    assert case.updates[0].scheduled_status == "completed"
    assert _disk_step()["scheduled_status"] == "executing"
    assert errors == [
        (
            "[Scheduled step] Status 'completed' of Follow up in case case "
            f"was not stored: {DISK_FULL}"
        )
    ]


def test_deleted_case_does_not_run_and_does_not_come_back(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stored_case(account_fixture, _step())
    StorageManager().delete_object("Case", "case")

    _one_pass(monkeypatch, lambda: pytest.fail("the step ran"))

    assert _disk_case() is None


def test_refused_step_does_not_stop_the_steps_of_other_cases(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stored_case(account_fixture, _step(), case_id="deleted")
    _stored_case(account_fixture, _step())
    StorageManager().delete_object("Case", "deleted")
    infos: list[str] = []
    monkeypatch.setattr("supervaizer.scheduled_steps.log.info", infos.append)

    errors = _one_pass(monkeypatch, lambda: None)

    assert len(errors) == 1
    assert _disk_step()["scheduled_status"] == "completed"
    assert infos == [
        "[Scheduled step] Executing: Follow up",
        "[Scheduled step] Completed: Follow up",
    ]


def test_case_deleted_during_its_step_does_not_come_back(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _stored_case(account_fixture, _step())

    _one_pass(monkeypatch, lambda: StorageManager().delete_object("Case", "case"))

    assert case.updates[0].scheduled_status == "completed"
    assert _disk_case() is None


def test_admin_status_change_stays(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stored_case(account_fixture, _step())
    record = StorageManager().get_object_by_id("Case", "case")
    assert record is not None
    StorageManager().save_object("Case", {**record, "status": "cancelled"})

    _one_pass(monkeypatch, lambda: None)

    stored = _disk_case()
    assert stored is not None
    assert stored["status"] == "cancelled"
    assert stored["updates"][0]["scheduled_status"] == "completed"


def test_replaced_step_does_not_run(account_fixture: Account) -> None:
    old = _step()
    case = _stored_case(account_fixture, old)
    case.updates[0] = _step()

    with pytest.raises(LookupError, match="no longer has the step Follow up"):
        case.change_scheduled_step(old, scheduled_status="executing")

    assert old.scheduled_status == "pending"


def test_cancel_scheduled_steps_is_stored(account_fixture: Account) -> None:
    done = _step()
    done.scheduled_status = "completed"
    case = _stored_case(account_fixture, _step(60), done)

    case.cancel_scheduled_steps()

    record = _disk_case()
    assert record is not None
    statuses = [step["scheduled_status"] for step in record["updates"]]
    assert statuses == ["cancelled", "completed"]


def test_cancel_scheduled_steps_can_be_repeated_after_a_refused_save(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _stored_case(account_fixture, _step())
    with monkeypatch.context() as full_disk:
        _refuse_writes(full_disk)
        with pytest.raises(OSError, match=DISK_FULL):
            case.cancel_scheduled_steps()
    assert case.updates[0].scheduled_status == "cancelled"
    assert _disk_step()["scheduled_status"] == "pending"

    case.cancel_scheduled_steps()

    assert _disk_step()["scheduled_status"] == "cancelled"


def test_cancel_scheduled_steps_accepts_a_deleted_case(
    account_fixture: Account,
) -> None:
    case = _stored_case(account_fixture, _step())
    StorageManager().delete_object("Case", "case")

    case.cancel_scheduled_steps()

    assert case.updates[0].scheduled_status == "cancelled"
    assert _disk_case() is None


class TestWorkbench:
    """The step controls of the workbench page."""

    @pytest.fixture
    def step(self, storage_manager: StorageManager, workbench: WorkbenchRig) -> Any:
        step = _step(60, method=None)
        workbench.case.updates.append(step)
        workbench.case._persist()
        return step

    def post(self, rig: WorkbenchRig, control: str, **kwargs: Any) -> Any:
        url = rig.job_url(f"/steps/{rig.case.id}/0/{control}")
        method = "PATCH" if control == "schedule" else "POST"
        return rig.request(method, url, **kwargs).response

    @pytest.mark.parametrize("final", ["completed", "failed"])
    def test_run_now_stores_executing_then_the_final_status(
        self,
        workbench: WorkbenchRig,
        step: CaseNodeUpdate,
        monkeypatch: pytest.MonkeyPatch,
        final: str,
    ) -> None:
        during: list[str] = []

        def execute(**_kwargs: Any) -> dict[str, str]:
            during.append(_disk_step(workbench.case.id)["scheduled_status"])
            return {"status": "error" if final == "failed" else "ok"}

        monkeypatch.setattr(
            "supervaizer.admin.workbench_routes.execute_scheduled_step", execute
        )
        step.scheduled_method = METHOD
        errors: list[str] = []
        monkeypatch.setattr(
            "supervaizer.admin.workbench_routes.log.error", errors.append
        )

        response = self.post(workbench, "execute")

        reason = "Scheduled action returned an error result"
        if final == "completed":
            message = "Step executed successfully"
            assert errors == []
        else:
            message = f"Execution failed: {reason}"
            assert errors == [f"[Workbench] Scheduled step execute failed: {reason}"]
        assert response.json() == {"status": final, "message": message}
        assert during == ["executing"]
        assert _disk_step(workbench.case.id)["scheduled_status"] == final

    def test_cancel_is_stored(
        self, workbench: WorkbenchRig, step: CaseNodeUpdate
    ) -> None:
        response = self.post(workbench, "cancel")
        assert response.status_code == 200
        assert response.json() == {"status": "cancelled", "message": "Step cancelled"}
        assert _disk_step(workbench.case.id)["scheduled_status"] == "cancelled"

    def test_new_time_is_stored(
        self, workbench: WorkbenchRig, step: CaseNodeUpdate
    ) -> None:
        body = {"scheduled_at": "2031-02-03T04:05:06Z"}
        response = self.post(workbench, "schedule", json=body)
        assert response.status_code == 200
        assert response.json() == {
            "status": "rescheduled",
            "message": "Step rescheduled to 2031-02-03T04:05:06+00:00",
        }
        stored = _disk_step(workbench.case.id)
        assert stored["scheduled_at"] == "2031-02-03T04:05:06+00:00"
        assert stored["scheduled_status"] == "pending"

    @pytest.mark.parametrize("control", ["cancel", "schedule"])
    def test_step_of_another_job_is_404(
        self, workbench: WorkbenchRig, step: CaseNodeUpdate, control: str
    ) -> None:
        method = "PATCH" if control == "schedule" else "POST"
        url = workbench.url(f"/jobs/other/steps/{workbench.case.id}/0/{control}")
        body = {"scheduled_at": "2031-02-03T04:05:06Z"}
        response = workbench.request(method, url, json=body).response
        assert response.status_code == 404
        assert _disk_step(workbench.case.id)["scheduled_status"] == "pending"

    @pytest.mark.parametrize("control", ["execute", "cancel", "schedule"])
    @pytest.mark.parametrize("cause", ["disk full", "deleted"])
    def test_refused_save_changes_nothing(
        self,
        workbench: WorkbenchRig,
        step: CaseNodeUpdate,
        monkeypatch: pytest.MonkeyPatch,
        control: str,
        cause: str,
    ) -> None:
        planned = step.scheduled_at
        errors: list[str] = []
        monkeypatch.setattr(
            "supervaizer.admin.workbench_routes.log.error", errors.append
        )
        case_id = workbench.case.id
        if cause == "deleted":
            StorageManager().delete_object("Case", case_id)
        else:
            _refuse_writes(monkeypatch)

        response = self.post(
            workbench, control, json={"scheduled_at": "2031-02-03T04:05:06Z"}
        )

        if cause == "deleted":
            detail = f"Case {case_id} is not in storage: it was deleted"
            assert (response.status_code, response.json()["detail"]) == (404, detail)
            assert _disk_case(case_id) is None
        else:
            detail = "The change was not stored. The step is unchanged."
            assert (response.status_code, response.json()["detail"]) == (500, detail)
            assert errors == [
                f"[Workbench] Scheduled step of case {case_id} not stored: {DISK_FULL}"
            ]
            assert _disk_step(case_id)["scheduled_status"] == "pending"
        assert (step.scheduled_status, step.scheduled_at) == ("pending", planned)


class TestScheduleTrackedMark:
    """``schedule_tracked`` separates the steps of this release from older steps."""

    def test_only_a_new_scheduled_step_is_marked(
        self, account_fixture: Account
    ) -> None:
        _stored_case(account_fixture, _step(), CaseNodeUpdate(name="Ordinary"))
        record = _disk_case()
        assert record is not None
        scheduled, ordinary = record["updates"]
        assert scheduled["schedule_tracked"] is True
        # 2.2.2 cannot build a step from a record with the field.
        assert "schedule_tracked" not in ordinary

    def test_mark_stays_when_the_status_is_stored(
        self, account_fixture: Account, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _stored_case(account_fixture, _step())
        _one_pass(monkeypatch, lambda: None)
        assert _disk_step()["schedule_tracked"] is True

    @pytest.mark.parametrize("marked", [True, False], ids=["new", "2.2.2"])
    def test_stored_step_is_read_with_its_mark(
        self, account_fixture: Account, marked: bool
    ) -> None:
        _stored_case(account_fixture, _step())
        if not marked:
            record = StorageManager().get_object_by_id("Case", "case")
            assert record is not None
            del record["updates"][0]["schedule_tracked"]
            StorageManager().save_object("Case", record)

        load_running_entities_on_startup()
        restored = Cases().get_case("case")
        assert restored is not None
        raw = cast(dict[str, Any], restored.updates[0])
        assert raw.get("schedule_tracked", False) is marked

        Cases().reset()
        read = create_case_repository().get_by_id("case")
        assert read is not None
        assert read.updates[0].schedule_tracked is marked
        # The read saves the case again: the step does not get the mark from that.
        assert _disk_step().get("schedule_tracked", False) is marked


def test_payloads_to_studio_do_not_change(account_fixture: Account) -> None:
    """The literals are the payloads of 2.2.2 for the same case."""
    step = CaseNodeUpdate(
        name="Follow up",
        index=1,
        cost=1.5,
        scheduled_at=datetime(2031, 2, 3, 4, 5, 6, tzinfo=UTC),
        scheduled_method=METHOD,
        scheduled_params={"note": "later"},
        scheduled_status="pending",
    )
    case = _stored_case(account_fixture, step)
    scheduled = {
        "scheduled_at": "2031-02-03T04:05:06+00:00",
        "scheduled_method": METHOD,
        "scheduled_status": "pending",
    }

    assert case.registration_info["updates"] == [
        {
            "index": 1,
            "name": "Follow up",
            "error": None,
            "cost": 1.5,
            "payload": None,
            "is_final": False,
            "upsert": False,
            **scheduled,
        }
    ]
    event = CaseUpdateEvent(case=case, update=step, account=account_fixture)
    [sent] = event.payload["details"]["cases"]
    assert sent["steps"] == [
        {
            "id": "1",
            "activity": "operation",
            "status": "stopped",
            "title": "Follow up",
            "is_final": False,
            "cost": 1.5,
            **scheduled,
        }
    ]
    assert "schedule_tracked" not in json.dumps(event.payload, default=str)
