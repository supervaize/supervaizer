# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The SDK adds no handler text to the log when a handler result is invalid."""

from __future__ import annotations

import io
from typing import Any

import pytest

from supervaizer.protocol.a2a.controller import (
    SUPERVAIZER_SURFACE_LOAD_METHOD,
    dispatch_json_rpc,
)

from .fake_controller import (
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    HandlerLog,
    action_body,
    build_controller,
    signed_token,
)
from .test_secret_log_lines import sdk_log

__all__ = ["sdk_log"]

MARKER = "made-up-step-title-5q8w"
NAME = "work.board"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["action", "surface"])
async def test_an_invalid_handler_result_logs_places_not_values(
    kind: str, sdk_log: io.StringIO
) -> None:
    controller = build_controller(HandlerLog())
    controller.workspace_authorization.audience = (
        f"supervaizer-server:{STUDIO_SERVER_PK}"
    )
    controller.agents[0].server_agent_id = STUDIO_AGENT_ID

    async def invalid(request: Any) -> Any:
        return {"surface": {"title": MARKER}, "status": MARKER}

    body = action_body(NAME)
    if kind == "action":
        controller.register_action(NAME, invalid)
        token = signed_token(NAME)
    else:
        controller.register_surface(NAME, invalid)
        token = signed_token(SUPERVAIZER_SURFACE_LOAD_METHOD, NAME)
        body["method"] = SUPERVAIZER_SURFACE_LOAD_METHOD
        del body["params"]["action"]

    response = await dispatch_json_rpc(
        controller, body, workspace_authorization_token=token
    )

    assert response.error is not None
    log_text = sdk_log.getvalue()
    assert f"{kind} handler failed" in log_text
    field = "status" if kind == "action" else "surface"
    if not log_text.startswith("{"):  # the JSON sink writes no traceback
        assert f"('{field}'" in log_text  # the path of the field
    assert MARKER not in log_text
