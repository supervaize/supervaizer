# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The Case API sends ``supervaizer.job.updated`` with a complete case snapshot."""

import json
from itertools import count
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx

from supervaizer import Account, JobFinalError, StaleRevisionResult
from supervaizer.case import Case, CaseNodeUpdate
from supervaizer.lifecycle import EntityStatus

JOB_ID = "job-case-events"


@pytest.fixture
def account() -> Account:
    return Account(
        workspace_id="team-1", api_key="k", api_url="https://studio.example.test"
    )


@pytest.fixture
def studio(respx_mock: respx.MockRouter, account: Account) -> respx.Route:
    return respx_mock.post(account.url_event).mock(
        return_value=httpx.Response(201, json={})
    )


@pytest.fixture
def revisions(mocker: Any) -> Any:
    """The shared revision counter of the account, replaced by 100, 101, ..."""
    numbers = count(100)
    return mocker.patch.object(
        Account,
        "next_job_revision",
        side_effect=lambda job_id: next(numbers),
    )


def _body(route: respx.Route, call: int = -1) -> dict[str, Any]:
    return json.loads(route.calls[call].request.content)


def _case_sent(route: respx.Route, call: int = -1) -> dict[str, Any]:
    (case,) = _body(route, call)["details"]["cases"]
    return case


async def _start(account: Account, **kwargs: Any) -> Case:
    return await Case.start(
        job_id=JOB_ID,
        name="Greet",
        account=account,
        description="Greet the contact",
        case_id=str(uuid4()),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_start_sends_a_job_update_with_the_complete_case(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account, metadata={"lang": "fr", "_private": "x"})

    body = _body(studio)
    assert body["event_type"] == "supervaizer.job.updated"
    assert body["source"] == {"job": JOB_ID}
    assert set(body["details"]) == {"cases"}
    sent = _case_sent(studio)
    assert sent["id"] == case.id
    assert sent["title"] == "Greet"
    assert sent["status"] == "in_progress"
    assert sent["started_at"]
    assert sent["metadata"] == {"lang": "fr", "description": "Greet the contact"}


@pytest.mark.asyncio
async def test_each_push_sends_all_steps_in_order(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    started_at = _case_sent(studio)["started_at"]
    await case.update(CaseNodeUpdate(name="one", cost=1.0, payload={"n": 1}))
    await case.update(CaseNodeUpdate(name="two", cost=2.0))

    sent = _case_sent(studio)
    assert sent["started_at"] == started_at
    assert [(s["id"], s["title"], s["cost"], s["status"]) for s in sent["steps"]] == [
        ("1", "one", 1.0, "completed"),
        ("2", "two", 2.0, "completed"),
    ]
    assert sent["steps"][0]["activity"] == "operation"
    assert sent["steps"][0]["payload"] == {"n": 1}


@pytest.mark.asyncio
async def test_an_error_update_fails_the_step_and_the_case(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    await case.update(CaseNodeUpdate(name="boom", error="no answer"))

    sent = _case_sent(studio)
    assert sent["status"] == "failed"
    assert sent["steps"][0]["status"] == "failed"
    assert sent["steps"][0]["error"] == "no answer"


@pytest.mark.asyncio
async def test_patch_step_sends_all_steps_with_the_patched_one_in_place(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    await case.update(CaseNodeUpdate(name="one"))
    await case.update(CaseNodeUpdate(name="two"))
    await case.patch_step(1, CaseNodeUpdate(name="one, done"))

    assert [s["title"] for s in _case_sent(studio)["steps"]] == ["one, done", "two"]


@pytest.mark.asyncio
async def test_patch_step_refuses_a_position_studio_cannot_express(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)

    with pytest.raises(ValueError, match="step 4"):
        await case.patch_step(4, CaseNodeUpdate(name="gap"))

    assert studio.call_count == 1


@pytest.mark.asyncio
async def test_close_completes_the_case_and_keeps_the_final_step(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    await case.update(CaseNodeUpdate(name="one", cost=1.0))
    await case.close({"answer": "yes"}, final_cost=5.0)

    sent = _case_sent(studio)
    assert sent["status"] == "completed"
    assert sent["finished_at"].endswith("Z")
    assert sent["metadata"]["result"] == {"answer": "yes"}
    assert [(s["title"], s["cost"], s["is_final"]) for s in sent["steps"]] == [
        ("one", 1.0, False),
        ("Result", 4.0, True),
    ]
    assert len(case.updates) == 2


FORM = {
    "supervaizer_form": {
        "question": "Go on?",
        "answer": {
            "fields": [
                {
                    "name": "approved",
                    "description": "Approve",
                    "field_type": "BooleanField",
                    "required": True,
                },
                {"name": "comment", "field_type": "TextField"},
                {"name": "size", "field_type": "ChoiceField", "choices": [["s", "S"]]},
            ]
        },
    }
}


@pytest.mark.asyncio
async def test_request_human_input_sends_an_awaiting_step_with_its_form(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    await case.request_human_input(
        CaseNodeUpdate(name="review", payload=FORM), "Go on?"
    )

    sent = _case_sent(studio)
    assert sent["status"] == "awaiting"
    assert sent["steps"][0]["status"] == "awaiting"
    assert sent["steps"][0]["awaiting"] == {
        "reason": "Go on?",
        "surface": "case.step.awaiting",
        "action": "step.awaiting.submit",
        "fields": [
            {"id": "approved", "label": "Approve", "type": "boolean", "required": True},
            {
                "id": "comment",
                "label": "comment",
                "type": "string",
                "required": False,
                "multiline": True,
            },
            {
                "id": "size",
                "label": "size",
                "type": "select",
                "required": False,
                "options": [{"value": "s", "label": "S"}],
            },
        ],
    }


@pytest.mark.asyncio
async def test_a_request_without_a_form_is_awaiting_without_fields(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    await case.request_human_input(CaseNodeUpdate(name="wait"), "?")

    step = _case_sent(studio)["steps"][0]
    assert step["status"] == "awaiting"
    assert "awaiting" not in step


@pytest.mark.asyncio
async def test_the_answer_completes_the_awaiting_step(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    await case.request_human_input(
        CaseNodeUpdate(name="review", payload=FORM), "Go on?"
    )
    await case.receive_human_input(CaseNodeUpdate(name="answer"))

    sent = _case_sent(studio)
    assert sent["status"] == "in_progress"
    assert [s["status"] for s in sent["steps"]] == ["completed", "completed"]
    assert "awaiting" not in sent["steps"][0]
    assert case.status == EntityStatus.IN_PROGRESS


def test_sync_case_calls_send_the_same_snapshot(
    account: Account, studio: respx.Route
) -> None:
    case = Case.start_sync(
        job_id=JOB_ID,
        name="Greet",
        account=account,
        description="d",
        case_id=str(uuid4()),
    )
    case.update_sync(CaseNodeUpdate(name="one"))
    case.close_sync({})

    assert _body(studio)["event_type"] == "supervaizer.job.updated"
    assert [s["title"] for s in _case_sent(studio)["steps"]] == ["one", "Result"]


@pytest.mark.asyncio
async def test_inbound_case_pushes_carry_no_revision(
    account: Account, studio: respx.Route, revisions: Any
) -> None:
    await _start(account)

    assert "revision" not in _body(studio)["details"]
    revisions.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_outbound_case_pushes_use_the_account_revision_counter(
    account: Account, studio: respx.Route, revisions: Any, sync: bool
) -> None:
    account.require_job_revision()
    # An outbound controller names the workspace of the job.
    case = await _start(account, workspace="team-1")
    if sync:
        case.update_sync(CaseNodeUpdate(name="one"))
    else:
        await case.update(CaseNodeUpdate(name="one"))

    assert [_body(studio, i)["details"]["revision"] for i in (0, 1)] == [100, 101]
    revisions.assert_called_with(JOB_ID)


STALE = httpx.Response(409, json={"code": "stale_revision", "current_revision": 500})


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_a_stale_push_is_sent_again_with_a_new_revision(
    account: Account, studio: respx.Route, revisions: Any, sync: bool
) -> None:
    account.require_job_revision()
    # An outbound controller names the workspace of the job.
    case = await _start(account, workspace="team-1")
    studio.side_effect = [STALE, httpx.Response(201, json={})]
    if sync:
        case.update_sync(CaseNodeUpdate(name="one"))
    else:
        await case.update(CaseNodeUpdate(name="one"))

    assert [_body(studio, i)["details"]["revision"] for i in (1, 2)] == [101, 102]


@pytest.mark.asyncio
async def test_stale_retries_stop_after_three_attempts(
    account: Account, studio: respx.Route, revisions: Any
) -> None:
    account.require_job_revision()
    # An outbound controller names the workspace of the job.
    case = await _start(account, workspace="team-1")
    studio.side_effect = None
    studio.return_value = STALE

    result = await account.send_update_case(case, CaseNodeUpdate(index=1, name="one"))

    assert isinstance(result, StaleRevisionResult)
    assert studio.call_count == 4


@pytest.mark.asyncio
async def test_an_unconfirmed_stale_case_does_not_register_a_rule_checkpoint_case(
    account: Account, studio: respx.Route, revisions: Any
) -> None:
    account.require_job_revision()
    # An outbound controller names the workspace of the job.
    case = await _start(account, workspace="team-1")
    studio.return_value = STALE

    with pytest.raises(RuntimeError, match="did not confirm"):
        await case.sync_rule_checkpoint_case()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (httpx.Response(409, json={"code": "job_final"}), JobFinalError),
        (httpx.Response(500), httpx.HTTPStatusError),
    ],
    ids=["job_final", "invalid_snapshot"],
)
async def test_a_refused_case_push_is_not_sent_again(
    account: Account,
    studio: respx.Route,
    revisions: Any,
    answer: httpx.Response,
    error: type[Exception],
) -> None:
    account.require_job_revision()
    # An outbound controller names the workspace of the job.
    case = await _start(account, workspace="team-1")
    studio.return_value = answer

    with pytest.raises(error):
        await case.update(CaseNodeUpdate(name="one"))

    assert studio.call_count == 2
    assert case.updates == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "form",
    [
        {"question": "s3cret", "answer": {"oops": "s3cret"}},
        {"question": "s3cret", "answer": {"fields": [{"label": "s3cret"}]}},
        "s3cret",
    ],
    ids=["no_fields", "no_name", "not_a_dict"],
)
async def test_a_form_that_studio_cannot_show_is_refused(
    account: Account, studio: respx.Route, form: Any
) -> None:
    case = await _start(account)

    with pytest.raises(ValueError, match="answer.fields") as refused:
        await case.request_human_input(
            CaseNodeUpdate(name="review", payload={"supervaizer_form": form}), "?"
        )

    assert "s3cret" not in str(refused.value)
    assert refused.value.__suppress_context__
    assert studio.call_count == 1
    assert case.updates == []
    assert case.status == EntityStatus.IN_PROGRESS


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_a_step_added_by_patch_step_stays_in_later_pushes(
    account: Account, studio: respx.Route, sync: bool
) -> None:
    case = await _start(account)
    await case.update(CaseNodeUpdate(name="one"))
    if sync:
        case.patch_step_sync(2, CaseNodeUpdate(name="two"))
    else:
        await case.patch_step(2, CaseNodeUpdate(name="two"))
    await case.update(CaseNodeUpdate(name="three"))

    steps = _case_sent(studio)["steps"]
    assert [s["title"] for s in steps] == ["one", "two", "three"]


def test_an_update_can_be_rebuilt_from_its_stored_fields() -> None:
    update = CaseNodeUpdate(name="review", payload=FORM)
    update.awaiting_input = True

    assert CaseNodeUpdate(**update.model_dump()).awaiting_input is True


@pytest.mark.asyncio
async def test_close_without_an_answer_completes_the_case(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    await case.request_human_input(CaseNodeUpdate(name="review"), "?")
    await case.close({})

    sent = _case_sent(studio)
    assert case.status == EntityStatus.COMPLETED
    assert sent["status"] == "completed"
    assert [s["status"] for s in sent["steps"]] == ["completed", "completed"]


@pytest.mark.asyncio
async def test_a_final_cost_below_the_step_costs_is_what_studio_adds_up(
    account: Account, studio: respx.Route
) -> None:
    case = await _start(account)
    await case.update(CaseNodeUpdate(name="one", cost=2.0))
    await case.update(CaseNodeUpdate(name="two", cost=3.0))
    await case.close({}, final_cost=1.5)

    assert [s.get("cost") for s in _case_sent(studio)["steps"]] == [1.5, 0.0, None]
    assert case.total_cost == 1.5
    assert [u.cost for u in case.updates] == [2.0, 3.0, None]
