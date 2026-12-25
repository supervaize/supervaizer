# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""An HTTP controller posts the events of a job to the workspace of the job."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from pytest_mock import MockerFixture

from supervaizer import Case, ChatReply, start_job_run
from supervaizer.account import Account
from supervaizer.common import log
from supervaizer.contracts import ActionRequest
from supervaizer.job_push import JobWorkspaceError
from supervaizer.protocol.a2a import job_report
from supervaizer.protocol.a2a.job_report import reporting_job_end
from supervaizer.rule_controls import RuleCheckpointGate

from .fake_controller import EVENTS_URL, action_body
from .test_job_end_report import Agent as ReportAgent
from .test_job_workspace_flows import GUEST_EVENTS, SNAPSHOT, checkpoint, targets

Sent = tuple[str, str, list[tuple[bytes, bytes]], bytes]


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router.post(url__regex=r".*/ctrl-events/$").mock(
            return_value=httpx.Response(201, json={"id": "event-1"})
        )


class _Frozen(datetime):
    @classmethod
    def now(cls, tz: Any = None) -> _Frozen:
        return cls(2026, 1, 2, 3, 4, 5, 678901, tzinfo=UTC)


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fix the two values that come from the clock: revision and finished_at."""
    monkeypatch.setattr(Account, "next_job_revision", lambda self, job_id: 7)
    monkeypatch.setattr(job_report, "datetime", _Frozen)


def job_request(job_id: str, slug: str | None, **fields: Any) -> ActionRequest:
    return ActionRequest.model_validate(
        action_body()["params"]
        | {"job_id": job_id, "workspace": {"id": "ws-id", "slug": slug}}
        | fields
    )


async def run_job(studio: respx.Route, slug: str | None, report: bool) -> list[Sent]:
    """The requests of one HTTP job start, or of one job end that the SDK reports."""
    before = len(studio.calls)
    agent = ReportAgent()
    agent.job_id = "job-1"
    request = job_request(agent.job_id, slug)
    if report:
        async with reporting_job_end(agent.controller, request) as answered:
            answered(await agent.handle(request))
    else:
        start_job_run(agent.controller, request, lambda: None)
    await agent.settle()
    return [
        (
            call.request.method,
            str(call.request.url),
            list(call.request.headers.raw),
            call.request.content,
        )
        for call in studio.calls[before:]
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("report", [False, True])
@pytest.mark.usefixtures("frozen")
async def test_a_slug_equal_to_the_account_workspace_changes_no_byte(
    studio: respx.Route, report: bool
) -> None:
    # The account of ReportAgent has the workspace "ws1".
    named = await run_job(studio, "ws1", report)
    unnamed = await run_job(studio, None, report)

    assert len(named) == 1
    assert named[0][1] == EVENTS_URL
    # Address, every header (content-length too) and the raw body.
    assert named == unnamed


@pytest.mark.asyncio
async def test_each_post_of_an_http_guest_job_goes_to_the_guest_workspace(
    studio: respx.Route,
) -> None:
    started = ReportAgent()
    request = job_request(started.job_id, "guest-ws")
    start_job_run(started.controller, request, lambda: None)
    await started.settle()

    ended = ReportAgent()
    request = job_request(ended.job_id, "guest-ws")
    async with reporting_job_end(ended.controller, request) as answered:
        answered(await ended.handle(request))
    await ended.settle()

    account = ended.controller.account
    assert account is not None
    workspace = account.job_workspace(request)
    reply = ChatReply(account, ended.job_id, "u1", workspace=workspace)
    assert await reply.delta("hi")
    await reply.finish("hi there")
    await Case.start(
        job_id=ended.job_id,
        name="c",
        account=account,
        description="d",
        case_id="case-guest",
        workspace=workspace,
    )

    guest = (GUEST_EVENTS, "guest-ws", "guest-ws")
    # Job start, job end, chat delta, chat message, case start.
    assert targets(studio) == [guest] * 5


@pytest.mark.asyncio
async def test_the_rule_checkpoint_of_an_http_guest_job_names_the_guest_workspace(
    mocker: MockerFixture,
) -> None:
    post = mocker.patch(
        "supervaizer.rule_controls._httpx_client.post",
        new=mocker.AsyncMock(side_effect=httpx.ConnectError("offline")),
    )
    agent = ReportAgent()
    assert agent.controller.account is not None
    request = job_request(
        "job-1",
        "guest-ws",
        input={"rule_snapshot": SNAPSHOT.model_dump(mode="json")},
    )
    gate = RuleCheckpointGate.from_job_start(agent.controller.account, request)
    with pytest.raises(RuntimeError, match="request failed"):
        await checkpoint(gate)

    assert post.await_args.kwargs["headers"]["workspace"] == "guest-ws"


@pytest.mark.asyncio
@pytest.mark.parametrize("outbound", [False, True])
async def test_a_slug_of_another_form_raises_and_sends_nothing(
    studio: respx.Route, outbound: bool
) -> None:
    lines: list[str] = []
    sink = log.add(lambda message: lines.append(str(message)), level="ERROR")
    try:
        agent = ReportAgent()
        account = agent.controller.account
        assert account is not None
        if outbound:
            account.require_job_revision()
        request = job_request(agent.job_id, "a/b")

        with pytest.raises(JobWorkspaceError, match="job_workspace"):
            account.job_workspace(request)
        with pytest.raises(JobWorkspaceError):
            start_job_run(agent.controller, request, lambda: None)
        assert not agent.controller.job_runs

        async with reporting_job_end(agent.controller, request) as answered:
            answered(await agent.handle(request))
        await agent.settle()
    finally:
        log.remove(sink)

    assert not studio.called
    assert any("The end of a run is not pushed" in line for line in lines)


def test_an_outbound_request_without_slug_names_the_rule() -> None:
    account = Account(workspace_id="ws1", api_key="k", api_url="https://s.test")
    account.require_job_revision()
    with pytest.raises(JobWorkspaceError) as refused:
        account.job_workspace(job_request("job-1", None))
    assert str(refused.value) == (
        "The request of job 'job-1' has no workspace.slug: an outbound controller "
        "posts the events of a job to the workspace of the job, and Studio names "
        "it by its slug."
    )
