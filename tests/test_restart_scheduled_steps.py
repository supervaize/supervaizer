# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Scheduled steps after a restart: the owner rules, late steps and bad times."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from supervaizer import Account, Case, CaseNodeUpdate, EntityStatus
from supervaizer.case import Cases
from supervaizer.job import Jobs
from supervaizer.storage import StorageManager, load_running_entities_on_startup
from tests.restart_rig import (
    disk_record,
    disk_step,
    edit_record,
    loaded_case,
    restart,
    scheduled_step,
    scheduler_passes,
    stored_case,
)

pytestmark = pytest.mark.usefixtures("isolated_registries")

INTERRUPTED = (
    "The controller stopped during this step. Its action can have run, so it was "
    "not run again."
)
NOT_STORED = (
    "supervaizer 2.2.2 or earlier stored this step, and did not store if it ran. "
    "Its action can have run, so it was not run again."
)
BAD_TIME = "scheduled_at must be a datetime with a time zone"


@pytest.fixture
def runs() -> list[str]:
    return []


def _as_2_2_2(record: dict[str, Any]) -> None:
    del record["updates"][0]["schedule_tracked"]


def test_waiting_step_runs_once_over_two_restarts(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, runs: list[str]
) -> None:
    stored_case(account_fixture, scheduled_step())
    restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"), passes=2)
    assert runs == ["run"]

    restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"), passes=2)

    assert runs == ["run"]
    assert loaded_case().updates[0].scheduled_status == "completed"
    assert disk_step()["scheduled_status"] == "completed"


def test_step_waits_for_its_time_over_a_restart(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, runs: list[str]
) -> None:
    stored_case(account_fixture, scheduled_step(minutes=60))
    restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"))
    assert runs == []

    loaded_case().updates[0].scheduled_at = datetime.now(UTC) - timedelta(seconds=1)
    scheduler_passes(monkeypatch, lambda: runs.append("run"))

    assert runs == ["run"]


@pytest.mark.parametrize(("minutes", "late"), [(-60, True), (-1, False)])
def test_late_step_runs_once_and_logs_its_delay(
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
    runs: list[str],
    minutes: int,
    late: bool,
) -> None:
    step = scheduled_step(minutes=minutes)
    assert step.scheduled_at is not None
    planned = step.scheduled_at.isoformat()
    stored_case(account_fixture, step)
    restart()
    warnings: list[str] = []
    monkeypatch.setattr("supervaizer.scheduled_steps.log.warning", warnings.append)

    scheduler_passes(monkeypatch, lambda: runs.append("run"), passes=2)

    assert runs == ["run"]
    if late:
        [line] = warnings
        text = re.escape(f"seconds after its time {planned}")
        assert re.fullmatch(
            rf"\[Scheduled step\] Late: Follow up in case one-case runs 36\d\d {text}",
            line,
        )
    else:
        assert warnings == []


def test_interrupted_step_is_failed_and_does_not_run(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, runs: list[str]
) -> None:
    case = stored_case(account_fixture, scheduled_step())
    case.change_scheduled_step(case.updates[0], scheduled_status="executing")
    warnings: list[str] = []
    monkeypatch.setattr("supervaizer.storage.log.warning", warnings.append)

    restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"))

    assert runs == []
    step = loaded_case().updates[0]
    assert (step.scheduled_status, step.error) == ("failed", INTERRUPTED)
    assert disk_step()["scheduled_status"] == "failed"
    assert disk_step()["error"] == INTERRUPTED
    assert warnings == [
        f"[Storage] Scheduled step Follow up of case one-case failed: {INTERRUPTED}"
    ]


def test_old_past_step_is_failed_and_does_not_run(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, runs: list[str]
) -> None:
    stored_case(account_fixture, scheduled_step())
    edit_record("Case", "one-case", _as_2_2_2)

    restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"))

    assert runs == []
    assert disk_step()["scheduled_status"] == "failed"
    assert disk_step()["error"] == NOT_STORED


def test_old_future_step_stays_and_runs_at_its_time(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, runs: list[str]
) -> None:
    stored_case(account_fixture, scheduled_step(minutes=60))
    edit_record("Case", "one-case", _as_2_2_2)

    restart()

    assert disk_step()["scheduled_status"] == "pending"
    assert disk_step()["error"] is None
    assert disk_step()["schedule_tracked"] is True

    def pass_the_time(record: dict[str, Any]) -> None:
        past = datetime.now(UTC) - timedelta(minutes=1)
        record["updates"][0]["scheduled_at"] = past.isoformat()

    edit_record("Case", "one-case", pass_the_time)
    restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"))
    assert runs == ["run"]


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled", None])
def test_other_old_steps_do_not_change(
    account_fixture: Account, status: str | None
) -> None:
    ordinary = CaseNodeUpdate(name="Ordinary", scheduled_status="executing")
    stored_case(account_fixture, scheduled_step(scheduled_status=status), ordinary)
    edit_record("Case", "one-case", _as_2_2_2)
    before = disk_record("Case", "one-case")

    restart()

    assert disk_record("Case", "one-case") == before


def test_refused_save_at_the_restart_does_not_lose_the_case(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, runs: list[str]
) -> None:
    case = stored_case(account_fixture, scheduled_step())
    case.change_scheduled_step(case.updates[0], scheduled_status="executing")
    errors: list[str] = []

    def refuse(*_args: object) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as full_disk:
        full_disk.setattr("tinydb.storages.JSONStorage.write", refuse)
        full_disk.setattr("supervaizer.storage.log.error", errors.append)
        restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"))

    assert errors == ["[Storage] The steps of case one-case were not stored: disk full"]
    assert runs == []
    assert loaded_case().updates[0].scheduled_status == "failed"


def test_step_that_gets_its_time_after_its_creation_runs_after_a_restart(
    account_fixture: Account, monkeypatch: pytest.MonkeyPatch, runs: list[str]
) -> None:
    step = scheduled_step(scheduled_at=None)
    assert step.schedule_tracked is False
    step.scheduled_at = datetime.now(UTC) - timedelta(minutes=1)
    stored_case(account_fixture, step)

    restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"))

    assert runs == ["run"]


def test_new_time_does_not_mark_an_old_step() -> None:
    old = CaseNodeUpdate.restore({
        "scheduled_at": "2031-02-03T04:05:06Z",
        "scheduled_status": "pending",
    })
    old.scheduled_at = datetime(2032, 1, 1, tzinfo=UTC)
    assert old.schedule_tracked is False


@pytest.mark.parametrize(
    "bad_time",
    [datetime(2020, 1, 1), datetime(2099, 1, 1), "2020-01-01T00:00:00Z"],
    ids=["naive past", "naive future", "text"],
)
def test_bad_time_from_agent_code_does_not_stop_other_cases(
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
    runs: list[str],
    bad_time: Any,
) -> None:
    bad = stored_case(account_fixture, name="bad")
    bad.updates.append(scheduled_step(scheduled_at=bad_time))
    stored_case(account_fixture, scheduled_step(), name="good")
    errors: list[str] = []
    monkeypatch.setattr("supervaizer.scheduled_steps.log.error", errors.append)

    scheduler_passes(monkeypatch, lambda: runs.append("run"))

    assert runs == ["run"]
    assert disk_step("good")["scheduled_status"] == "completed"
    assert disk_step("bad")["scheduled_status"] == "failed"
    assert disk_step("bad")["error"] == BAD_TIME
    assert errors == [
        f"[Scheduled step] Not run: Follow up in case bad-case: {BAD_TIME}"
    ]


@pytest.mark.parametrize("bad_time", [datetime(2020, 1, 1), "2020-01-01T00:00:00Z"])
def test_due_steps_do_not_contain_a_step_with_a_bad_time(
    account_fixture: Account, bad_time: Any
) -> None:
    case = stored_case(account_fixture, scheduled_step())
    case.updates.append(scheduled_step(scheduled_at=bad_time))
    assert Cases().get_due_scheduled_steps() == [(case, 0, case.updates[0])]


@pytest.mark.parametrize("old", [True, False], ids=["2.2.2", "new"])
def test_naive_time_from_a_file_does_not_stop_other_cases(
    account_fixture: Account,
    monkeypatch: pytest.MonkeyPatch,
    runs: list[str],
    old: bool,
) -> None:
    stored_case(account_fixture, scheduled_step(), name="bad")
    stored_case(account_fixture, scheduled_step(), name="good")

    def change(record: dict[str, Any]) -> None:
        record["updates"][0]["scheduled_at"] = "2020-01-01T00:00:00"
        if old:
            _as_2_2_2(record)

    edit_record("Case", "bad-case", change)
    restart()
    scheduler_passes(monkeypatch, lambda: runs.append("run"))

    assert runs == ["run"]
    assert disk_step("good")["scheduled_status"] == "completed"
    assert disk_step("bad")["scheduled_status"] == "failed"
    assert disk_step("bad")["error"] == BAD_TIME


class TestSecondServer:
    """A load in a process that already has jobs and cases in memory."""

    def test_step_does_not_run_again(
        self,
        account_fixture: Account,
        monkeypatch: pytest.MonkeyPatch,
        runs: list[str],
    ) -> None:
        stored_case(account_fixture, scheduled_step(), name="first")
        stored_case(account_fixture, scheduled_step(), name="second")

        def action() -> None:
            runs.append("run")
            if len(runs) == 1:
                load_running_entities_on_startup()

        scheduler_passes(monkeypatch, action, passes=3)

        assert runs == ["run", "run"]
        for name in ("first", "second"):
            assert disk_step(name)["scheduled_status"] == "completed"
            assert disk_step(name)["error"] is None

    @pytest.mark.parametrize("situation", ["executing", "old past", "old future"])
    def test_entity_in_memory_is_kept_without_the_restart_rules(
        self, account_fixture: Account, situation: str
    ) -> None:
        step = scheduled_step(minutes=60 if situation == "old future" else -1)
        if situation == "executing":
            step.scheduled_status = "executing"
        else:
            step.schedule_tracked = False
        case = stored_case(account_fixture, step)
        job = Jobs().get_job("one-job")
        memory = case.to_dict
        before = StorageManager().db_path.read_bytes()

        load_running_entities_on_startup()

        assert loaded_case() is case
        assert case.updates[0] is step
        assert Jobs().get_job("one-job") is job
        assert case.to_dict == memory
        assert StorageManager().db_path.read_bytes() == before

    def test_case_from_the_file_joins_the_job_in_memory(
        self,
        account_fixture: Account,
        monkeypatch: pytest.MonkeyPatch,
        runs: list[str],
    ) -> None:
        in_memory = stored_case(account_fixture, scheduled_step())
        job = Jobs().get_job("one-job")
        assert job is not None
        in_file = Case(
            id="file-case",
            job_id=job.id,
            account=account_fixture,
            status=EntityStatus.IN_PROGRESS,
            name="file",
            description="A case that only the file has",
            updates=[scheduled_step()],
        )
        job.add_case_id(in_file.id)
        StorageManager().save_object("Job", job.to_dict)
        del Cases().cases_by_job[job.id][in_file.id]

        load_running_entities_on_startup()

        assert Jobs().get_job("one-job") is job
        assert loaded_case() is in_memory
        rebuilt = Cases().get_case("file-case", job_id=job.id)
        assert rebuilt is not None
        assert rebuilt is not in_file
        scheduler_passes(monkeypatch, lambda: runs.append("run"), passes=2)
        assert runs == ["run", "run"]
        assert rebuilt.updates[0].scheduled_status == "completed"

    def test_case_in_memory_keeps_its_account(self, account_fixture: Account) -> None:
        case = stored_case(account_fixture)
        other = account_fixture.model_copy(update={"api_key": "fake-other-key"})

        load_running_entities_on_startup(other)

        assert loaded_case() is case
        assert case.account is account_fixture
