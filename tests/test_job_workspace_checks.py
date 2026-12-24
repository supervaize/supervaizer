# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The job workspace is a Studio slug: the check, its error, and its order."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx

import supervaizer
from supervaizer import Case, JobWorkspaceError
from supervaizer.channel.event_sink import StudioEventSink
from supervaizer.common import log
from supervaizer.contracts import ActionRequest
from supervaizer.event import JobUpdatedEvent
from supervaizer.protocol.a2a.job_report import reporting_job_end

from .fake_controller import action_body
from .test_job_end_report import Agent as ReportAgent
from .test_job_workspace import GUEST_URL, http_account, outbound_account

GUEST_EVENTS = "https://studio.example.test/w/guest-ws/api/v1/ctrl-events/"
PUSH = "supervaizer.job.updated"

# Values that are not the form of a Studio slug (Django ``SlugField``).
REFUSED = {
    "slash": "a/b",
    "dot_segments": "../../x",
    "query": "a?b=1",
    "fragment": "a#f",
    "space": "a b",
    "line_feed": "a\nb",
    "header_injection": "a\r\nX-Injected: 1",
    "nul": "a\x00b",
    "too_long": "x" * 5000,
    "51_chars": "x" * 51,
    "non_ascii": "équipe",
}


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router.post(url__regex=r".*/ctrl-events/$").mock(
            return_value=httpx.Response(201, json={"id": "event-1"})
        )


async def job_post(account: Any, workspace: str) -> Any:
    return await account.push_job_update(
        "job-1", job={"status": "in_progress"}, revision=1, workspace=workspace
    )


async def case_post(account: Any, workspace: str) -> Any:
    return await Case.start(
        job_id="job-1",
        name="c",
        account=account,
        description="d",
        case_id=str(uuid4()),
        workspace=workspace,
    )


async def chat_post(account: Any, workspace: str) -> Any:
    return await account.push_chat_message(
        "job-1", reply_to="u1", message_id="m", text="hi", workspace=workspace
    )


async def headers(account: Any, workspace: str) -> Any:
    return account.workspace_headers(workspace)


POSTS = {
    "push_job_update": job_post,
    "send_start_case": case_post,
    "push_chat_message": chat_post,
    "workspace_headers": headers,
}


@pytest.mark.asyncio
@pytest.mark.parametrize("make", [outbound_account, http_account])
@pytest.mark.parametrize("value", REFUSED.values(), ids=REFUSED.keys())
@pytest.mark.parametrize("method", POSTS)
async def test_a_value_that_is_not_a_slug_is_refused_before_any_request(
    studio: respx.Route, method: str, value: str, make: Any
) -> None:
    with pytest.raises(JobWorkspaceError) as refused:
        await POSTS[method](make(), value)

    assert not studio.called
    message = str(refused.value)
    prefix = method if method == "workspace_headers" else f"{method}(job_id='job-1')"
    assert message.startswith(prefix)
    assert len(message) < 300  # a long value is never shown in full
    if len(value) > 20:
        assert f"({len(value)} characters)" in message


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("value", "sent"),
    [
        ("guest-ws", "guest-ws"),
        ("Guest_WS-1", "Guest_WS-1"),
        ("  guest-ws  ", "guest-ws"),
    ],
)
async def test_a_slug_is_accepted(studio: respx.Route, value: str, sent: str) -> None:
    await job_post(outbound_account(), value)
    request = studio.calls[-1].request
    assert str(request.url) == GUEST_URL.replace("guest-ws", sent)
    assert request.headers["workspace"] == sent


@pytest.mark.asyncio
async def test_a_slug_of_50_characters_is_the_longest(studio: respx.Route) -> None:
    await job_post(outbound_account(), "x" * 50)
    assert studio.called
    with pytest.raises(JobWorkspaceError):
        await job_post(outbound_account(), "x" * 51)


def request_of(slug: str | None) -> ActionRequest:
    return ActionRequest.model_validate(
        action_body()["params"]
        | {"job_id": "job-1", "workspace": {"id": "guest-id", "slug": slug}}
    )


@pytest.mark.parametrize("value", REFUSED.values(), ids=REFUSED.keys())
def test_job_workspace_refuses_a_slug_of_another_form(value: str) -> None:
    with pytest.raises(JobWorkspaceError, match=r"^job_workspace\(job_id='job-1'\)"):
        outbound_account().job_workspace(request_of(value))


@pytest.mark.asyncio
async def test_each_refusal_is_a_job_workspace_error_and_a_value_error(
    studio: respx.Route,
) -> None:
    refusals = [
        lambda: outbound_account().push_job_update_sync("job-1", revision=1),
        lambda: http_account().push_job_update_sync("job-1", workspace="  "),
        lambda: http_account().push_job_update_sync("job-1", workspace="a/b"),
        lambda: outbound_account().job_workspace(request_of(None)),
        lambda: http_account().workspace_headers(""),
    ]
    for refusal in refusals:
        with pytest.raises(JobWorkspaceError) as refused:
            refusal()
        assert isinstance(refused.value, ValueError)
    assert supervaizer.JobWorkspaceError is JobWorkspaceError
    assert not studio.called


@pytest.mark.asyncio
async def test_a_field_limit_of_a_chat_post_is_a_plain_value_error(
    studio: respx.Route,
) -> None:
    with pytest.raises(ValueError) as refused:
        await http_account().push_chat_delta(
            "job-1", reply_to="u1", message_id="m", seq=1, text="", workspace="g"
        )
    assert not isinstance(refused.value, JobWorkspaceError)
    assert not studio.called


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_an_outbound_account_in_local_mode_still_needs_the_workspace(
    studio: respx.Route, monkeypatch: pytest.MonkeyPatch, sync: bool
) -> None:
    """``send_event`` checks the workspace before the local-mode shortcut."""
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    account = outbound_account()
    event = JobUpdatedEvent(job_id="job-1", account=account, revision=1)
    with pytest.raises(JobWorkspaceError, match=r"^send_event\(job_id='job-1'\)"):
        if sync:
            account.send_event_sync(None, event)
        else:
            await account.send_event(None, event)

    # With the workspace, local mode answers and sends nothing.
    if sync:
        account.send_event_sync(None, event, workspace="guest-ws")
    else:
        await account.send_event(None, event, workspace="guest-ws")
    assert not studio.called


def test_case_start_takes_the_workspace_by_keyword_only() -> None:
    for start in (Case.start, Case.start_sync):
        parameter = inspect.signature(start).parameters["workspace"]
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY


@pytest.mark.asyncio
async def test_the_event_sink_logs_the_reason_of_a_refused_job_event(
    studio: respx.Route,
) -> None:
    lines: list[str] = []
    sink_log = log.add(lambda message: lines.append(str(message)), level="ERROR")
    sink = StudioEventSink(outbound_account())
    sink.publish(PUSH, {"agent_slug": "agent-1"})
    await sink.aclose()
    log.remove(sink_log)

    assert sink.failed_event_count == 1
    assert not studio.called
    assert any(
        "error=JobWorkspaceError reason=send_event(job_id=None)" in line
        for line in lines
    )


async def run(agent: ReportAgent, job_run: int) -> None:
    request = ActionRequest.model_validate(
        action_body()["params"]
        | {
            "job_id": agent.job_id,
            "job_run": job_run,
            "workspace": {"id": "guest-id", "slug": "guest-ws"},
        }
    )
    async with reporting_job_end(agent.controller, request) as answered:
        answered(await agent.handle(request))


@pytest.mark.asyncio
async def test_the_reopening_push_goes_to_the_workspace_of_the_job(
    studio: respx.Route,
) -> None:
    sending, landed = asyncio.Event(), asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content)["event_type"] == PUSH and not sending.is_set():
            sending.set()
            await landed.wait()
        return httpx.Response(201, json={"id": "event-1"})

    studio.mock(side_effect=slow)
    agent = ReportAgent()
    assert agent.controller.account is not None
    agent.controller.account.require_job_revision()
    await run(agent, 1)
    await sending.wait()

    agent.status = "in_progress"
    again = asyncio.create_task(run(agent, 2))
    await asyncio.sleep(0.05)
    landed.set()
    await again
    await agent.settle()

    pushes = [
        (str(call.request.url), json.loads(call.request.content))
        for call in studio.calls
    ]
    assert [(url, body["details"]["job"]["status"]) for url, body in pushes] == [
        (GUEST_EVENTS, "completed"),
        (GUEST_EVENTS, "in_progress"),
    ]
    assert {body["workspace"] for _, body in pushes} == {"guest-ws"}
