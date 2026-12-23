# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``job_end_report="sdk"`` through ``Server`` and ``POST /a2a``."""

from __future__ import annotations

from uuid import uuid4

import pytest
import respx
from fastapi.testclient import TestClient

from supervaizer import Agent, Server
from supervaizer.account import Account
from supervaizer.contracts import (
    ActionRequest,
    ActionResult,
    build_agent_registration,
)
from supervaizer.workspace_authorization import WORKSPACE_AUTHORIZATION_HEADER

from .fake_controller import (
    AGENT_SLUG,
    API_URL,
    CREDENTIAL,
    ISSUER,
    PUBLIC_KEY_PEM,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    action_body,
    signed_token,
)
from .fake_studio import events_of, mock_events


def test_the_end_answered_over_http_is_pushed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    monkeypatch.setenv("SUPERVAIZER_DISABLE_HELLO_WORLD", "true")
    job_id = f"job-{uuid4()}"
    agent = Agent(
        name="Embedded Agent",
        version="1.0.0",
        description="Reports its end.",
        registration=build_agent_registration(
            agent_slug=AGENT_SLUG,
            display_name="Embedded Agent",
            a2ui_catalog_version="1",
            surfaces=["job.start"],
            actions=["job.start"],
            job_end_report="sdk",
        ),
    )
    agent.server_agent_id = STUDIO_AGENT_ID
    server = Server(
        agents=[agent],
        api_key="test-key",
        supervisor_account=Account(
            workspace_id="ws1", api_key=CREDENTIAL, api_url=API_URL
        ),
        workspace_authorization={
            "enabled": True,
            "issuer": ISSUER,
            "public_key_pem": PUBLIC_KEY_PEM,
            "audience": f"supervaizer-server:{STUDIO_SERVER_PK}",
        },
    )

    @server.action("job.start", agent_slug=AGENT_SLUG)
    def start(request: ActionRequest) -> ActionResult:
        return ActionResult.model_validate({
            "status": "ok",
            "job_state": {
                "job": {
                    "id": job_id,
                    "agent_slug": AGENT_SLUG,
                    "mission_id": request.mission_id,
                    "status": "completed",
                    "source": {"type": "fresh_start"},
                }
            },
        })

    body = action_body()
    body["params"]["job_id"] = job_id
    headers = {
        "X-API-Key": "test-key",
        WORKSPACE_AUTHORIZATION_HEADER: f"Bearer {signed_token('job.start')}",
    }

    with respx.mock(assert_all_called=False) as router:
        studio = mock_events(router)
        # Leaving the client context ends its event loop: push inside it.
        with TestClient(server.app) as client:
            response = client.post("/a2a", json=body, headers=headers)
            client.get("/.well-known/health")
            events = events_of(studio, "supervaizer.job.updated")

    assert response.json()["result"]["job_state"]["job"]["status"] == "completed"
    [job] = [event["details"]["job"] for event in events]
    assert job["status"] == "completed"
    assert job["information"]["finished_at"]
