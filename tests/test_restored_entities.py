# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Jobs and cases after a restart: types, account, bad records and later calls."""

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any, Self

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import BaseModel, model_validator

from supervaizer import (
    Account,
    Agent,
    Case,
    CaseNodeUpdate,
    EntityStatus,
    Job,
    Server,
)
from supervaizer.case import Cases
from supervaizer.common import RestoreError, log, restore_model
from supervaizer.examples.hello_world_agent import _LocalAccount
from supervaizer.job import JobResponse, Jobs
from supervaizer.storage import StorageManager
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
from tests.workbench_rig import AGENT_NAME, WorkbenchRig

pytestmark = pytest.mark.usefixtures("isolated_registries")

API_URL = "https://studio.example.test"
OLD_KEY = "fake-old-key"
NEW_KEY = "fake-new-key"


def _account(**values: str) -> Account:
    return Account(**{
        "workspace_id": "team",
        "api_key": OLD_KEY,
        "api_url": API_URL,
        **values,
    })


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    """Every HTTP request of the SDK, answered as Studio does."""
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router.route().mock(
            return_value=httpx.Response(201, json={"id": "event-1"})
        )


@pytest.fixture
def error_lines() -> Iterator[list[str]]:
    """The text of each log line of level ERROR, as a log file shows it."""
    lines: list[str] = []
    sink = log.add(lines.append, level="ERROR", format="{message}")
    yield lines
    log.remove(sink)


class TestTypes:
    def test_case_and_job_have_the_values_of_before(
        self, account_fixture: Account
    ) -> None:
        question = CaseNodeUpdate(name="Ask", payload={"a": [1]}, awaiting_input=True)
        case = stored_case(account_fixture, scheduled_step(minutes=5), question)
        job = Jobs().get_job("one-job")
        assert job is not None
        job.responses.append(
            JobResponse("one-job", EntityStatus.FAILED, "no", error=ValueError("why"))
        )
        job.finished_at = datetime(2030, 1, 1, tzinfo=UTC)
        StorageManager().save_object("Job", job.to_dict)

        restart()

        restored = loaded_case()
        assert restored is not case
        assert restored == case
        assert isinstance(restored.updates[0], CaseNodeUpdate)
        restored_job = Jobs().get_job("one-job")
        assert restored_job is not job
        assert restored_job == job
        assert restored_job.responses[0].error_message == "why"

    def test_restore_does_not_register_or_save(self, account_fixture: Account) -> None:
        case = stored_case(account_fixture)
        job = Jobs().get_job("one-job")
        assert job is not None
        Cases().reset()
        Jobs().reset()
        StorageManager().reset_storage()

        Case.restore(case.to_dict, None)
        Job.restore(job.to_dict)

        assert Cases().cases_by_job == {}
        assert Jobs().jobs_by_agent == {}
        assert StorageManager().get_objects("Case") == []
        assert StorageManager().get_objects("Job") == []

    def test_secrets_of_an_old_job_record_are_not_loaded(
        self, account_fixture: Account
    ) -> None:
        stored_case(account_fixture)
        edit_record(
            "Job",
            "one-job",
            lambda record: record.update(agent_parameters=[{"name": "fake"}]),
        )
        restart()
        job = Jobs().get_job("one-job")
        assert job is not None
        assert job.agent_parameters is None


class TestBadRecords:
    @pytest.mark.parametrize(
        ("table", "change", "problem"),
        [
            (
                "Case",
                lambda record: record["updates"][1].update(scheduled_at=OLD_KEY),
                "updates.1.scheduled_at: datetime_from_date_parsing",
            ),
            (
                "Case",
                lambda record: record["account"].update(api_url=[OLD_KEY]),
                "account.api_url: string_type",
            ),
            (
                "Case",
                lambda record: record.update(updates=OLD_KEY),
                "updates: list_type",
            ),
            (
                "Case",
                lambda record: record.update(updates=[OLD_KEY]),
                "updates.0.record: dict_type",
            ),
            ("Case", lambda record: record.pop("name"), "name: missing"),
            (
                "Job",
                lambda record: record["job_context"].pop("mission_id"),
                "job_context.mission_id: missing",
            ),
            (
                "Job",
                lambda record: record.update(responses=[{"status": OLD_KEY}]),
                (
                    "responses.0.job_id: missing; responses.0.status: enum; "
                    "responses.0.message: missing"
                ),
            ),
        ],
    )
    def test_bad_record_is_skipped_unchanged_and_its_values_are_not_logged(
        self,
        error_lines: list[str],
        table: str,
        change: Callable[[dict[str, Any]], None],
        problem: str,
    ) -> None:
        steps = (scheduled_step(minutes=5), scheduled_step(minutes=5))
        stored_case(_account(), *steps, name="bad")
        good = stored_case(_account(), name="good")
        bad_id = f"bad-{table.lower()}"
        edit_record(table, bad_id, change)
        before = disk_record(table, bad_id)

        restart(_account())

        assert loaded_case("good") == good
        assert Jobs().get_job("good-job") is not None
        if table == "Case":
            assert Cases().get_case(bad_id) is None
        else:
            assert Jobs().get_job(bad_id) is None
        assert disk_record(table, bad_id) == before
        [line] = error_lines
        assert line.endswith(
            f"{table} {bad_id} was not restored, its record is unchanged: {problem}\n"
        )
        assert OLD_KEY not in line

    def test_another_error_shows_only_its_type(
        self, error_lines: list[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        stored_case(_account())

        def fail(*_args: object) -> None:
            raise RuntimeError(OLD_KEY)

        monkeypatch.setattr(Case, "restore", fail)
        restart()
        [line] = error_lines
        assert line.endswith("its record is unchanged: RuntimeError\n")

    def test_problem_of_the_whole_record_has_a_name(self) -> None:
        with pytest.raises(RestoreError, match=r"^record: dict_type$"):
            CaseNodeUpdate.restore([])


def test_error_of_the_whole_record_names_the_record() -> None:
    class Strict(BaseModel):
        @model_validator(mode="after")
        def refuse(self) -> Self:
            raise ValueError("fake-secret")

    with pytest.raises(RestoreError, match="^record: value_error$"):
        restore_model(Strict, {})


class TestAccount:
    @pytest.mark.parametrize(
        ("stored_address", "address"),
        [(API_URL, API_URL), (API_URL, f"{API_URL}/"), (f"{API_URL}/", API_URL)],
    )
    def test_same_workspace_uses_the_live_account_and_its_new_key(
        self, studio: respx.Route, stored_address: str, address: str
    ) -> None:
        stored_case(_account(api_url=stored_address))
        live = _account(api_key=NEW_KEY, api_url=address)
        restart(live)

        case = loaded_case()
        case.update_sync(CaseNodeUpdate(name="Next"))

        assert case.account is live
        request = studio.calls.last.request
        assert request.headers["Authorization"] == f"Api-Key {NEW_KEY}"

    @pytest.mark.parametrize(
        "other", [{"workspace_id": "guest"}, {"api_url": "https://other.example.test"}]
    )
    def test_other_workspace_or_address_keeps_the_stored_account(
        self, studio: respx.Route, other: dict[str, str]
    ) -> None:
        stored_case(_account(**other))
        restart(_account(api_key=NEW_KEY))

        case = loaded_case()
        case.update_sync(CaseNodeUpdate(name="Next"))

        assert case.account == _account(**other)
        request = studio.calls.last.request
        assert request.headers["Authorization"] == f"Api-Key {OLD_KEY}"

    def test_server_gives_its_account_to_the_restored_cases(
        self, agent_fixture: Agent
    ) -> None:
        stored_case(_account())
        Cases().reset()
        Jobs().reset()
        live = _account(api_key=NEW_KEY)
        Server(
            agents=[agent_fixture],
            host="localhost",
            port=8001,
            environment="test",
            supervisor_account=live,
            api_key="test-api-key",
        )
        assert loaded_case().account is live

    def test_local_mode_sends_no_http(
        self, studio: respx.Route, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The stored copy of a ``_LocalAccount`` is a normal ``Account``."""
        monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
        local = _LocalAccount(
            workspace_id="local", api_key="local", api_url="http://localhost"
        )
        stored_case(local, scheduled_step())
        restart(None)
        case = loaded_case()
        assert type(case.account) is Account

        scheduler_passes(
            monkeypatch, lambda: case.update_sync(CaseNodeUpdate(name="Next"))
        )
        case.close_sync({"done": True})

        assert disk_step()["scheduled_status"] == "completed"
        assert disk_record("Case", "one-case")["status"] == "completed"
        assert studio.call_count == 0


class TestLaterCalls:
    """A restored case accepts the calls of an agent, and Studio gets them."""

    @pytest.mark.asyncio
    async def test_update_and_close(self, studio: respx.Route) -> None:
        stored_case(_account(), CaseNodeUpdate(name="First", cost=1.0))
        restart(_account())
        case = loaded_case()

        await case.update(CaseNodeUpdate(name="Second", cost=2.0))
        await case.close({"done": True})

        sent = json.loads(studio.calls.last.request.content)["details"]["cases"][0]
        assert [step["title"] for step in sent["steps"]] == [
            "First",
            "Second",
            "Result",
        ]
        record = disk_record("Case", "one-case")
        assert record["status"] == "completed"
        assert record["total_cost"] == 3.0
        assert len(record["updates"]) == 3

    @pytest.mark.asyncio
    async def test_human_input(self, studio: respx.Route) -> None:
        case = stored_case(_account())
        await case.request_human_input(CaseNodeUpdate(name="Ask"), "Ask")
        restart(_account())
        case = loaded_case()
        assert case.status is EntityStatus.AWAITING

        await case.receive_human_input(CaseNodeUpdate(name="Answer"))

        assert disk_record("Case", "one-case")["status"] == "in_progress"

    def test_rest_answer(self, studio: respx.Route, agent_fixture: Agent) -> None:
        case = stored_case(_account())
        case.request_human_input_sync(CaseNodeUpdate(name="Ask"), "Ask")
        Cases().reset()
        Jobs().reset()
        server = Server(
            agents=[agent_fixture],
            host="localhost",
            port=8001,
            environment="test",
            supervisor_account=_account(),
            api_key="test-api-key",
        )

        response = TestClient(server.app).post(
            "/api/supervaizer/jobs/one-job/cases/one-case/update",
            headers={"X-API-Key": "test-api-key"},
            json={"answer": {"ok": True}},
        )

        assert response.status_code == 200, response.text
        assert response.json()["case_status"] == "in_progress"
        answer = disk_record("Case", "one-case")["updates"][1]
        assert answer["payload"]["answer"] == {"ok": True}


class TestWorkbench:
    @pytest.fixture
    def rig(self, workbench: WorkbenchRig, studio: respx.Route) -> WorkbenchRig:
        """The workbench of an agent whose case comes from before a restart."""
        step = scheduled_step(minutes=60, scheduled_method=None)
        stored_case(_account(), step, agent_name=AGENT_NAME)
        restart(_account())
        return workbench

    def url(self, rig: WorkbenchRig, suffix: str = "") -> str:
        return rig.url(f"/jobs/one-job{suffix}")

    def test_job_list_and_monitor(self, rig: WorkbenchRig) -> None:
        jobs = rig.get(rig.url("/jobs")).response
        assert jobs.status_code == 200
        assert "one-job" in jobs.text
        monitor = rig.get(self.url(rig)).response
        assert monitor.status_code == 200
        assert "Follow up" in monitor.text

    @pytest.mark.parametrize(
        ("method", "control", "status"),
        [
            ("POST", "execute", "completed"),
            ("POST", "cancel", "cancelled"),
            ("PATCH", "schedule", "pending"),
        ],
    )
    def test_step_controls(
        self, rig: WorkbenchRig, method: str, control: str, status: str
    ) -> None:
        response = rig.request(
            method,
            self.url(rig, f"/steps/one-case/0/{control}"),
            json={"scheduled_at": "2031-02-03T04:05:06Z"},
        ).response
        assert response.status_code == 200, response.text
        assert disk_step()["scheduled_status"] == status

    @pytest.mark.parametrize(
        ("body", "detail"),
        [
            (
                {"scheduled_at": "2031-02-03T04:05:06"},
                "scheduled_at needs a time zone, for example 2031-02-03T04:05:00Z",
            ),
            ({"scheduled_at": "tomorrow"}, "Invalid datetime format"),
            ({"scheduled_at": 42}, "Invalid datetime format"),
            ({}, "scheduled_at is required"),
        ],
        ids=["no time zone", "text", "number", "missing"],
    )
    def test_bad_new_time_is_refused(
        self, rig: WorkbenchRig, body: dict[str, Any], detail: str
    ) -> None:
        before = disk_step()
        response = rig.request(
            "PATCH", self.url(rig, "/steps/one-case/0/schedule"), json=body
        ).response
        assert response.status_code == 400
        assert response.json() == {"detail": detail}
        assert disk_step() == before
