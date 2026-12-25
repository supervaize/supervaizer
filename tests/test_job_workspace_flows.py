# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The workspace of a job: the case posts and the helpers that pass it on."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx
from pytest_mock import MockerFixture

from supervaizer import Case, ChatReply, start_job_run
from supervaizer.case import CaseNodeUpdate
from supervaizer.channel.event_sink import StudioEventSink
from supervaizer.common import log
from supervaizer.contracts import ActionRequest, RuleCheckpointSnapshot
from supervaizer.protocol.a2a.job_report import reporting_job_end
from supervaizer.rule_controls import RuleCheckpointGate

from .fake_controller import EVENTS_URL, action_body
from .fake_studio import until
from .test_job_end_report import Agent as ReportAgent
from .test_job_workspace import GUEST_URL, OWNER_URL, http_account, outbound_account

GUEST_EVENTS = "https://studio.example.test/w/guest-ws/api/v1/ctrl-events/"


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router.post(url__regex=r".*/ctrl-events/$").mock(
            return_value=httpx.Response(201, json={"id": "event-1"})
        )


def targets(route: respx.Route) -> list[tuple[str, str, str]]:
    """(address, ``workspace`` header, body ``workspace``) of each post."""
    return [
        (
            str(call.request.url),
            call.request.headers["workspace"],
            json.loads(call.request.content)["workspace"],
        )
        for call in route.calls
    ]


async def start(account: Any, sync: bool, **kwargs: Any) -> Case:
    fields = {"job_id": "job-1", "name": "c", "account": account, "description": "d"}
    if sync:
        return Case.start_sync(case_id=str(uuid4()), **fields, **kwargs)
    return await Case.start(case_id=str(uuid4()), **fields, **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_the_case_posts_go_to_the_workspace_of_the_case(
    studio: respx.Route, sync: bool
) -> None:
    case = await start(outbound_account(), sync, workspace="guest-ws")
    if sync:
        case.update_sync(CaseNodeUpdate(name="one"))
    else:
        await case.update(CaseNodeUpdate(name="one"))

    assert targets(studio) == [(GUEST_URL, "guest-ws", "guest-ws")] * 2
    # The workspace of the case is not a field of the case on the wire.
    sent_case = json.loads(studio.calls[0].request.content)["details"]["cases"][0]
    assert "workspace" not in sent_case


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_an_outbound_case_without_workspace_is_refused_before_any_request(
    studio: respx.Route, sync: bool
) -> None:
    method = "send_start_case_sync" if sync else "send_start_case"
    with pytest.raises(ValueError, match=rf"^{method}\(job_id='job-1'\)"):
        await start(outbound_account(), sync)
    assert not studio.called


@pytest.mark.asyncio
async def test_the_workspace_argument_of_a_case_post_wins(
    studio: respx.Route,
) -> None:
    account = outbound_account()
    case = await start(account, False, workspace="guest-ws")
    await account.send_update_case(
        case, CaseNodeUpdate(index=1, name="one"), workspace="other-ws"
    )
    account.send_start_case_sync(case, workspace="other-ws")

    assert [target[0] for target in targets(studio)] == [
        GUEST_URL,
        GUEST_URL.replace("guest-ws", "other-ws"),
        GUEST_URL.replace("guest-ws", "other-ws"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_an_http_case_goes_to_the_account_workspace(
    studio: respx.Route, sync: bool
) -> None:
    await start(http_account(), sync)
    assert targets(studio) == [(OWNER_URL, "owner-ws", "owner-ws")]


def guest_request(agent: ReportAgent, slug: str | None = "guest-ws") -> ActionRequest:
    return ActionRequest.model_validate(
        action_body()["params"]
        | {"job_id": agent.job_id, "workspace": {"id": "guest-id", "slug": slug}}
    )


@pytest.mark.asyncio
async def test_start_job_run_pushes_to_the_workspace_of_the_job(
    studio: respx.Route,
) -> None:
    agent = ReportAgent()
    assert agent.controller.account is not None
    agent.controller.account.require_job_revision()

    start_job_run(agent.controller, guest_request(agent), lambda: None)
    await agent.settle()

    assert targets(studio) == [(GUEST_EVENTS, "guest-ws", "guest-ws")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("slug", "target"),
    [
        ("guest-ws", (GUEST_EVENTS, "guest-ws", "guest-ws")),
        (None, (EVENTS_URL, "ws1", "ws1")),
    ],
)
async def test_start_job_run_of_an_http_controller_pushes_to_the_workspace_of_the_job(
    studio: respx.Route, slug: str | None, target: tuple[str, str, str]
) -> None:
    agent = ReportAgent()

    start_job_run(agent.controller, guest_request(agent, slug), lambda: None)
    await agent.settle()

    # A request that names no workspace: the account workspace, as before.
    assert targets(studio) == [target]


@pytest.mark.asyncio
async def test_start_job_run_refuses_a_request_without_slug(
    studio: respx.Route,
) -> None:
    agent = ReportAgent()
    assert agent.controller.account is not None
    agent.controller.account.require_job_revision()

    with pytest.raises(ValueError, match="no workspace.slug"):
        start_job_run(agent.controller, guest_request(agent, None), lambda: None)
    assert not agent.controller.job_runs
    assert not studio.called


@pytest.mark.asyncio
@pytest.mark.parametrize(("slug", "pushed"), [("guest-ws", True), (None, False)])
async def test_the_job_end_report_goes_to_the_workspace_of_the_job(
    studio: respx.Route, slug: str | None, pushed: bool
) -> None:
    lines: list[str] = []
    sink = log.add(lambda message: lines.append(str(message)), level="ERROR")
    agent = ReportAgent()
    assert agent.controller.account is not None
    agent.controller.account.require_job_revision()
    request = guest_request(agent, slug)

    async with reporting_job_end(agent.controller, request) as answered:
        answered(await agent.handle(request))
    await agent.settle()
    log.remove(sink)

    if pushed:
        assert targets(studio) == [(GUEST_EVENTS, "guest-ws", "guest-ws")]
    else:
        assert not studio.called
        assert any("no workspace.slug" in line for line in lines)


@pytest.mark.asyncio
async def test_a_chat_reply_streams_to_its_workspace(studio: respx.Route) -> None:
    reply = ChatReply(outbound_account(), "job-1", "u1", workspace="guest-ws")
    assert await reply.delta("hi")
    await reply.finish("hi there")

    assert targets(studio) == [(GUEST_URL, "guest-ws", "guest-ws")] * 2


@pytest.mark.asyncio
async def test_an_outbound_chat_reply_without_workspace_sends_nothing(
    studio: respx.Route,
) -> None:
    reply = ChatReply(outbound_account(), "job-1", "u1")
    with pytest.raises(ValueError, match="push_chat_delta"):
        await reply.delta("hi")
    with pytest.raises(ValueError, match="push_chat_message"):
        await reply.finish("hi")
    assert not studio.called


SNAPSHOT = RuleCheckpointSnapshot(
    hash="snapshot-1",
    checkpoint_url="https://studio.example.test/api/v1/rule-checkpoints/",
    version=1,
    checkpoint_token="token",
)


async def checkpoint(gate: RuleCheckpointGate) -> None:
    await gate.checkpoint(
        occurrence_id="occurrence-1",
        phase="before",
        job_id="job-1",
        case_id="case-1",
        step_id="step-1",
        context={},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("make", "workspace", "header"),
    [
        (outbound_account, "guest-ws", "guest-ws"),
        (http_account, None, "owner-ws"),
    ],
)
async def test_the_rule_checkpoint_names_the_workspace_of_the_job(
    mocker: MockerFixture, make: Any, workspace: str | None, header: str
) -> None:
    post = mocker.patch(
        "supervaizer.rule_controls._httpx_client.post",
        new=mocker.AsyncMock(side_effect=httpx.ConnectError("offline")),
    )
    gate = RuleCheckpointGate(
        make(), SNAPSHOT, agent_slug="agent-1", workspace=workspace
    )
    with pytest.raises(RuntimeError, match="request failed"):
        await checkpoint(gate)

    headers = post.await_args.kwargs["headers"]
    assert headers["workspace"] == header
    assert headers["X-Rule-Checkpoint-Token"] == "token"


@pytest.mark.asyncio
async def test_an_outbound_rule_checkpoint_without_workspace_sends_nothing(
    mocker: MockerFixture,
) -> None:
    post = mocker.patch("supervaizer.rule_controls._httpx_client.post")
    gate = RuleCheckpointGate(outbound_account(), SNAPSHOT, agent_slug="agent-1")
    with pytest.raises(ValueError, match=r"RuleCheckpointGate.checkpoint\("):
        await checkpoint(gate)
    post.assert_not_called()


def test_the_gate_reads_the_workspace_of_the_job_start() -> None:
    request = ActionRequest.model_validate(
        action_body()["params"]
        | {
            "job_id": "job-1",
            "workspace": {"id": "guest-id", "slug": "guest-ws"},
            "input": {"rule_snapshot": SNAPSHOT.model_dump(mode="json")},
        }
    )
    outbound = RuleCheckpointGate.from_job_start(outbound_account(), request)
    assert outbound.workspace == "guest-ws"
    http = RuleCheckpointGate.from_job_start(http_account(), request)
    assert http.workspace == "guest-ws"


@pytest.mark.asyncio
async def test_the_event_sink_stays_on_the_account_workspace(
    studio: respx.Route,
) -> None:
    sink = StudioEventSink(outbound_account())
    sink.publish("supervaizer.effect", {"agent_slug": "agent-1"})
    await until(lambda: studio.called)
    await sink.aclose()

    assert targets(studio) == [(OWNER_URL, "owner-ws", "owner-ws")]
    assert sink.failed_event_count == 0
