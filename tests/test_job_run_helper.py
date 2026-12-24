# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``start_job_run``: the SDK runs the work and pushes how it ended."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx

from supervaizer import Case, Controller, JobFinalError, start_job_run
from supervaizer.contracts import ActionRequest, ActionResult
from supervaizer.examples.job_run_example import register_job_run_example
from supervaizer.protocol.a2a.controller import dispatch_json_rpc

from .fake_controller import (
    AGENT_SLUG,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    HandlerLog,
    action_body,
    build_controller,
    signed_token,
)
from .fake_studio import events_of, handshake_response, mock_events, until, within

pytestmark = pytest.mark.asyncio

PUSH = "supervaizer.job.updated"


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


class Agent:
    """A controller whose ``job.start`` hands ``work`` to the helper."""

    def __init__(self) -> None:
        self.job_id = f"job-{uuid4()}"
        self.work: Any = lambda: None
        self.stop_result: Any = ActionResult(status="ok")
        self.controller: Controller = build_controller(
            HandlerLog(), audience=f"supervaizer-server:{STUDIO_SERVER_PK}"
        )
        for stub in self.controller.agents:
            stub.server_agent_id = STUDIO_AGENT_ID
        self.controller.register_action("job.start", self.start)
        for action in ("job.stop", "job.complete"):
            self.controller.register_action(action, self.stop)

    def start(self, request: ActionRequest) -> ActionResult:
        return start_job_run(self.controller, request, self.work)

    async def stop(self, request: ActionRequest) -> ActionResult:
        if callable(self.stop_result):
            return await self.stop_result()
        return self.stop_result

    async def call(
        self, action: str = "job.start", job_run: int | None = None
    ) -> dict[str, Any]:
        body = action_body(action)
        body["params"] |= {"job_id": self.job_id, "job_run": job_run}
        response = await dispatch_json_rpc(
            self.controller,
            body,
            workspace_authorization_token=signed_token(action),
        )
        assert response.error is None, response.error
        assert response.result is not None
        return response.result

    async def settle(self) -> None:
        controller = self.controller
        await until(lambda: not (controller.job_tasks or controller.job_pushes))


@pytest.fixture
def agent(studio: respx.Route) -> Agent:
    return Agent()


def pushes(studio: respx.Route) -> list[dict[str, Any]]:
    return [event["details"] for event in events_of(studio, PUSH)]


def statuses(studio: respx.Route) -> list[str]:
    return [details["job"]["status"] for details in pushes(studio)]


class Gate:
    """Async work that ends when the test says so."""

    def __init__(self, result: Any = None) -> None:
        self.open = asyncio.Event()
        self.started = 0
        self.result = result

    async def __call__(self) -> Any:
        self.started += 1
        await self.open.wait()
        return self.result


async def test_the_start_answer_carries_no_job_status(
    agent: Agent, studio: respx.Route
) -> None:
    agent.work = gate = Gate()

    answer = await agent.call()

    assert answer["status"] == "ok"
    assert answer["effects"] == [{"type": "job.started", "job_id": agent.job_id}]
    assert "job_state" not in answer
    assert pushes(studio) == []
    gate.open.set()
    await agent.settle()


async def test_the_end_of_the_work_is_pushed_and_nothing_else(
    agent: Agent, studio: respx.Route
) -> None:
    await agent.call()
    await agent.settle()

    [push] = pushes(studio)
    assert push["job"] == {"status": "completed"}
    assert type(push["revision"]) is int
    assert [event.request.url.path for event in studio.calls] == [
        "/w/ws1/api/v1/ctrl-events/"
    ]
    assert agent.controller.job_runs == {}


@pytest.mark.parametrize(
    ("returned", "pushed"),
    [
        ({"metadata": {"rows": 2}}, {"status": "completed", "metadata": {"rows": 2}}),
        ({"status": "awaiting"}, {"status": "awaiting"}),
    ],
)
async def test_the_work_can_return_a_job_patch(
    agent: Agent,
    studio: respx.Route,
    returned: dict[str, Any],
    pushed: dict[str, Any],
) -> None:
    agent.work = lambda: returned

    await agent.call()
    await agent.settle()

    assert [push["job"] for push in pushes(studio)] == [pushed]


async def test_sync_work_runs_off_the_event_loop(
    agent: Agent, studio: respx.Route
) -> None:
    threads: list[int] = []
    agent.work = lambda: threads.append(threading.get_ident())

    await agent.call()
    await agent.settle()

    assert threads != [threading.get_ident()]
    assert statuses(studio) == ["completed"]


@pytest.mark.parametrize(
    "error", [RuntimeError("token sk-private"), asyncio.CancelledError()]
)
async def test_work_that_raises_is_pushed_as_failed_with_no_message(
    agent: Agent, studio: respx.Route, error: BaseException
) -> None:
    async def work() -> None:
        raise error

    agent.work = work

    await agent.call()
    await agent.settle()

    [push] = pushes(studio)
    assert push["job"] == {"status": "failed"}
    assert push["reason"] == f"Job run failed: {type(error).__name__}"
    assert "sk-private" not in str(push)


async def test_a_return_value_that_is_no_patch_fails_the_run(
    agent: Agent, studio: respx.Route
) -> None:
    agent.work = lambda: "done"

    await agent.call()
    await agent.settle()

    assert statuses(studio) == ["failed"]


async def test_a_cancelled_run_is_pushed_as_failed(
    agent: Agent, studio: respx.Route
) -> None:
    agent.work = gate = Gate()
    await agent.call()
    await until(lambda: gate.started)

    for task in agent.controller.job_tasks:
        task.cancel()
    await agent.settle()

    assert statuses(studio) == ["failed"]


async def test_a_job_that_studio_closed_gets_no_further_push(
    agent: Agent, studio: respx.Route
) -> None:
    def work() -> None:
        raise JobFinalError(agent.job_id, "cancelled", None)

    agent.work = work

    await agent.call()
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.parametrize(
    ("status_code", "body", "attempts"),
    [
        (409, {"code": "job_final", "final_status": "cancelled"}, 1),
        (409, {"code": "stale_revision", "current_revision": 2**60}, 4),
        (500, {}, 1),
    ],
)
async def test_a_refused_final_push_is_sent_a_bounded_number_of_times(
    agent: Agent,
    studio: respx.Route,
    status_code: int,
    body: dict[str, Any],
    attempts: int,
) -> None:
    studio.mock(return_value=httpx.Response(status_code, json=body))

    await agent.call()
    await agent.settle()

    assert len(pushes(studio)) == attempts


async def test_a_stale_final_push_goes_again_with_a_newer_revision(
    agent: Agent, studio: respx.Route
) -> None:
    stale = {"code": "stale_revision", "current_revision": 2**60}
    studio.mock(
        side_effect=[
            httpx.Response(409, json=stale),
            httpx.Response(201, json={"id": "event-1"}),
        ]
    )

    await agent.call()
    await agent.settle()

    assert [push["revision"] for push in pushes(studio)][1:] == [2**60 + 1]


async def test_a_newer_start_drops_the_push_of_the_older_run(
    agent: Agent, studio: respx.Route
) -> None:
    agent.work = older = Gate({"metadata": {"run": 1}})
    await agent.call(job_run=1)
    agent.work = newer = Gate({"metadata": {"run": 2}})
    await agent.call(job_run=2)

    older.open.set()
    newer.open.set()
    await agent.settle()

    assert [push["job"]["metadata"] for push in pushes(studio)] == [{"run": 2}]


async def test_a_repeated_start_of_the_active_run_starts_nothing(
    agent: Agent, studio: respx.Route
) -> None:
    agent.work = gate = Gate()

    first = await agent.call(job_run=1)
    second = await agent.call(job_run=1)

    assert second == first
    gate.open.set()
    await agent.settle()
    assert gate.started == 1
    assert statuses(studio) == ["completed"]


@pytest.mark.parametrize("action", ["job.stop", "job.complete"])
@pytest.mark.parametrize(
    ("start_run", "stop_run"), [(1, 1), (1, 2), (None, 1), (1, None)]
)
async def test_a_stopped_run_is_not_pushed(
    agent: Agent,
    studio: respx.Route,
    action: str,
    start_run: int | None,
    stop_run: int | None,
) -> None:
    agent.work = gate = Gate()
    await agent.call(job_run=start_run)

    await agent.call(action, job_run=stop_run)
    gate.open.set()
    await agent.settle()

    assert pushes(studio) == []


async def _stop_fails() -> ActionResult:
    raise RuntimeError("could not stop")


@pytest.mark.parametrize("action", ["job.stop", "job.complete"])
@pytest.mark.parametrize(
    ("stop_result", "start_run", "stop_run"),
    [
        (ActionResult.stale(), 2, 2),
        (ActionResult(status="error"), 2, 2),
        # The handler answered ok, but for an older run than this one.
        (ActionResult(status="ok"), 3, 1),
    ],
)
async def test_a_stop_that_did_not_stop_this_run_keeps_its_push(
    agent: Agent,
    studio: respx.Route,
    action: str,
    stop_result: ActionResult,
    start_run: int,
    stop_run: int,
) -> None:
    agent.work = gate = Gate()
    agent.stop_result = stop_result
    await agent.call(job_run=start_run)

    await agent.call(action, job_run=stop_run)
    gate.open.set()
    await agent.settle()

    assert statuses(studio) == ["completed"]


async def test_work_that_ends_during_the_stop_waits_for_its_answer(
    agent: Agent, studio: respx.Route
) -> None:
    agent.work = gate = Gate()
    await agent.call()

    async def stop_and_let_the_work_end() -> ActionResult:
        gate.open.set()
        for _ in range(20):
            await asyncio.sleep(0.005)
        assert pushes(studio) == []
        return ActionResult(status="ok")

    agent.stop_result = stop_and_let_the_work_end
    await agent.call("job.stop")
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.parametrize("action", ["job.stop", "job.complete"])
async def test_a_failed_stop_releases_the_push(
    agent: Agent, studio: respx.Route, action: str
) -> None:
    agent.work = gate = Gate()
    agent.stop_result = _stop_fails
    await agent.call()
    body = action_body(action)
    body["params"]["job_id"] = agent.job_id

    response = await dispatch_json_rpc(
        agent.controller,
        body,
        workspace_authorization_token=signed_token(action),
    )
    assert response.error is not None
    gate.open.set()
    await agent.settle()

    assert statuses(studio) == ["completed"]


@pytest.mark.parametrize("action", ["job.stop", "job.complete"])
async def test_a_job_that_the_helper_does_not_run_is_left_alone(
    agent: Agent, studio: respx.Route, action: str
) -> None:
    """An embedder that keeps its own runs registers plain handlers."""
    answer = await agent.call(action)

    assert answer["status"] == "ok"
    assert agent.controller.job_runs == {}
    assert agent.controller.job_tasks == set()
    assert studio.calls.call_count == 0


@pytest.mark.parametrize("action", ["job.stop", "job.complete"])
async def test_a_close_of_another_job_does_not_touch_a_run(
    agent: Agent, studio: respx.Route, action: str
) -> None:
    agent.work = gate = Gate()
    await agent.call()
    helper_job, agent.job_id = agent.job_id, f"job-{uuid4()}"

    await agent.call(action)

    [((_, job_id), run)] = agent.controller.job_runs.items()
    assert (job_id, run.over, run.holds) == (helper_job, False, 0)
    gate.open.set()
    await agent.settle()
    assert statuses(studio) == ["completed"]


@pytest.mark.parametrize("action", ["job.stop", "job.complete"])
async def test_a_close_waits_for_the_final_push_that_is_on_its_way(
    agent: Agent, studio: respx.Route, action: str
) -> None:
    """Studio must not get the end of the work after the answer to the close."""
    sending, delivered = asyncio.Event(), asyncio.Event()

    async def hold_the_push(request: httpx.Request) -> httpx.Response:
        sending.set()
        await delivered.wait()
        return handshake_response(request)

    studio.mock(side_effect=hold_the_push)
    await agent.call()
    await within(sending.wait())

    close = asyncio.create_task(agent.call(action))
    done, _ = await asyncio.wait({close}, timeout=0.1)
    assert not done
    delivered.set()

    assert (await within(close))["status"] == "ok"
    await agent.settle()


def _stop_that_joins(
    agent: Agent, gate: Gate, *, cancel: bool, status: str = "ok"
) -> Any:
    """A stop handler that ends the work and waits until its task is over."""

    async def stop() -> ActionResult:
        tasks = list(agent.controller.job_tasks)
        if cancel:
            for task in tasks:
                task.cancel()
        else:
            gate.open.set()
        if tasks:
            await asyncio.wait(tasks)
        return ActionResult(status=status)

    return stop


@pytest.mark.parametrize("action", ["job.stop", "job.complete"])
@pytest.mark.parametrize("cancel", [True, False])
async def test_a_close_that_waits_for_the_work_to_end_answers(
    agent: Agent, studio: respx.Route, action: str, cancel: bool
) -> None:
    agent.work = gate = Gate()
    await agent.call()
    await until(lambda: gate.started == 1)
    agent.stop_result = _stop_that_joins(agent, gate, cancel=cancel)

    assert (await within(agent.call(action)))["status"] == "ok"
    await agent.settle()

    assert pushes(studio) == []


@pytest.mark.parametrize(("cancel", "status"), [(True, "failed"), (False, "completed")])
async def test_a_stop_that_joined_the_work_and_failed_keeps_the_push(
    agent: Agent, studio: respx.Route, cancel: bool, status: str
) -> None:
    agent.work = gate = Gate()
    await agent.call()
    await until(lambda: gate.started == 1)
    agent.stop_result = _stop_that_joins(agent, gate, cancel=cancel, status="error")

    await within(agent.call("job.stop"))
    await agent.settle()

    assert statuses(studio) == [status]


async def test_a_close_joins_a_run_whose_push_came_back_stale(
    agent: Agent, studio: respx.Route
) -> None:
    sending, delivered = asyncio.Event(), asyncio.Event()

    async def hold_a_stale_push(request: httpx.Request) -> httpx.Response:
        sending.set()
        await delivered.wait()
        return httpx.Response(
            409, json={"code": "stale_revision", "current_revision": 2**60}
        )

    studio.mock(side_effect=hold_a_stale_push)
    await agent.call()
    await within(sending.wait())
    agent.stop_result = _stop_that_joins(agent, Gate(), cancel=False)

    close = asyncio.create_task(agent.call("job.stop"))
    await asyncio.sleep(0.05)
    delivered.set()

    assert (await within(close))["status"] == "ok"
    await agent.settle()
    assert len(pushes(studio)) == 1


async def test_a_newer_start_restores_the_job_after_an_old_push_on_its_way(
    agent: Agent, studio: respx.Route
) -> None:
    """The old final push can close the new run: the new run opens it again."""
    sending, delivered = asyncio.Event(), asyncio.Event()

    async def hold_the_first_push(request: httpx.Request) -> httpx.Response:
        if not sending.is_set():
            sending.set()
            await delivered.wait()
        return handshake_response(request)

    studio.mock(side_effect=hold_the_first_push)
    await agent.call(job_run=1)
    await within(sending.wait())
    agent.work = gate = Gate()

    try:
        answer = await within(agent.call(job_run=2))
        await asyncio.sleep(0.05)
        # Nothing of the new run goes out before the old push has landed.
        assert len(studio.calls) == 0
        assert gate.started == 0
        delivered.set()
        await until(lambda: gate.started == 1)
        assert statuses(studio) == ["completed", "in_progress"]
    finally:
        delivered.set()
        gate.open.set()

    assert answer["status"] == "ok"
    await agent.settle()
    assert statuses(studio) == ["completed", "in_progress", "completed"]
    revisions = [push["revision"] for push in pushes(studio)]
    assert revisions == sorted(set(revisions))


async def test_a_close_of_the_new_run_waits_for_the_old_push_on_its_way(
    agent: Agent, studio: respx.Route
) -> None:
    sending, delivered = asyncio.Event(), asyncio.Event()

    async def hold_the_first_push(request: httpx.Request) -> httpx.Response:
        if not sending.is_set():
            sending.set()
            await delivered.wait()
        return handshake_response(request)

    studio.mock(side_effect=hold_the_first_push)
    await agent.call(job_run=1)
    await within(sending.wait())
    agent.work = Gate()
    await agent.call(job_run=2)
    agent.stop_result = _stop_that_joins(agent, Gate(), cancel=True)

    close = asyncio.create_task(agent.call("job.stop", job_run=2))
    done, _ = await asyncio.wait({close}, timeout=0.1)
    delivered.set()
    assert not done

    assert (await within(close))["status"] == "ok"
    await agent.settle()
    assert statuses(studio) == ["completed"]


async def test_a_refused_reopening_push_does_not_start_the_work(
    agent: Agent, studio: respx.Route
) -> None:
    sending, delivered = asyncio.Event(), asyncio.Event()

    async def close_the_job(request: httpx.Request) -> httpx.Response:
        if not sending.is_set():
            sending.set()
            await delivered.wait()
            return handshake_response(request)
        return httpx.Response(409, json={"code": "job_final", "status": "completed"})

    studio.mock(side_effect=close_the_job)
    await agent.call(job_run=1)
    await within(sending.wait())
    agent.work = gate = Gate()

    await within(agent.call(job_run=2))
    delivered.set()
    gate.open.set()
    await agent.settle()

    assert gate.started == 0
    assert statuses(studio) == ["completed", "in_progress"]


async def test_the_example_pushes_no_completed_case_after_a_stop(
    agent: Agent, studio: respx.Route
) -> None:
    held, resume = asyncio.Event(), asyncio.Event()
    received = 0

    async def hold_the_second_push(request: httpx.Request) -> httpx.Response:
        nonlocal received
        received += 1
        if received == 2:
            held.set()
            await resume.wait()
        return handshake_response(request)

    studio.mock(side_effect=hold_the_second_push)
    register_job_run_example(agent.controller, AGENT_SLUG)
    await agent.call(job_run=1)
    await within(held.wait())

    await within(agent.call("job.stop", job_run=1))
    resume.set()
    await agent.settle()

    sent = [push["cases"][0]["status"] for push in pushes(studio) if "cases" in push]
    assert "completed" not in sent


def _request(**changes: Any) -> ActionRequest:
    params = action_body()["params"] | {"job_id": "job-1"} | changes
    return ActionRequest.model_validate(params)


@pytest.mark.parametrize(
    ("changes", "message"),
    [({"job_id": None}, "job_id"), ({"action": "job.sync"}, "job.start")],
)
async def test_only_a_job_start_can_start_a_run(
    agent: Agent, changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        start_job_run(agent.controller, _request(**changes), lambda: None)


async def test_a_controller_with_no_account_cannot_report_a_run(agent: Agent) -> None:
    agent.controller.account = None

    with pytest.raises(ValueError, match="account"):
        start_job_run(agent.controller, _request(), lambda: None)


async def test_the_example_reports_its_end_and_its_cases(
    agent: Agent, studio: respx.Route
) -> None:
    register_job_run_example(agent.controller, AGENT_SLUG)

    await agent.call()
    await agent.settle()

    sent = pushes(studio)
    assert [step["id"] for step in sent[-2]["cases"][0]["steps"]] == [
        "extract",
        "report",
    ]
    assert sent[-2]["cases"][0]["status"] == "completed"
    assert sent[-1]["job"] == {"status": "completed"}
    revisions = [push["revision"] for push in sent]
    assert revisions == sorted(set(revisions))


async def test_the_example_stop_answers_with_the_final_state(
    agent: Agent, studio: respx.Route
) -> None:
    release = asyncio.Event()

    async def hold_the_first_push(request: httpx.Request) -> httpx.Response:
        if len(studio.calls) == 0 and not release.is_set():
            release.set()
            await resume.wait()
        return handshake_response(request)

    resume = asyncio.Event()
    studio.mock(side_effect=hold_the_first_push)
    register_job_run_example(agent.controller, AGENT_SLUG)
    await agent.call(job_run=1)
    await within(release.wait())

    answer = await agent.call("job.stop", job_run=1)
    resume.set()
    await agent.settle()

    assert answer["job_state"]["job"]["status"] == "cancelled"
    assert [push for push in pushes(studio) if "job" in push] == []


async def test_job_final_is_final_on_an_http_controller_too(
    agent: Agent, studio: respx.Route
) -> None:
    account = agent.controller.account
    assert account is not None
    refused = {"code": "job_final", "final_status": "cancelled"}
    studio.mock(return_value=httpx.Response(409, json=refused))

    async def work() -> None:
        await account.push_job_update(agent.job_id, job={"status": "in_progress"})

    agent.work = work

    await agent.call()
    await agent.settle()

    # No revision rule: the account of a controller with a public URL. The
    # refused progress push ends the run, and no final push follows.
    assert statuses(studio) == ["in_progress"]
    assert "revision" not in pushes(studio)[0]


async def test_the_final_status_is_pushed_after_case_calls_and_case_pushes(
    agent: Agent, studio: respx.Route
) -> None:
    account = agent.controller.account
    assert account is not None

    async def work() -> None:
        case = await Case.start(
            job_id=agent.job_id,
            name="row",
            account=account,
            description="one row",
            case_id=f"case-{agent.job_id}",
        )
        await case.close({"rows": 1})
        await account.push_job_update(
            agent.job_id,
            cases=[{"id": "case-2"}],
            revision=account.next_job_revision(agent.job_id),
        )

    agent.work = work

    await agent.call()
    await agent.settle()

    # After any push during job.start, Studio can drop the job_state of the
    # start answer: only a push of the helper closes the job.
    assert len(studio.calls) >= 4
    assert pushes(studio)[-1]["job"] == {"status": "completed"}


async def test_the_case_calls_and_the_helper_share_one_revision_counter(
    agent: Agent, studio: respx.Route
) -> None:
    account = agent.controller.account
    assert account is not None
    account.require_job_revision()

    async def work() -> None:
        case = await Case.start(
            job_id=agent.job_id,
            name="row",
            account=account,
            description="one row",
            case_id=f"case-{agent.job_id}",
            workspace="ws1",
        )
        await case.close({"rows": 1})

    agent.work = work

    await agent.call()
    await agent.settle()

    revisions = [
        event["details"]["revision"]
        for event in map(json.loads, (c.request.content for c in studio.calls))
    ]
    assert len(revisions) == 3
    assert revisions == sorted(set(revisions))
