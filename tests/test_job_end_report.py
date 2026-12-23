# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``capabilities.job_end_report``: the warning, and the end the SDK reports."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx
from pydantic import ValidationError

from supervaizer import Controller, start_job_run
from supervaizer.common import log
from supervaizer.contracts import (
    ActionRequest,
    ActionResult,
    AgentRegistration,
    build_agent_registration,
)
from supervaizer.protocol.a2a.controller import dispatch_json_rpc
from supervaizer.protocol.a2a.job_report import JobOrder, reporting_job_end

from .fake_controller import (
    AGENT_SLUG,
    ISSUER,
    PUBLIC_KEY_PEM,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    HandlerLog,
    StubAgent,
    action_body,
    build_controller,
    signed_token,
)
from .fake_studio import (
    FakeStudio,
    Running,
    events_of,
    handshake_response,
    mock_events,
    until,
)
from .test_core_manifest import MODULES

PUSH = "supervaizer.job.updated"


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


@pytest.fixture
def logged() -> Iterator[list[str]]:
    lines: list[str] = []
    sink = log.add(lambda message: lines.append(str(message)), level="WARNING")
    yield lines
    log.remove(sink)


def registration(mode: str | None) -> AgentRegistration:
    return build_agent_registration(
        agent_slug=AGENT_SLUG,
        display_name="Embedded agent",
        a2ui_catalog_version="1",
        actions=["job.start", "job.stop", "step.awaiting.submit"],
        job_end_report=mode,  # type: ignore[arg-type]
    )


class DeclaringAgent(StubAgent):
    def __init__(self, mode: str | None) -> None:
        super().__init__()
        self.registration = registration(mode)


class Agent:
    """A controller whose handlers answer the job status that the test sets."""

    def __init__(self, mode: str | None = "sdk", account: bool = True) -> None:
        self.job_id = f"job-{uuid4()}"
        self.status: str | None = "completed"
        self.stale = False
        self.gate: asyncio.Event | None = None
        # Set when a handler waits on the gate.
        self.held = asyncio.Event()
        self.work: Any = None
        built = build_controller(
            HandlerLog(), audience=f"supervaizer-server:{STUDIO_SERVER_PK}"
        )
        stub = DeclaringAgent(mode)
        stub.server_agent_id = STUDIO_AGENT_ID
        self.controller = Controller(
            agents=[stub],
            account=built.account if account else None,
            server_id=built.server_id,
            workspace_authorization={
                "enabled": True,
                "issuer": ISSUER,
                "public_key_pem": PUBLIC_KEY_PEM,
                "audience": f"supervaizer-server:{STUDIO_SERVER_PK}",
            },
        )
        for action in ("job.start", "job.stop", "step.awaiting.submit"):
            self.controller.register_action(action, self.handle)

    async def handle(self, request: ActionRequest) -> ActionResult:
        if request.action == "job.start" and self.work is not None:
            return start_job_run(self.controller, request, self.work)
        status = self.status
        if self.gate is not None:
            self.held.set()
            await self.gate.wait()
        if self.stale:
            return ActionResult(
                status="ok", stale_run=True, job_state=self.state(status)
            )
        return ActionResult(status="ok", job_state=self.state(status))

    def state(self, status: str | None) -> Any:
        if status is None:
            return None
        return {
            "job": {
                "id": self.job_id,
                "agent_slug": AGENT_SLUG,
                "mission_id": "mission-1",
                "status": status,
                "source": {"type": "fresh_start"},
            },
            "cases": [{"id": "case-1", "status": status}],
        }

    async def call(
        self,
        action: str = "job.start",
        job_run: int | None = None,
        key: str | None = None,
    ) -> dict[str, Any]:
        body = action_body(action, idempotency_key=key)
        body["params"] |= {"job_id": self.job_id, "job_run": job_run}
        response = await dispatch_json_rpc(
            self.controller,
            body,
            workspace_authorization_token=signed_token(action),
        )
        assert response.error is None, response.error
        assert response.result is not None
        return response.result

    async def run(
        self,
        action: str = "job.start",
        job_run: int | None = None,
        key: str | None = None,
    ) -> None:
        """Run one call with no authorization, so that no other task runs first."""
        body = action_body(action, idempotency_key=key)
        request = ActionRequest.model_validate(
            body["params"] | {"job_id": self.job_id, "job_run": job_run}
        )
        async with reporting_job_end(self.controller, request) as answered:
            answered(await self.handle(request))

    async def run_without_job_id(self) -> None:
        request = ActionRequest.model_validate(action_body()["params"])
        async with reporting_job_end(self.controller, request) as answered:
            answered(await self.handle(request))

    async def settle(self) -> None:
        controller = self.controller
        await until(lambda: not (controller.job_tasks or controller.job_pushes))


def pushes(studio: respx.Route) -> list[dict[str, Any]]:
    return [event["details"] for event in events_of(studio, PUSH)]


def statuses(studio: respx.Route) -> list[str]:
    return [details["job"]["status"] for details in pushes(studio)]


# The capability


def test_the_capability_is_left_out_when_not_set() -> None:
    assert "job_end_report" not in registration(None).model_dump()["capabilities"]
    assert registration("agent").model_dump()["capabilities"]["job_end_report"]


def test_the_capability_needs_a_job_start_action() -> None:
    with pytest.raises(ValidationError, match="requires a declared job.start"):
        build_agent_registration(
            agent_slug=AGENT_SLUG,
            display_name="Embedded agent",
            a2ui_catalog_version="1",
            job_end_report="sdk",
        )


def test_the_capability_takes_no_other_value() -> None:
    with pytest.raises(ValidationError):
        registration("studio")


def test_an_undeclared_job_start_starts_with_a_warning(logged: list[str]) -> None:
    Controller(agents=[DeclaringAgent(None)])

    [line] = [line for line in logged if "job_end_report" in line]
    assert AGENT_SLUG in line
    assert "3.0.0" in line
    assert "#report-the-end-of-a-run" in line


@pytest.mark.parametrize("mode", ["sdk", "agent"])
def test_a_declared_job_start_has_no_warning(mode: str, logged: list[str]) -> None:
    Controller(agents=[DeclaringAgent(mode)])

    assert logged == []


# The auto report


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
@pytest.mark.asyncio
async def test_a_final_job_state_is_pushed_with_its_cases(
    status: str, studio: respx.Route
) -> None:
    agent = Agent()
    agent.status = status

    answer = await agent.call()
    await agent.settle()

    assert answer["job_state"]["job"]["status"] == status
    [details] = pushes(studio)
    assert details["job"]["status"] == status
    assert [case["id"] for case in details["cases"]] == ["case-1"]
    assert details["revision"] > 0


@pytest.mark.asyncio
async def test_the_answer_of_an_awaiting_step_is_pushed(studio: respx.Route) -> None:
    agent = Agent()
    agent.status = "awaiting"
    await agent.call()
    agent.status = "completed"

    await agent.call("step.awaiting.submit")
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.parametrize("mode", [None, "agent"])
@pytest.mark.asyncio
async def test_only_sdk_agents_are_reported_by_the_sdk(
    mode: str | None, studio: respx.Route
) -> None:
    agent = Agent(mode)

    await agent.call()
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.asyncio
async def test_a_stale_answer_is_not_pushed(studio: respx.Route) -> None:
    agent = Agent()
    agent.stale = True

    await agent.call()
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.asyncio
async def test_a_stop_answer_is_not_pushed(studio: respx.Route) -> None:
    agent = Agent()
    agent.status = "cancelled"

    await agent.call("job.stop")
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.asyncio
async def test_without_an_account_nothing_is_pushed_and_it_is_logged_once(
    studio: respx.Route, logged: list[str]
) -> None:
    agent = Agent(account=False)
    await agent.run()
    await agent.run()
    await agent.settle()

    assert pushes(studio) == []
    assert len([line for line in logged if "has no account" in line]) == 1


@pytest.mark.asyncio
async def test_a_run_of_start_job_run_reports_its_end_once(
    studio: respx.Route,
) -> None:
    agent = Agent()
    agent.work = lambda: None

    await agent.call()
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.asyncio
async def test_the_push_carries_all_that_the_answer_job_state_carries(
    studio: respx.Route,
) -> None:
    agent = Agent()
    state = agent.state("completed")
    state["job"] |= {
        "information": {
            "started_at": "2026-12-18T10:00:00+00:00",
            "cost": {"total": 1.5},
        },
        "metadata": {"rows": 3},
        "details": {"note": "done"},
        "display": {"title": "Report"},
    }
    state["cases"][0] |= {
        "cost": 1.5,
        "steps": [{"id": "s1", "activity": "operation", "status": "completed"}],
    }

    async def handle(request: ActionRequest) -> dict[str, Any]:
        return {"status": "ok", "job_state": state, "removed_cases": [{"id": "old"}]}

    agent.controller.register_action("job.start", handle)
    answer = await agent.call()
    await agent.settle()

    [details] = pushes(studio)
    answered = dict(answer["job_state"]["job"])
    for identity in ("id", "agent_slug", "mission_id", "source"):
        del answered[identity]
    assert details["job"] == answered
    finished_at = details["job"]["information"]["finished_at"]
    assert datetime.fromisoformat(finished_at).tzinfo is not None
    assert details["cases"] == answer["job_state"]["cases"]
    assert details["removed_cases"] == answer["removed_cases"]


@pytest.mark.asyncio
async def test_the_finished_at_of_the_handler_is_kept(studio: respx.Route) -> None:
    agent = Agent()
    state = agent.state("failed")
    state["job"]["information"] = {"finished_at": "2026-12-18T11:00:00+00:00"}

    async def handle(request: ActionRequest) -> dict[str, Any]:
        return {"status": "ok", "job_state": state}

    agent.controller.register_action("job.start", handle)
    await agent.call()
    await agent.settle()

    [details] = pushes(studio)
    assert details["job"]["information"] == state["job"]["information"]


@pytest.mark.asyncio
async def test_the_answer_and_the_push_carry_the_same_finished_at(
    studio: respx.Route,
) -> None:
    agent = Agent()
    state = agent.state("completed")
    state["job"]["information"] = {"cost": {"total": 1.5}}
    cached = ActionResult.model_validate({"status": "ok", "job_state": state})

    async def handle(request: ActionRequest) -> ActionResult:
        return cached

    agent.controller.register_action("job.start", handle)
    answer = await agent.call()
    await agent.settle()

    [details] = pushes(studio)
    information = answer["job_state"]["job"]["information"]
    assert information == details["job"]["information"]
    assert information["cost"] == {"total": 1.5}
    assert datetime.fromisoformat(information["finished_at"]).tzinfo is not None
    # The result that the handler keeps is not changed.
    assert cached.job_state is not None
    assert cached.job_state.job.model_extra == {"information": {"cost": {"total": 1.5}}}


@pytest.mark.asyncio
async def test_an_answer_with_no_information_gets_none(studio: respx.Route) -> None:
    agent = Agent()

    answer = await agent.call()
    await agent.settle()

    assert "information" not in answer["job_state"]["job"]


@pytest.mark.asyncio
async def test_a_start_with_no_job_id_and_no_job_state_pushes_nothing(
    studio: respx.Route,
) -> None:
    agent = Agent()
    agent.status = None

    await agent.run_without_job_id()
    await agent.settle()

    assert pushes(studio) == []


# The missed report


def missed(lines: list[str]) -> list[str]:
    return [line for line in lines if "nothing tells Studio" in line]


@pytest.mark.parametrize("status", [None, "in_progress"])
@pytest.mark.asyncio
async def test_a_start_that_reports_nothing_is_logged_once(
    status: str | None, studio: respx.Route, logged: list[str]
) -> None:
    agent = Agent()
    agent.status = status

    await agent.call()
    await agent.call()

    assert len(missed(logged)) == 1


@pytest.mark.parametrize(("mode", "status"), [("sdk", "awaiting"), ("agent", None)])
@pytest.mark.asyncio
async def test_no_missed_log(
    mode: str, status: str | None, studio: respx.Route, logged: list[str]
) -> None:
    agent = Agent(mode)
    agent.status = status

    await agent.call()

    assert missed(logged) == []


@pytest.mark.asyncio
async def test_no_missed_log_for_a_run_that_ends_at_once(
    studio: respx.Route, logged: list[str]
) -> None:
    agent = Agent()
    agent.work = lambda: None

    await agent.call()
    await agent.call()
    await agent.settle()

    assert missed(logged) == []


# An old report and a new run of the same job


@pytest.mark.parametrize("numbers", [(1, 2), (None, None)])
@pytest.mark.asyncio
async def test_a_report_that_is_not_sent_cannot_close_a_new_run(
    numbers: tuple[int | None, int | None], studio: respx.Route
) -> None:
    agent = Agent()

    await agent.run(job_run=numbers[0])
    # The report has not run yet: the new start arrives first.
    agent.status = "in_progress"
    await agent.run(job_run=numbers[1])
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.asyncio
async def test_a_refused_start_leaves_the_report(studio: respx.Route) -> None:
    agent = Agent()
    await agent.call(job_run=1)

    async def refuse(request: ActionRequest) -> ActionResult:
        return ActionResult(status="error")

    agent.controller.register_action("job.start", refuse)
    await agent.call(job_run=2)
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.parametrize(("job_run", "key"), [(1, None), (None, "start-1")])
@pytest.mark.asyncio
async def test_a_repeated_start_keeps_the_report(
    job_run: int | None, key: str | None, studio: respx.Route
) -> None:
    agent = Agent()

    await agent.call(job_run=job_run, key=key)
    agent.status = None
    await agent.call(job_run=job_run, key=key)
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.parametrize("helper", [False, True])
@pytest.mark.asyncio
async def test_a_report_on_its_way_is_followed_by_a_reopening(
    helper: bool, studio: respx.Route
) -> None:
    sending, landed = asyncio.Event(), asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        event = json.loads(request.content)
        if event["event_type"] == PUSH and not sending.is_set():
            sending.set()
            await landed.wait()
        return handshake_response(request)

    studio.mock(side_effect=slow)
    agent = Agent()
    await agent.call(job_run=1)
    await sending.wait()

    agent.status = "in_progress"
    ends = asyncio.Event()
    if helper:
        agent.work = lambda: ends.wait()
    again = asyncio.create_task(agent.call(job_run=2))
    await asyncio.sleep(0.05)
    assert not again.done()  # the new start waits for the old push
    landed.set()
    await again

    assert statuses(studio) == ["completed", "in_progress"]
    ends.set()
    await agent.settle()


@pytest.mark.asyncio
async def test_a_late_answer_of_an_old_call_is_not_pushed(
    studio: respx.Route,
) -> None:
    agent = Agent()
    agent.status = "completed"
    agent.gate = gate = asyncio.Event()
    old = asyncio.create_task(agent.call("step.awaiting.submit"))
    await agent.held.wait()

    agent.gate = None
    agent.status = "in_progress"
    await agent.call(job_run=2)
    gate.set()
    await old
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.asyncio
async def test_a_stop_holds_the_report(studio: respx.Route) -> None:
    agent = Agent()
    await agent.run()

    agent.status = "cancelled"
    await agent.run("job.stop")
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["error", "stale"])
async def test_a_refused_start_keeps_the_answer_that_is_still_coming(
    answer: str, studio: respx.Route
) -> None:
    agent = Agent()
    agent.gate = gate = asyncio.Event()
    first = asyncio.create_task(agent.call(job_run=1))
    await agent.held.wait()

    async def refuse(request: ActionRequest) -> ActionResult:
        if answer == "stale":
            return ActionResult.stale()
        return ActionResult(status="error")

    agent.controller.register_action("job.start", refuse)
    await agent.call(job_run=2)
    gate.set()
    await first
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.asyncio
async def test_a_repeated_start_keeps_the_answer_that_is_still_coming(
    studio: respx.Route,
) -> None:
    agent = Agent()
    agent.gate = gate = asyncio.Event()
    first = asyncio.create_task(agent.call(job_run=1))
    await agent.held.wait()

    agent.gate = None
    agent.status = None
    await agent.call(job_run=1)
    gate.set()
    await first
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("accepted", [True, False])
async def test_an_answer_waits_for_a_newer_start_that_is_not_answered(
    accepted: bool, studio: respx.Route
) -> None:
    agent = Agent()
    old_gate, new_gate = asyncio.Event(), asyncio.Event()
    agent.gate = old_gate
    old = asyncio.create_task(agent.call(job_run=1))
    await agent.held.wait()

    async def newer(request: ActionRequest) -> ActionResult:
        await new_gate.wait()
        return ActionResult(status="ok" if accepted else "error")

    agent.controller.register_action("job.start", newer)
    new = asyncio.create_task(agent.call(job_run=2))
    await asyncio.sleep(0.01)
    old_gate.set()
    await old
    await asyncio.sleep(0.05)
    assert pushes(studio) == []

    new_gate.set()
    await new
    await agent.settle()

    assert statuses(studio) == ([] if accepted else ["completed"])


# Which call is which, and what the report leaves behind


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ((1, None), (1, None), True),
        ((None, "a"), (None, "a"), True),
        ((1, "a"), (2, "a"), False),
        ((None, "a"), (None, "b"), False),
        ((None, None), (None, None), False),
        ((1, None), (None, None), False),
    ],
)
def test_the_call_of_a_start(
    first: tuple[int | None, str | None],
    second: tuple[int | None, str | None],
    same: bool,
) -> None:
    order = JobOrder()

    def receive(job_run: int | None, key: str | None) -> int:
        body = action_body(idempotency_key=key)
        return order.receive_start(
            ActionRequest.model_validate(body["params"] | {"job_run": job_run})
        )

    assert receive(*first) == 1
    assert receive(*second) == (1 if same else 2)


@pytest.mark.asyncio
@pytest.mark.parametrize(("job_run", "key"), [(1, None), (None, "start-1")])
async def test_a_repeated_start_keeps_a_report_that_is_not_sent(
    job_run: int | None, key: str | None, studio: respx.Route
) -> None:
    agent = Agent()

    await agent.run(job_run=job_run, key=key)
    agent.status = None
    await agent.run(job_run=job_run, key=key)
    await agent.settle()

    assert statuses(studio) == ["completed"]
    assert agent.controller.job_runs == {}


@pytest.mark.asyncio
async def test_a_newer_answer_replaces_a_report_that_is_not_sent(
    studio: respx.Route,
) -> None:
    agent = Agent()
    await agent.run()

    agent.status = "failed"
    await agent.run("step.awaiting.submit")
    await agent.settle()

    assert statuses(studio) == ["failed"]


@pytest.mark.asyncio
async def test_a_newer_answer_goes_out_after_the_report_on_its_way(
    studio: respx.Route,
) -> None:
    sending, landed = asyncio.Event(), asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["event_type"] == PUSH and not sending.is_set():
            sending.set()
            await landed.wait()
        return handshake_response(request)

    studio.mock(side_effect=slow)
    agent = Agent()
    await agent.call()
    await sending.wait()

    agent.status = "failed"
    await agent.call("step.awaiting.submit")
    await asyncio.sleep(0.05)
    assert len(agent.controller.job_pushes) == 2
    assert statuses(studio) == []  # the second push waits for the first one
    landed.set()
    await agent.settle()

    assert statuses(studio) == ["completed", "failed"]


@pytest.mark.asyncio
async def test_a_run_that_still_works_reports_its_own_end(
    studio: respx.Route,
) -> None:
    agent = Agent()
    ends = asyncio.Event()

    async def work() -> None:
        await ends.wait()

    agent.work = work
    await agent.call()

    await agent.call("step.awaiting.submit")
    assert agent.controller.job_pushes == set()

    ends.set()
    await agent.settle()
    assert statuses(studio) == ["completed"]


@pytest.mark.asyncio
async def test_a_final_job_state_with_start_job_run_is_not_pushed_twice(
    studio: respx.Route,
) -> None:
    agent = Agent()

    async def handle(request: ActionRequest) -> ActionResult:
        answer = start_job_run(agent.controller, request, lambda: None)
        await agent.settle()  # the run is over and forgotten
        return ActionResult.model_validate(
            answer.model_dump() | {"job_state": agent.state("completed")}
        )

    agent.controller.register_action("job.start", handle)
    await agent.call()
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.asyncio
async def test_a_job_state_of_another_job_is_not_pushed(
    studio: respx.Route, logged: list[str]
) -> None:
    agent = Agent()
    state = agent.state("completed")
    state["job"]["id"] = "another"

    async def handle(request: ActionRequest) -> dict[str, Any]:
        return {"status": "ok", "job_state": state}

    agent.controller.register_action("job.start", handle)
    await agent.call()
    await agent.settle()

    assert pushes(studio) == []
    assert any(f"job_id={agent.job_id}" in line for line in logged)


@pytest.mark.asyncio
async def test_a_request_with_no_job_id_takes_it_from_the_job_state(
    studio: respx.Route,
) -> None:
    agent = Agent()
    request = ActionRequest.model_validate(action_body()["params"])

    async with reporting_job_end(agent.controller, request) as answered:
        answered(await agent.handle(request))
    await agent.settle()

    [event] = events_of(studio, PUSH)
    assert event["source"]["job"] == agent.job_id


@pytest.mark.asyncio
async def test_removed_cases_of_the_job_state_and_datetimes_are_pushed(
    studio: respx.Route,
) -> None:
    agent = Agent()
    state = agent.state("completed")
    state["removed_cases"] = [{"id": "old"}]
    state["cases"][0]["started_at"] = datetime(2026, 12, 18, tzinfo=UTC)

    async def handle(request: ActionRequest) -> dict[str, Any]:
        return {"status": "ok", "job_state": state}

    agent.controller.register_action("job.start", handle)
    await agent.call()
    await agent.settle()

    [details] = pushes(studio)
    assert details["removed_cases"] == [{"id": "old"}]
    assert details["cases"][0]["started_at"].startswith("2026-12-18T00:00:00")


@pytest.mark.asyncio
async def test_the_logs_name_the_agent_the_doc_and_the_level(
    studio: respx.Route, logged: list[str]
) -> None:
    missed_start = Agent()
    missed_start.status = None
    await missed_start.call()
    no_account = Agent(account=False)
    await no_account.run()

    [missed_line] = missed(logged)
    [account_line] = [line for line in logged if "has no account" in line]
    for line, level in ((missed_line, "ERROR"), (account_line, "WARNING")):
        assert level in line
        assert f"'{AGENT_SLUG}'" in line
        assert "#report-the-end-of-a-run" in line


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action", "stop_run", "expected"),
    [
        ("job.stop", 1, ["completed"]),
        ("job.stop", 3, []),
        ("job.stop", 4, []),
        ("job.stop", None, []),
    ],
)
async def test_a_stop_of_an_older_run_keeps_the_report(
    action: str, stop_run: int | None, expected: list[str], studio: respx.Route
) -> None:
    agent = Agent()
    agent.gate = gate = asyncio.Event()
    first = asyncio.create_task(agent.call(job_run=3))
    await agent.held.wait()

    async def stopped(request: ActionRequest) -> ActionResult:
        return ActionResult(status="ok")

    agent.controller.register_action(action, stopped)
    await agent.call(action, job_run=stop_run)
    gate.set()
    await first
    await agent.settle()

    assert statuses(studio) == expected


@pytest.mark.asyncio
async def test_a_step_answered_after_a_stop_is_pushed(studio: respx.Route) -> None:
    agent = Agent()
    agent.status = "awaiting"
    await agent.run(job_run=1)
    agent.status = "cancelled"
    await agent.run("job.stop", job_run=1)

    agent.status = "completed"
    await agent.run("step.awaiting.submit")
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.asyncio
async def test_starts_with_no_job_id_do_not_drop_each_other(
    studio: respx.Route,
) -> None:
    agent = Agent()

    for job_id in ("job-a", "job-b"):
        agent.job_id = job_id
        request = ActionRequest.model_validate(action_body()["params"])
        async with reporting_job_end(agent.controller, request) as answered:
            answered(await agent.handle(request))
    await agent.settle()

    assert [event["source"]["job"] for event in events_of(studio, PUSH)] == [
        "job-a",
        "job-b",
    ]


# The outbound channel


@pytest.mark.asyncio
async def test_the_channel_pushes_the_end_of_a_run(studio: respx.Route) -> None:
    agent = Agent()
    async with FakeStudio() as channel, Running(channel, agent.controller) as running:
        connection = await running.connection()
        body = action_body()
        body["params"] |= {"job_id": agent.job_id}
        await connection.request("req-1", body)
        response = await connection.response()
        await until(lambda: len(pushes(studio)) == 1)

    assert response["body"]["result"]["status"] == "ok"
    assert statuses(studio) == ["completed"]
    assert pushes(studio)[0]["revision"] > 0


# The copy of the embeddable core


def test_the_core_manifest_holds_the_report() -> None:
    assert "protocol/a2a/job_report.py" in MODULES


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [None, "agent"])
async def test_no_call_order_is_kept_for_the_other_agents(
    mode: str | None, studio: respx.Route
) -> None:
    agent = Agent(mode)

    await agent.call()

    assert agent.controller.job_orders == {}
