# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""No key or token of an SDK model reaches its text, so none reaches a traceback."""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import pytest
import respx

from supervaizer import Account, Parameter, Server
from supervaizer.channel.frames import RequestFrame
from supervaizer.common import configure_controller_logging, log
from supervaizer.contracts import ActionResult, RuleCheckpointSnapshot
from supervaizer.deploy.drivers.base import DeploymentPlan
from supervaizer.protocol.a2a.controller import dispatch_json_rpc

from .fake_controller import (
    CREDENTIAL,
    EVENTS_URL,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    HandlerLog,
    action_body,
    build_controller,
    signed_token,
)

SECRET = "made-up-9f3k"


def snapshot() -> RuleCheckpointSnapshot:
    return RuleCheckpointSnapshot(
        hash="h",
        checkpoint_url="https://studio.example.test/rules",
        version=1,
        checkpoint_token=SECRET,
    )


def frame() -> RequestFrame:
    return RequestFrame(
        type="request",
        id="req-1",
        deadline_ms=1000,
        workspace_authorization=SECRET,
        body={},
    )


def plan() -> DeploymentPlan:
    return DeploymentPlan(
        platform="cloud-run",
        service_name="svc",
        environment="test",
        region="r",
        target_image="img",
        target_secrets={"SUPERVAIZE_API_KEY": SECRET},
    )


def account() -> Account:
    return Account(
        workspace_id="ws1", api_key=SECRET, api_url="https://studio.example.test"
    )


def parameter() -> Parameter:
    return Parameter(name="K", value=SECRET, is_secret=True)


@pytest.mark.parametrize(
    ("build", "field"),
    [
        (account, "api_key"),
        (parameter, "value"),
        (snapshot, "checkpoint_token"),
        (frame, "workspace_authorization"),
        (plan, "target_secrets"),
    ],
    ids=lambda value: getattr(value, "__name__", value),
)
def test_the_text_of_a_model_holds_no_secret(build: Any, field: str) -> None:
    model = build()

    assert SECRET not in repr(model)
    assert SECRET not in str(model)
    assert SECRET in str(getattr(model, field))


def test_the_text_of_a_server_holds_no_key(server_fixture: Server) -> None:
    server_fixture.api_key = SECRET
    text = f"{server_fixture!r} {server_fixture!s}"

    assert SECRET not in text
    assert "private_key" not in text
    assert server_fixture.api_key == SECRET


@pytest.fixture
def sdk_log() -> Iterator[io.StringIO]:
    """The SDK's own log sink: it prints the variables of each traceback line."""
    stream = io.StringIO()
    sink = configure_controller_logging("INFO", sink=stream)
    try:
        yield stream
    finally:
        log.remove(sink)


@pytest.mark.asyncio
async def test_a_refusal_that_leaves_a_handler_logs_no_key(
    monkeypatch: pytest.MonkeyPatch, sdk_log: io.StringIO
) -> None:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    controller = build_controller(HandlerLog())
    controller.workspace_authorization.audience = (
        f"supervaizer-server:{STUDIO_SERVER_PK}"
    )
    controller.agents[0].server_agent_id = STUDIO_AGENT_ID

    async def handler(request: Any) -> ActionResult:
        await controller.account.push_job_update("job-7", revision=1, job={})
        return ActionResult(status="ok", message="done")

    controller.register_action("workspace_binding.options", handler)
    with respx.mock as router:
        router.post(EVENTS_URL).respond(409, json={"code": "job_final"})
        await dispatch_json_rpc(
            controller,
            action_body("workspace_binding.options"),
            workspace_authorization_token=signed_token(),
        )

    assert "JobFinalError" in sdk_log.getvalue()
    assert CREDENTIAL not in sdk_log.getvalue()
