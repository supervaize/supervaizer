# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The number of a workspace is refused where the SDK needs its slug."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
import respx
from pydantic import ValidationError

from supervaizer import Case, JobWorkspaceError, context
from supervaizer.account import Account, _case_workspace
from supervaizer.case import CaseNodeUpdate
from supervaizer.chat import ChatReply
from supervaizer.contracts import RuleCheckpointSnapshot
from supervaizer.event import JobUpdatedEvent
from supervaizer.rule_controls import RuleCheckpointGate

from .test_job_workspace import (
    API,
    JOB,
    POSTS,
    http_account,
    outbound_account,
    post,
    request_of,
)

HINT = "account.job_workspace(request)"
NUMBERS = ["42", " 42 ", "0", 42, 0]
RECORD = {
    "sku": "interview_minute",
    "quantity": "1",
    "unit": "minute",
    "job_id": JOB,
    "idempotency_key": "k1",
    "occurred_at": "2026-10-30T10:00:00Z",
}
Call = Callable[[Account, Any], Any]


def new_case(account: Account, workspace: Any = None) -> Case:
    case = Case(
        id=str(uuid4()),
        job_id=JOB,
        name="c",
        account=account,
        description="d",
        status="in_progress",
    )
    # Set after the creation: pydantic does not check an assignment.
    case.workspace = workspace
    return case


def job_post(name: str) -> Call:
    return lambda account, workspace: post(account, name, workspace=workspace)


def start(method: str) -> Call:
    return lambda account, workspace: getattr(Case, method)(
        job_id=JOB, name="c", account=account, description="d", workspace=workspace
    )


def start_event(method: str) -> Call:
    return lambda account, workspace: getattr(account, method)(
        None,
        JobUpdatedEvent(job_id=JOB, account=account, reason="r", revision=1),
        workspace=workspace,
    )


def case_post(method: str, *update: Any, own: bool) -> Call:
    """A case post with the workspace of the case (``own``) or the argument."""

    def call(account: Account, workspace: Any) -> Any:
        if own:
            return getattr(account, method)(new_case(account, workspace), *update)
        return getattr(account, method)(new_case(account), *update, workspace=workspace)

    return call


def consumption(method: str) -> Call:
    return lambda account, workspace: getattr(account, method)(
        [RECORD], agent_slug="aidan", workspace_id=workspace
    )


def checkpoint(account: Account, workspace: Any) -> Any:
    snapshot = RuleCheckpointSnapshot.model_construct(
        hash="h", checkpoint_token="token"
    )
    gate = RuleCheckpointGate(
        account, snapshot, agent_slug="aidan", workspace=workspace
    )
    return gate.checkpoint(
        occurrence_id="o",
        phase="before",
        job_id=JOB,
        case_id="c",
        step_id="s",
        context={},
    )


def reply(account: Account, workspace: Any) -> ChatReply:
    return ChatReply(account, JOB, "u1", workspace=workspace)


UPDATE = CaseNodeUpdate(index=1, name="s")
CALLS: dict[str, Call] = {
    **{name: job_post(name) for name in POSTS},
    "send_event": start_event("send_event"),
    "send_event_sync": start_event("send_event_sync"),
    "Case.start": start("start"),
    "Case.start_sync": start("start_sync"),
    "send_start_case": case_post("send_start_case", own=False),
    "send_start_case_sync": case_post("send_start_case_sync", own=False),
    "send_update_case": case_post("send_update_case", UPDATE, own=False),
    "send_update_case_sync": case_post("send_update_case_sync", UPDATE, own=False),
    "Case.workspace": case_post("send_update_case", UPDATE, own=True),
    "Case.workspace_sync": case_post("send_update_case_sync", UPDATE, own=True),
    "ChatReply.delta": lambda account, ws: reply(account, ws).delta("hi"),
    "ChatReply.finish": lambda account, ws: reply(account, ws).finish("hi"),
    "RuleCheckpointGate.checkpoint": checkpoint,
    "workspace_headers": lambda account, ws: account.workspace_headers(ws),
    "report_consumption": consumption("report_consumption"),
    "report_consumption_sync": consumption("report_consumption_sync"),
    "ContextClient.search": lambda account, ws: account.context.search(
        query="q", expected_workspace_id=ws
    ),
    "ContextClient.open": lambda account, ws: account.context.open(
        ref="r", expected_workspace_id=ws
    ),
    "context.search": lambda account, ws: context.search(
        account=account, query="q", expected_workspace_id=ws
    ),
    "context.open": lambda account, ws: context.open(
        account=account, ref="r", expected_workspace_id=ws
    ),
}


@pytest.fixture(autouse=True)
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    """Every request of a test: a Studio that accepts one consumption record."""
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router.route().mock(
            return_value=httpx.Response(
                200,
                json={"results": [{"idempotency_key": "k1", "status": "accepted"}]},
            )
        )


async def run(name: str, account: Account, workspace: Any) -> Any:
    result = CALLS[name](account, workspace)
    return await result if inspect.isawaitable(result) else result


@pytest.mark.asyncio
@pytest.mark.parametrize("make", [outbound_account, http_account])
@pytest.mark.parametrize("number", NUMBERS, ids=repr)
@pytest.mark.parametrize("name", CALLS)
async def test_a_workspace_number_is_refused_before_any_request(
    studio: respx.Route, name: str, number: Any, make: Callable[[], Account]
) -> None:
    with pytest.raises(JobWorkspaceError) as refused:
        await run(name, make(), number)

    assert not studio.called
    message = str(refused.value)
    assert HINT in message
    assert repr(str(number).strip()) in message
    assert "Nothing was sent." in message


@pytest.mark.asyncio
@pytest.mark.parametrize("slug", ["team-2027", "2027-team", "20_27", "1a"])
@pytest.mark.parametrize("name", ["report_consumption", "report_consumption_sync"])
async def test_consumption_goes_to_a_slug_with_digits(
    studio: respx.Route, name: str, slug: str
) -> None:
    receipts = await run(name, http_account(), slug)

    assert [receipt.status for receipt in receipts] == ["accepted"]
    request = studio.calls.last.request
    assert str(request.url) == f"{API}/w/{slug}/api/v1/billing/consumption/"
    assert request.headers["workspace"] == slug


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["push_job_update", "push_job_update_sync"])
async def test_a_job_post_goes_to_a_slug_with_digits(
    studio: respx.Route, name: str
) -> None:
    await run(name, http_account(), "team-2027")

    request = studio.calls.last.request
    assert str(request.url) == f"{API}/w/team-2027/api/v1/ctrl-events/"
    assert request.headers["workspace"] == "team-2027"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["report_consumption", "report_consumption_sync"])
@pytest.mark.parametrize("own", ["owner-ws", "42"])
async def test_consumption_without_workspace_goes_to_the_account(
    studio: respx.Route, name: str, own: str
) -> None:
    """The rule is for the argument of a call, not for the configured account."""
    await run(name, Account(workspace_id=own, api_key="k", api_url=API), None)

    request = studio.calls.last.request
    assert str(request.url) == f"{API}/w/{own}/api/v1/billing/consumption/"
    assert request.headers["workspace"] == own


@pytest.mark.parametrize("make", [outbound_account, http_account])
def test_job_workspace_refuses_a_request_whose_slug_is_a_number(
    make: Callable[[], Account],
) -> None:
    with pytest.raises(JobWorkspaceError) as refused:
        make().job_workspace(request_of("42"))
    assert str(refused.value).startswith("job_workspace(job_id='job-1'): ")
    assert HINT in str(refused.value)


def test_a_case_is_not_built_with_an_integer_workspace() -> None:
    with pytest.raises(ValidationError) as refused:
        Case(
            id=str(uuid4()),
            job_id=JOB,
            name="c",
            account=http_account(),
            description="d",
            status="in_progress",
            workspace=42,
        )
    assert HINT in str(refused.value)


def test_a_long_number_is_not_shown_in_full() -> None:
    with pytest.raises(JobWorkspaceError) as refused:
        http_account().workspace_headers("7" * 5000)
    assert "(5000 characters)" in str(refused.value)
    assert len(str(refused.value)) < 350


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "where"),
    [
        ("workspace_headers", "workspace_headers"),
        ("report_consumption", "report_consumption"),
        ("report_consumption_sync", "report_consumption"),
        ("ContextClient.search", "expected_workspace_id"),
        ("ContextClient.open", "expected_workspace_id"),
    ],
)
async def test_the_message_says_what_to_pass(name: str, where: str) -> None:
    with pytest.raises(JobWorkspaceError) as refused:
        await run(name, http_account(), "42")
    assert str(refused.value) == (
        f"{where}: workspace '42' is a number, not a workspace slug. Pass the "
        "slug: account.job_workspace(request) gives it for the job of a request. "
        "Nothing was sent."
    )


def test_a_number_of_20_digits_is_shown_in_full() -> None:
    with pytest.raises(JobWorkspaceError) as refused:
        http_account().workspace_headers("7" * 20)
    assert f"workspace '{'7' * 20}' is" in str(refused.value)


@pytest.mark.parametrize("sender", [SimpleNamespace(), Mock()])
def test_a_sender_that_is_not_a_case_has_no_workspace(sender: Any) -> None:
    assert _case_workspace(sender, None) is None


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (
            " ",
            (
                "workspace_headers: workspace must be the slug of the workspace of the "
                "job, not blank. Nothing was sent."
            ),
        ),
        (
            "a/b",
            (
                "workspace_headers: workspace 'a/b' is not a workspace slug (letters, "
                "digits, '-' and '_', at most 50 characters). Nothing was sent."
            ),
        ),
    ],
)
def test_the_other_refusals_keep_their_message(value: str, message: str) -> None:
    with pytest.raises(JobWorkspaceError) as refused:
        http_account().workspace_headers(value)
    assert str(refused.value) == message


def test_a_blank_consumption_workspace_keeps_its_message() -> None:
    with pytest.raises(ValueError) as refused:
        http_account().report_consumption_sync([], agent_slug="a", workspace_id=" ")
    assert str(refused.value) == "report_consumption workspace_id must not be blank"
