# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""No log line of the SDK prints a parameter value, a token or a key."""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.exceptions import RequestValidationError

from supervaizer import Parameter, ParametersSetup, Server
from supervaizer.common import configure_controller_logging, log
from supervaizer.contracts import ActionResult
from supervaizer.deploy.templates.debug_env import debug_environment_variables
from supervaizer.protocol.a2a.controller import dispatch_json_rpc

from .fake_controller import (
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    HandlerLog,
    action_body,
    build_controller,
    signed_token,
)

SECRET = "made-up-secret-9f3k2q"


@pytest.fixture(params=["text", "json"])
def sdk_log(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[io.StringIO]:
    """The log sink that ``Server.launch()`` installs, in both formats."""
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    if request.param == "json":
        monkeypatch.setenv("SUPERVAIZER_LOG_FORMAT", "json")
    stream = io.StringIO()
    sink = configure_controller_logging("DEBUG", sink=stream)
    try:
        yield stream
    finally:
        log.remove(sink)


def test_an_undeclared_parameter_logs_its_name_only(sdk_log: io.StringIO) -> None:
    setup = ParametersSetup.from_list([Parameter(name="KNOWN")])
    assert setup is not None

    try:
        setup.update_values_from_server([{"name": "OTHER_KEY", "value": SECRET}])
    except ValueError as error:
        log.exception("The update failed")
        text = str(error)
    else:
        pytest.fail("an undeclared parameter is refused")

    assert text == "Parameter 'OTHER_KEY' not found in definitions"
    assert "OTHER_KEY" in sdk_log.getvalue()
    assert SECRET not in sdk_log.getvalue()


@pytest.mark.asyncio
async def test_a_traceback_of_a_handler_holds_no_token(sdk_log: io.StringIO) -> None:
    controller = build_controller(HandlerLog())
    controller.workspace_authorization.audience = (
        f"supervaizer-server:{STUDIO_SERVER_PK}"
    )
    controller.agents[0].server_agent_id = STUDIO_AGENT_ID

    async def fails(request: Any) -> ActionResult:
        raise RuntimeError("handler failed")

    controller.register_action("workspace_binding.options", fails)
    body = action_body("workspace_binding.options")
    token = signed_token()

    # One source line: a traceback printed with its values would show ``token``.
    await dispatch_json_rpc(controller, body, workspace_authorization_token=token)

    assert (
        "handler failed" in sdk_log.getvalue() or "action handler" in sdk_log.getvalue()
    )
    assert token[:20] not in sdk_log.getvalue()


@pytest.mark.asyncio
async def test_a_refused_request_body_is_not_logged(
    server_fixture: Server, sdk_log: io.StringIO
) -> None:
    handler = server_fixture.app.exception_handlers[RequestValidationError]
    error = RequestValidationError([
        {
            "type": "dict_type",
            "loc": ("body", "parameters"),
            "msg": "Input should be a valid dictionary",
            "input": SECRET,
            "ctx": {"given": SECRET},
        }
    ])
    error.body = {"parameters": SECRET}

    response = await handler(None, error)

    assert "dict_type" in sdk_log.getvalue()
    assert "parameters" in sdk_log.getvalue()
    assert SECRET not in sdk_log.getvalue()
    # The caller sent the body: the answer is unchanged.
    assert json.loads(response.body)["body"] == {"parameters": SECRET}


@pytest.mark.parametrize("name", ["AGENT_TOKEN", "SUPERVAIZE_API_KEY"])
def test_the_debug_script_masks_tokens_and_keys(
    name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(name, SECRET)

    debug_environment_variables()

    printed = capsys.readouterr().out
    assert f"{name}: made" in printed
    assert SECRET not in printed
