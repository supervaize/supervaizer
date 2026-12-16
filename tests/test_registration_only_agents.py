# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Agents that declare only a v2 registration run with the /api router mounted."""

from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from supervaizer import Account, Agent, Server, build_agent_registration
from supervaizer.admin.routes import create_admin_routes
from supervaizer.job import Jobs
from supervaizer.protocol.a2a import create_agent_card

AGENT_NAME = "Registration Only Agent"
AGENT_SLUG = "registration-only-agent"
AGENT_API_PATH = f"/api/supervaizer/agents/{AGENT_SLUG}"


def _registration_only_agent() -> Agent:
    registration = build_agent_registration(
        agent_id=AGENT_SLUG,
        agent_slug=AGENT_SLUG,
        display_name=AGENT_NAME,
        agent_card_url=f"/.well-known/agents/{AGENT_SLUG}_agent.json",
        controller_url="/a2a",
        a2ui_catalog_version="registration-only-ui.1",
        surfaces=["job.start"],
        actions=["job.start"],
    )
    return Agent(
        name=AGENT_NAME,
        version="1.0.0",
        description="Agent with a registration contract.",
        registration=registration,
    )


def _assert_methods_job_routes_skipped(server: Server) -> None:
    paths = TestClient(server.app).get("/openapi.json").json()["paths"]
    assert f"{AGENT_API_PATH}/" in paths
    assert f"{AGENT_API_PATH}/parameters" in paths
    assert f"{AGENT_API_PATH}/jobs" not in paths
    assert f"{AGENT_API_PATH}/stop" not in paths
    assert f"{AGENT_API_PATH}/status" not in paths


def test_registration_only_agent_starts_in_local_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    monkeypatch.setenv("SUPERVAIZER_DISABLE_HELLO_WORLD", "true")

    server = Server(agents=[_registration_only_agent()], api_key="test-key")

    _assert_methods_job_routes_skipped(server)


def test_registration_only_agent_routes_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    monkeypatch.setenv("SUPERVAIZER_DISABLE_HELLO_WORLD", "true")
    server = Server(agents=[_registration_only_agent()], api_key="test-key")
    client = TestClient(server.app)
    headers = {"X-API-Key": "test-key"}

    listed = client.get("/api/supervaizer/agents", headers=headers)
    info = client.get(f"{AGENT_API_PATH}/", headers=headers)
    updated = client.post(f"{AGENT_API_PATH}/parameters", headers=headers, json={})

    assert [r.status_code for r in (listed, info, updated)] == [200, 200, 200]
    response_data = info.json()
    assert "name" in response_data
    assert response_data["name"] == AGENT_NAME


def test_workbench_start_rejects_registration_only_agent_without_creating_a_job() -> (
    None
):
    app = FastAPI()
    app.state.server = Mock(
        agents=[_registration_only_agent()], supervisor_account=None
    )
    with patch("supervaizer.admin.routes.StorageManager"):
        app.include_router(create_admin_routes(), prefix="/manage")

    response = TestClient(app).post(
        f"/manage/agents/{AGENT_SLUG}/workbench/start", json={}
    )

    assert response.status_code == 404
    assert Jobs().get_agent_jobs(AGENT_NAME) == {}


def test_registration_only_agent_starts_with_supervisor_account(
    monkeypatch: pytest.MonkeyPatch, account_fixture: Account
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "false")

    server = Server(
        agents=[_registration_only_agent()],
        supervisor_account=account_fixture,
        api_key="test-key",
    )

    assert server.supervisor_account is not None
    _assert_methods_job_routes_skipped(server)


def test_registration_only_agent_registration_sends_registration() -> None:
    info = _registration_only_agent().registration_info

    assert "registration" in info
    assert "methods" not in info
    assert "supervaizer_v2" not in info
    assert info["registration"]["agent"]["slug"] == AGENT_SLUG


def test_registration_only_agent_card_advertises_no_methods_job_routes() -> None:
    card = create_agent_card(_registration_only_agent(), "https://agent.example.com")

    assert card["tools"] == []
    examples = card["api_endpoints"][0]["examples"]
    assert [example["name"] for example in examples] == ["Get agent info"]
    assert card["contact_information"]["general"]["email"] == "support@supervaize.com"
    assert card["supervaizer"]["agent"]["slug"] == AGENT_SLUG


def test_agent_without_registration_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Agents must have registration= now that methods= is removed."""
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    monkeypatch.setenv("SUPERVAIZER_DISABLE_HELLO_WORLD", "true")

    with pytest.raises(
        TypeError, match="missing 1 required keyword-only argument: 'registration'"
    ):
        Agent(name="Bare Agent", version="1.0.0", description="No registration.")
