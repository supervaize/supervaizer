# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import asyncio
import base64
import json
import os
import threading
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock

import httpx
import jsonschema
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI
from fastapi.testclient import TestClient

from supervaizer import (
    AGENT_REFRESH_ACTION,
    AGENT_REFRESH_EFFECT,
    ActionMethod,
    ActionMethods,
    Agent,
    Server,
    build_agent_registration,
)
from supervaizer.access import API_KEYS
from supervaizer.contracts import (
    ActionRequest,
    ActionResult,
    Effect,
    SurfaceRequest,
    WorkspaceAuthorizationSettings,
)
from supervaizer.protocol.a2a import (
    create_agent_card,
    create_agents_list,
    create_health_data,
    model as a2a_model,
)
from supervaizer.protocol.a2a.controller import (
    JSON_RPC_ACTION_NOT_REGISTERED,
    JSON_RPC_INTERNAL_ERROR,
    JSON_RPC_INVALID_PARAMS,
    JSON_RPC_METHOD_NOT_FOUND,
    JSON_RPC_SURFACE_NOT_REGISTERED,
    JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED,
    SUPERVAIZER_ACTION_INVOKE_METHOD,
    SUPERVAIZER_SURFACE_LOAD_METHOD,
    dispatch_json_rpc,
    register_action_handler,
    register_surface_handler,
)
from supervaizer.protocol.a2a.events import (
    A2A_EFFECT_EVENT,
    subscribe_events,
    unsubscribe_events,
)
from supervaizer.protocol.a2a.model import _agent_health_status
from supervaizer.protocol.a2a.routes import create_routes
from supervaizer.workspace_authorization import WORKSPACE_AUTHORIZATION_HEADER


def _test_agent_refresh(request: ActionRequest) -> dict[str, object]:
    return {
        "status": "ok",
        "effects": [{"type": AGENT_REFRESH_EFFECT, "request_id": request.request_id}],
    }


def _a2a_write_headers(server: Server) -> dict[str, str]:
    return {"X-API-Key": server.api_key or ""}


def _a2a_workspace_headers(server: Server, token: str) -> dict[str, str]:
    return {
        **_a2a_write_headers(server),
        WORKSPACE_AUTHORIZATION_HEADER: f"Bearer {token}",
    }


def _authorized_a2a_headers(
    server: Server, *, agent_slug: str, scopes: list[str]
) -> dict[str, str]:
    key = _enable_workspace_authorization_eddsa(
        server,
        agent_slug=agent_slug,
        studio_agent_id=f"studio-{agent_slug}",
    )
    token = _workspace_authorization_eddsa_token(
        server,
        key,
        agent_slug=agent_slug,
        scopes=scopes,
    )
    return _a2a_workspace_headers(server, token)


def _iter_routes(routes: Iterable[Any]) -> Iterable[Any]:
    for route in routes:
        yield route
        original_router = getattr(route, "original_router", None)
        nested_routes = getattr(original_router, "routes", None)
        if nested_routes is not None:
            yield from _iter_routes(nested_routes)


def test_create_agent_card(agent_fixture: Agent) -> None:
    """Test the create_agent_card function."""
    base_url = "http://test.example.com"
    card = create_agent_card(agent_fixture, base_url)

    # Test that the required A2A fields are present
    assert "name" in card
    assert card["name"] == agent_fixture.name
    assert "description" in card
    assert "developer" in card
    assert "version" in card
    assert card["version"] == agent_fixture.version
    assert "version_info" in card
    assert "human_url" in card
    assert "contact_information" in card
    assert "api_endpoints" in card
    assert "tools" in card
    assert "authentication" in card

    # Test that the API endpoints are correctly structured
    assert isinstance(card["api_endpoints"], list)
    assert len(card["api_endpoints"]) > 0
    assert card["api_endpoints"][0]["type"] == "json"
    assert (
        card["api_endpoints"][0]["url"]
        == f"{base_url}/api/supervaizer{agent_fixture.path}"
    )
    assert card["authentication"]["type"] == "apiKey"
    assert card["authentication"]["name"] == "X-API-Key"

    # Test OpenAPI integration
    assert "openapi_url" in card["api_endpoints"][0]
    assert card["api_endpoints"][0]["openapi_url"] == f"{base_url}/openapi.json"
    assert "docs_url" in card["api_endpoints"][0]
    assert card["api_endpoints"][0]["docs_url"] == f"{base_url}/docs"

    # Registration-only agents expose no legacy method tools on the card.
    assert isinstance(card["tools"], list)
    assert len(card["tools"]) == 0

    # No release notes declared: the card claims no changelog.
    assert card["version_info"] == {"current": agent_fixture.version}


@pytest.mark.parametrize(
    ("developer", "author", "expected"),
    [("Developer", "Author", "Developer"), (None, "Author", "Author")],
)
def test_agent_card_developer_precedence(
    agent_fixture: Agent, developer: str | None, author: str, expected: str
) -> None:
    agent = agent_fixture.model_copy(update={"developer": developer, "author": author})

    card = create_agent_card(agent, "https://controller.example.com")

    assert card["developer"]["name"] == expected


def test_agent_card_support_contact(agent_fixture: Agent) -> None:
    card = create_agent_card(agent_fixture, "https://controller.example.com")

    assert card["contact_information"] == {
        "general": {"email": "support@supervaize.com"}
    }


def test_agent_card_api_endpoint_descriptions(agent_fixture: Agent) -> None:
    card = create_agent_card(agent_fixture, "http://test.example.com")
    endpoint = card["api_endpoints"][0]

    assert endpoint["description"] == f"RESTful API for {agent_fixture.name} agent"
    assert endpoint["examples"][0]["description"] == (
        "Retrieve information about the agent"
    )


def test_agent_card_changelog_url_uses_release_notes_url(agent_fixture: Agent) -> None:
    agent_fixture.release_notes_url = "https://example.com/releases/1.0.0"
    card = create_agent_card(agent_fixture, "http://test.example.com")
    assert card["version_info"]["changelog_url"] == agent_fixture.release_notes_url


def test_agent_card_urls_resolve_to_routes(server_fixture: Server) -> None:
    """Every URL the card advertises on this controller is a mounted route."""
    base_url = "http://test.example.com"
    card = create_agent_card(server_fixture.agents[0], base_url)
    endpoint = card["api_endpoints"][0]
    requests = [
        ("GET", card["human_url"]),
        ("GET", endpoint["url"]),
        ("GET", endpoint["openapi_url"]),
        ("GET", endpoint["docs_url"]),
        *(
            (example["request"]["method"], example["request"]["url"])
            for example in endpoint["examples"]
        ),
    ]
    client = TestClient(server_fixture.app)
    for method, url in requests:
        response = client.request(
            method,
            url.removeprefix(base_url),
            headers={"X-API-Key": "test-api-key"},
        )
        # POST examples carry no body, so validation (422) proves the route exists.
        expected = {200} if method == "GET" else {422}
        assert response.status_code in expected, f"{method} {url}"


def test_create_agent_card_includes_registration_under_supervaizer() -> None:
    agent = Agent(
        name="Agent Name",
        author="authorName",
        developer="Dev",
        version="1.0.0",
        description="description",
        registration={
            "agent": {
                "id": "agent_name",
                "slug": "agent-name",
                "display_name": "Agent Name",
            },
            "versions": {
                "a2ui_version": "v0.8",
                "a2ui_catalog_version": "test.0",
                "a2a_version": "0.2.6",
            },
            "a2a": {
                "agent_card_url": "/.well-known/agents/agent-name_agent.json",
                "controller_url": "/a2a",
            },
        },
    )

    card = create_agent_card(agent, "https://agent.example.com")

    assert card["supervaizer"]["supervaizer_contract_version"] == 2
    assert card["supervaizer"]["a2a"]["controller_url"] == "/a2a"
    assert "v2" not in card["supervaizer"]
    assert "supervaizer.v2" not in card["supervaizer"]


def test_create_agents_list(agent_fixture: Agent) -> None:
    """Test the create_agents_list function."""
    base_url = "http://test.example.com"
    author_only_agent = agent_fixture.model_copy(
        update={"name": "Author agent", "developer": None}
    )
    agents_list = create_agents_list([agent_fixture, author_only_agent], base_url)

    # Test that the required A2A fields are present
    assert "schema_version" in agents_list
    assert agents_list["schema_version"] == "a2a_2023_v1"
    assert "agents" in agents_list
    assert isinstance(agents_list["agents"], list)
    assert len(agents_list["agents"]) == 2

    # Test the agent entry
    agent_entry = agents_list["agents"][0]
    assert "name" in agent_entry
    assert agent_entry["name"] == agent_fixture.name
    assert "description" in agent_entry
    assert "developer" in agent_entry
    assert "version" in agent_entry
    assert "agent_card_url" in agent_entry
    assert (
        agent_entry["agent_card_url"]
        == f"{base_url}/.well-known/agents/{agent_fixture.slug}_agent.json"
    )
    assert agent_entry["developer"] == agent_fixture.developer
    assert agents_list["agents"][1]["developer"] == author_only_agent.author


@pytest.mark.parametrize(
    ("total_jobs", "failed_jobs", "in_progress_jobs", "expected"),
    [
        (0, 0, 0, "available"),
        (1, 1, 0, "unavailable"),
        (2, 1, 0, "available"),
        (3, 2, 0, "degraded"),
        (3, 3, 0, "unavailable"),
        (2, 0, 1, "busy"),
    ],
)
def test_agent_health_status(
    total_jobs: int,
    failed_jobs: int,
    in_progress_jobs: int,
    expected: str,
) -> None:
    assert (
        _agent_health_status(
            total_jobs=total_jobs,
            failed_jobs=failed_jobs,
            in_progress_jobs=in_progress_jobs,
        )
        == expected
    )


def test_health_counts_one_in_progress_job(
    agent_fixture: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = Mock()
    registry.get_agent_jobs.return_value = {
        "job": Mock(status=a2a_model.EntityStatus.IN_PROGRESS)
    }
    monkeypatch.setattr(a2a_model, "Jobs", lambda: registry)

    health = create_health_data([agent_fixture])

    assert health["agents"][agent_fixture.id]["statistics"]["in_progress_jobs"] == 1


def test_health_success_rate_for_one_failed_job(
    agent_fixture: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = Mock()
    registry.get_agent_jobs.return_value = {
        "job": Mock(status=a2a_model.EntityStatus.FAILED)
    }
    monkeypatch.setattr(a2a_model, "Jobs", lambda: registry)

    health = create_health_data([agent_fixture])

    assert health["agents"][agent_fixture.id]["statistics"]["success_rate"] == 0


def test_create_health_data(
    agent_fixture: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test the create_health_data function."""
    agent_fixture.server_agent_id = "studio-agent-1"
    idle_agent = agent_fixture.model_copy(
        update={"id": "idle-agent", "name": "idle-agent"}
    )
    jobs_registry = Mock()
    jobs_registry.get_agent_jobs.side_effect = {
        agent_fixture.name: {
            "completed-1": Mock(status=a2a_model.EntityStatus.COMPLETED),
            "completed-2": Mock(status=a2a_model.EntityStatus.COMPLETED),
            "failed": Mock(status=a2a_model.EntityStatus.FAILED),
            "in-progress-1": Mock(status=a2a_model.EntityStatus.IN_PROGRESS),
            "in-progress-2": Mock(status=a2a_model.EntityStatus.IN_PROGRESS),
            "in-progress-3": Mock(status=a2a_model.EntityStatus.IN_PROGRESS),
        },
        idle_agent.name: {},
    }.get
    monkeypatch.setattr(a2a_model, "Jobs", lambda: jobs_registry)

    health_data = create_health_data([agent_fixture, idle_agent])

    # Test that the required fields are present
    assert "schema_version" in health_data
    assert health_data["schema_version"] == "a2a_2023_v1"
    assert health_data["status"] == "operational"
    assert "timestamp" in health_data
    assert "agents" in health_data

    # Check that agent health information is included
    assert agent_fixture.id in health_data["agents"]
    agent_health = health_data["agents"][agent_fixture.id]

    # Check agent health fields
    assert "agent_id" in agent_health
    assert agent_health["agent_server_id"] == "studio-agent-1"
    assert agent_health["name"] == agent_fixture.name
    assert agent_health["status"] == "busy"
    assert agent_health["version"] == agent_fixture.version
    assert "statistics" in agent_health

    # Check statistics fields
    stats = agent_health["statistics"]
    assert stats == {
        "total_jobs": 6,
        "completed_jobs": 2,
        "failed_jobs": 1,
        "in_progress_jobs": 3,
        "success_rate": pytest.approx(100 / 3),
    }
    assert health_data["agents"][idle_agent.id]["status"] == "available"
    assert health_data["agents"][idle_agent.id]["statistics"] == {
        "total_jobs": 0,
        "completed_jobs": 0,
        "failed_jobs": 0,
        "in_progress_jobs": 0,
        "success_rate": 100,
    }


def test_a2a_route_endpoints(server_fixture: Server) -> None:
    """Test the A2A route endpoints."""
    # Create a FastAPI test client
    client = TestClient(server_fixture.app)

    # Test the agents.json endpoint
    response = client.get("/.well-known/agents.json")
    assert response.status_code == 200
    agents_list = response.json()

    # Verify the structure
    assert "agents" in agents_list
    assert isinstance(agents_list["agents"], list)
    assert len(agents_list["agents"]) == 1

    # Test the agent card endpoint
    agent = server_fixture.agents[0]
    relative_agent_card_url = f"/.well-known/agents/{agent.slug}_agent.json"
    assert agents_list["agents"][0]["agent_card_url"] == relative_agent_card_url
    response = client.get(relative_agent_card_url)
    assert response.status_code == 200
    agent_card = response.json()

    # Verify the structure
    assert "name" in agent_card
    assert agent_card["name"] == agent.name

    public_url = "https://controller.example"
    public_app = FastAPI()
    public_server = server_fixture.model_copy(update={"public_url": public_url})
    public_app.include_router(create_routes(public_server))
    public_client = TestClient(public_app)
    public_agents_response = public_client.get("/.well-known/agents.json")
    assert public_agents_response.status_code == 200
    public_agents_list = public_agents_response.json()
    assert public_agents_list["agents"][0]["agent_card_url"] == (
        f"{public_url}{relative_agent_card_url}"
    )
    public_card_response = public_client.get(relative_agent_card_url)
    assert public_card_response.status_code == 200
    public_card = public_card_response.json()
    assert public_card["api_endpoints"][0]["url"] == (
        f"{public_url}/api/supervaizer{agent.path}"
    )

    # Test 404 for non-existent agent
    response = client.get("/.well-known/agents/nonexistent_agent.json")
    assert response.status_code == 404


def test_a2a_controller_rejects_unknown_method(server_fixture: Server) -> None:
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={"jsonrpc": "2.0", "id": "rpc-1", "method": "missing.method"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "rpc-1"
    assert payload["error"]["code"] == JSON_RPC_METHOD_NOT_FOUND


def test_a2a_controller_rejects_unregistered_v2_action(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-2",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "rpc-2"
    assert payload["error"]["code"] == JSON_RPC_ACTION_NOT_REGISTERED
    assert payload["error"]["data"]["agent_slug"] == agent.slug
    assert payload["error"]["data"]["action"] == "job.start"


@pytest.mark.parametrize(
    ("method", "payload_key", "message"),
    [
        (
            SUPERVAIZER_ACTION_INVOKE_METHOD,
            "action",
            "Invalid Supervaizer v2 action request",
        ),
        (
            SUPERVAIZER_SURFACE_LOAD_METHOD,
            "surface",
            "Invalid Supervaizer v2 surface request",
        ),
    ],
)
def test_a2a_controller_rejects_mission_id_mismatch(
    server_fixture: Server, method: str, payload_key: str, message: str
) -> None:
    agent = server_fixture.agents[0]
    headers = _authorized_a2a_headers(
        server_fixture, agent_slug=agent.slug, scopes=[method, "job.start"]
    )
    if payload_key == "action":
        params = _v2_action_payload(action="job.start", agent_slug=agent.slug)
    else:
        params = _v2_surface_payload(surface="job.start", agent_slug=agent.slug)
    params["mission"] = {"id": "other-mission", "metadata": {}}
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-mission",
            "method": method,
            "params": params,
        },
    )

    assert response.status_code == 200
    error = response.json()["error"]
    assert error["code"] == JSON_RPC_INVALID_PARAMS
    assert error["message"] == message
    assert "does not match mission_id" in json.dumps(error["data"])


def test_a2a_controller_rejects_unregistered_v2_surface(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_SURFACE_LOAD_METHOD, "job.start"],
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-surface-1",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": _v2_surface_payload(surface="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "rpc-surface-1"
    assert payload["error"]["code"] == JSON_RPC_SURFACE_NOT_REGISTERED
    assert payload["error"]["data"]["agent_slug"] == agent.slug
    assert payload["error"]["data"]["surface"] == "job.start"


def test_a2a_events_requires_authentication(server_fixture: Server) -> None:
    client = TestClient(server_fixture.app)

    response = client.get("/a2a/events")

    assert response.status_code == 401


def test_a2a_discovery_and_health_remain_public(server_fixture: Server) -> None:
    client = TestClient(server_fixture.app)

    discovery_response = client.get("/.well-known/agents.json")
    health_response = client.get("/.well-known/health")

    assert discovery_response.status_code == 200
    assert health_response.status_code == 200


def test_a2a_controller_requires_authentication(server_fixture: Server) -> None:
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        json={"jsonrpc": "2.0", "id": "rpc-auth", "method": "missing.method"},
    )

    assert response.status_code == 401


def test_a2a_controller_requires_write_scope(server_fixture: Server) -> None:
    client = TestClient(server_fixture.app)
    API_KEYS["a2a-read-key"] = {"scope": "read"}
    try:
        response = client.post(
            "/a2a",
            headers={"X-API-Key": "a2a-read-key"},
            json={"jsonrpc": "2.0", "id": "rpc-read", "method": "missing.method"},
        )
    finally:
        API_KEYS.pop("a2a-read-key", None)

    assert response.status_code == 403


def test_a2a_events_remains_read_scoped(server_fixture: Server) -> None:
    route = next(
        route
        for route in _iter_routes(server_fixture.app.routes)
        if getattr(route, "path", None) == "/a2a/events"
    )
    dependency = route.dependant.dependencies[0].call
    closure_values = [
        cell.cell_contents for cell in getattr(dependency, "__closure__", None) or ()
    ]

    assert "read" in closure_values


def test_a2a_controller_dispatches_registered_v2_action(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )

    def start_job(request: ActionRequest) -> ActionResult:
        assert request.action == "job.start"
        assert request.mission_id == "mission-1"
        assert request.job_id == "job-123"
        assert request.case_id == "case-123"
        assert request.step_id == "step-123"
        return ActionResult(
            status="ok",
            effects=[Effect(type="job.created", job_id="job-123")],
            setup_plan={"agent_descriptor": {"campaign_template_id": "opaque-id"}},
        )

    register_action_handler(server_fixture, "job.start", start_job)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-3",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug)
            | {"job_id": "job-123", "case_id": "case-123", "step_id": "step-123"},
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "rpc-3"
    assert payload["result"]["status"] == "ok"
    assert payload["result"]["effects"] == [
        {"type": "job.created", "job_id": "job-123"}
    ]
    assert payload["result"]["setup_plan"] == {
        "agent_descriptor": {"campaign_template_id": "opaque-id"}
    }


def test_a2a_workspace_authorization_missing_token_blocks_action_handler(
    server_fixture: Server,
) -> None:
    agent_slug = server_fixture.agents[0].slug
    _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-missing",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent_slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_missing"


def test_a2a_workspace_authorization_not_configured_blocks_action_handler(
    server_fixture: Server,
) -> None:
    agent_slug = server_fixture.agents[0].slug
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-not-configured",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent_slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_not_configured"


def test_a2a_workspace_binding_options_action_bootstraps_without_token(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_eddsa(server_fixture)
    captured: dict[str, object] = {}

    def list_options(request: ActionRequest) -> ActionResult:
        captured["workspace_authorization"] = request.workspace_authorization
        return ActionResult(
            status="ok",
            effects=[
                Effect(
                    type="workspace_binding.options",
                    items=[{"value": "agent-workspace-1", "label": "Workspace 1"}],
                )
            ],
        )

    register_action_handler(server_fixture, "workspace_binding.options", list_options)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-binding-options",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(
                action="workspace_binding.options", agent_slug=agent.slug
            ),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert payload["result"]["status"] == "ok"
    assert payload["result"]["effects"][0]["items"] == [
        {"value": "agent-workspace-1", "label": "Workspace 1"}
    ]
    assert captured == {"workspace_authorization": None}


def test_a2a_workspace_binding_unknown_action_requires_token(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def delete_binding(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "workspace_binding.delete", delete_binding)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-binding-delete",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(
                action="workspace_binding.delete", agent_slug=agent.slug
            ),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_missing"


def test_a2a_workspace_binding_create_surface_bootstraps_without_token(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_eddsa(server_fixture)
    captured: dict[str, object] = {}

    def load_create_surface(request: SurfaceRequest) -> dict[str, object]:
        captured["workspace_authorization"] = request.workspace_authorization
        return {
            "surface": "workspace_binding.create",
            "document": {
                "type": "Form",
                "fields": [{"id": "display_name", "label": "Display name"}],
            },
        }

    register_surface_handler(
        server_fixture, "workspace_binding.create", load_create_surface
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-binding-create-surface",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": _v2_surface_payload(
                surface="workspace_binding.create", agent_slug=agent.slug
            ),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert payload["result"]["surface"] == "workspace_binding.create"
    assert captured == {"workspace_authorization": None}


@pytest.mark.parametrize("kind", ["action", "surface"])
def test_a2a_bootstrap_ignores_client_supplied_workspace_authorization(
    server_fixture: Server, mocker: Any, kind: str
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_eddsa(server_fixture)
    forged = {
        "grant_id": "forged-grant",
        "workspace_id": "forged-workspace",
        "agent_id": "forged-agent",
        "agent_slug": agent.slug,
        "server_id": server_fixture.server_id,
        "scopes": ["*"],
    }
    if kind == "action":
        name = "workspace_binding.options"
        method = SUPERVAIZER_ACTION_INVOKE_METHOD
        params = _v2_action_payload(action=name, agent_slug=agent.slug)
        handler = mocker.Mock(return_value=ActionResult(status="ok"))
        register_action_handler(server_fixture, name, handler)
    else:
        name = "workspace_binding.create"
        method = SUPERVAIZER_SURFACE_LOAD_METHOD
        params = _v2_surface_payload(surface=name, agent_slug=agent.slug)
        handler = mocker.Mock(
            return_value={"surface": name, "document": {"type": "Form"}}
        )
        register_surface_handler(server_fixture, name, handler)
    params["workspace_authorization"] = forged

    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-forged-auth",
            "method": method,
            "params": params,
        },
    )

    assert response.status_code == 200
    assert "result" in response.json()
    handler.assert_called_once()
    assert handler.call_args.args[0].workspace_authorization is None


@pytest.mark.parametrize(
    "token",
    ["A.e30.eA", "e30.A.eA", "e30.e30.A", "bm90LWpzb24.e30.eA"],
)
def test_a2a_rejects_malformed_token_parts_before_action(
    server_fixture: Server, mocker: Any, token: str
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_eddsa(server_fixture)
    handler = mocker.Mock(return_value=ActionResult(status="ok"))
    register_action_handler(server_fixture, "job.start", handler)

    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-malformed-token",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    error = response.json()["error"]
    assert error["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert error["data"]["code"] == "workspace_authorization_malformed"
    handler.assert_not_called()


def test_a2a_workspace_authorization_valid_token_reaches_action_handler(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    captured: dict[str, str] = {}

    def start_job(request: ActionRequest) -> ActionResult:
        assert request.workspace_authorization is not None
        captured["grant_id"] = request.workspace_authorization.grant_id
        captured["workspace_ref"] = (
            request.workspace_authorization.agent_workspace_ref or ""
        )
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-ok",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["result"]["status"] == "ok"
    assert captured == {"grant_id": "grant-1", "workspace_ref": "agent-workspace-1"}


def _encrypted_parameters(
    public_key: rsa.RSAPublicKey,
    *,
    workspace: str,
    agent: str,
    job: str,
    payload: object,
    key_size: int = 256,
) -> str:
    key = AESGCM.generate_key(bit_length=key_size)
    nonce = os.urandom(12)
    wrapped_key = public_key.encrypt(
        key,
        padding.OAEP(
            mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None
        ),
    )
    binding = json.dumps(
        [workspace, agent, job], ensure_ascii=True, separators=(",", ":")
    )
    ciphertext = AESGCM(key).encrypt(
        nonce, json.dumps(payload).encode(), binding.encode()
    )
    return base64.b64encode(wrapped_key + nonce + ciphertext).decode()


def _enable_encrypted_parameters(agent: Agent) -> None:
    agent.registration = build_agent_registration(
        agent_slug=agent.slug,
        display_name=agent.name,
        a2ui_catalog_version="job-ui.1",
        actions=["job.start"],
        encrypted_job_parameters=True,
    )


@pytest.mark.asyncio
async def test_a2a_job_parameters_are_isolated_across_workers(
    server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = server_fixture.agents[0]
    _enable_encrypted_parameters(agent)
    key = _enable_workspace_authorization_eddsa(server_fixture)
    monkeypatch.setenv("parameter1", "controller-default")
    all_started = asyncio.Event()
    workers: dict[str, str | None] = {}

    async def start(request: ActionRequest) -> ActionResult:
        assert request.job_id is not None
        job_id = request.job_id
        assert request.encrypted_agent_parameters is None
        assert "encrypted_agent_parameters" not in request.model_dump()
        assert "agent_parameters" not in request.model_dump()
        assert "fake-key" not in repr(request)
        assert "parameter1" not in request.input
        parameter = request.agent_parameters.get("parameter1")
        workers[job_id] = None
        if len(workers) == 3:
            all_started.set()
        await asyncio.wait_for(all_started.wait(), timeout=3)
        if parameter is not None:
            assert "fake-key" not in str(parameter)
            workers[job_id] = await asyncio.to_thread(parameter.get_secret_value)
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start)

    async def launch(workspace: str, job: str, value: str | None) -> dict[str, Any]:
        params = _v2_action_payload(action="job.start", agent_slug=agent.slug)
        params.update(workspace={"id": workspace}, job_id=job)
        if value is not None:
            params["encrypted_agent_parameters"] = _encrypted_parameters(
                server_fixture.public_key,
                workspace=workspace,
                agent=agent.slug,
                job=job,
                payload=[
                    {"name": "parameter1", "value": value, "is_environment": True}
                ],
            )
        token = _workspace_authorization_eddsa_token(
            server_fixture,
            key,
            agent_slug=agent.slug,
            workspace_id=workspace,
            scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        )
        response = await dispatch_json_rpc(
            server_fixture,
            {"method": SUPERVAIZER_ACTION_INVOKE_METHOD, "params": params},
            workspace_authorization_token=token,
        )
        assert response.result is not None
        return response.result

    responses = await asyncio.gather(
        launch("workspace-1", "job-1", "fake-key-1"),
        launch("équipe-2", "job-2", "fake-key-2"),
        launch("workspace-3", "job-3", None),
    )

    assert all(result["status"] == "ok" for result in responses)
    assert "fake-key" not in repr(responses)
    assert workers == {"job-1": "fake-key-1", "job-2": "fake-key-2", "job-3": None}
    assert os.getenv("parameter1") == "controller-default"
    assert agent.parameters_setup is not None
    assert agent.parameters_setup.value("parameter1") == "value1"


@pytest.mark.parametrize(
    ("scenario", "action", "job_id"),
    [
        ("malformed_base64", "job.start", "job-1"),
        ("tampered", "job.start", "job-1"),
        ("workspace", "job.start", "job-1"),
        ("agent", "job.start", "job-1"),
        ("job", "job.start", "job-2"),
        ("job", "job.start", None),
        ("action", "workspace_binding.options", "job-1"),
        ("action", "job.sync", "job-1"),
        ("old_registration", "job.start", "job-1"),
        ("no_parameter_setup", "job.start", "job-1"),
        ("undeclared", "job.start", "job-1"),
        ("duplicate", "job.start", "job-1"),
        ("invalid_value", "job.start", "job-1"),
        ("invalid_row", "job.start", "job-1"),
        ("invalid_rows", "job.start", "job-1"),
        ("short_aes_key", "job.start", "job-1"),
    ],
)
def test_a2a_rejects_invalid_job_parameter_envelopes(
    server_fixture: Server,
    mocker: Any,
    scenario: str,
    action: str,
    job_id: str | None,
) -> None:
    agent = server_fixture.agents[0]
    if scenario != "old_registration":
        _enable_encrypted_parameters(agent)
    if scenario == "no_parameter_setup":
        agent.parameters_setup = None
    handler = mocker.Mock(return_value=ActionResult(status="ok"))
    register_action_handler(server_fixture, action, handler)
    parameters = [{"name": "parameter1", "value": "fake-key-value"}]
    payload = {
        "undeclared": [{"name": "other-parameter", "value": "fake-key-value"}],
        "invalid_value": [{"name": "parameter1", "value": 1024}],
        "duplicate": parameters * 2,
        "invalid_row": ["fake-key-value"],
        "invalid_rows": {"parameter1": "fake-key-value"},
    }.get(scenario, parameters)
    envelope = _encrypted_parameters(
        server_fixture.public_key,
        workspace="other-workspace" if scenario == "workspace" else "workspace-1",
        agent="other-agent" if scenario == "agent" else agent.slug,
        job="job-1",
        payload=payload,
        key_size=128 if scenario == "short_aes_key" else 256,
    )
    if scenario == "tampered":
        decoded = bytearray(base64.b64decode(envelope))
        decoded[-1] ^= 1
        envelope = base64.b64encode(decoded).decode()
    elif scenario == "malformed_base64":
        envelope = "!" + envelope
    params = _v2_action_payload(action=action, agent_slug=agent.slug)
    params.update(job_id=job_id, encrypted_agent_parameters=envelope)

    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_authorized_a2a_headers(
            server_fixture,
            agent_slug=agent.slug,
            scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, action],
        ),
        json={"method": SUPERVAIZER_ACTION_INVOKE_METHOD, "params": params},
    )

    assert response.status_code == 200
    assert response.json()["error"] == {
        "code": JSON_RPC_INVALID_PARAMS,
        "message": "Could not validate encrypted job parameters",
        "data": {"code": "invalid_encrypted_agent_parameters"},
    }
    assert envelope not in response.text
    assert "fake-key-value" not in response.text
    handler.assert_not_called()


@pytest.mark.parametrize(
    ("method", "field", "value"),
    [
        (
            SUPERVAIZER_ACTION_INVOKE_METHOD,
            "agent_parameters",
            {"parameter1": "fake-credential"},
        ),
        (
            SUPERVAIZER_ACTION_INVOKE_METHOD,
            "_agent_parameters",
            {"parameter1": "fake-credential"},
        ),
        (
            SUPERVAIZER_ACTION_INVOKE_METHOD,
            "encrypted_agent_parameters",
            ["fake-credential"],
        ),
        (
            SUPERVAIZER_SURFACE_LOAD_METHOD,
            "encrypted_agent_parameters",
            "fake-credential",
        ),
        ("unknown.method", "encrypted_agent_parameters", "fake-credential"),
    ],
)
def test_a2a_parameter_errors_do_not_echo_request_values(
    server_fixture: Server, method: str, field: str, value: object
) -> None:
    params = _v2_action_payload(
        action="job.start", agent_slug=server_fixture.agents[0].slug
    )
    params[field] = value

    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={"method": method, "params": params},
    )

    assert response.status_code == 200
    assert response.json()["error"]["code"] == JSON_RPC_INVALID_PARAMS
    assert "fake-credential" not in response.text


def test_a2a_workspace_authorization_rejects_untrusted_signature(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        ed25519.Ed25519PrivateKey.generate(),
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-untrusted-signature",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert (
        response.json()["error"]["data"]["code"]
        == "workspace_authorization_bad_signature"
    )
    assert called is False


def test_a2a_workspace_authorization_uses_studio_server_audience(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    server_fixture.workspace_authorization = (
        server_fixture.workspace_authorization.model_copy(
            update={"audience": "supervaizer-server:studio-server-1"}
        )
    )
    captured: dict[str, str] = {}

    def start_job(request: ActionRequest) -> ActionResult:
        assert request.workspace_authorization is not None
        captured["server_id"] = request.workspace_authorization.server_id
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        claim_overrides={
            "aud": "supervaizer-server:studio-server-1",
            "server_id": "studio-server-1",
        },
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-studio-server",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["result"]["status"] == "ok"
    assert captured == {"server_id": "studio-server-1"}


def test_a2a_workspace_authorization_uses_studio_agent_id(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    captured: dict[str, str] = {}

    def start_job(request: ActionRequest) -> ActionResult:
        assert request.workspace_authorization is not None
        captured["agent_id"] = request.workspace_authorization.agent_id
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        claim_overrides={"agent_id": "studio-agent-1"},
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-studio-agent",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["result"]["status"] == "ok"
    assert captured == {"agent_id": "studio-agent-1"}


def test_a2a_workspace_authorization_requires_studio_agent_id(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture, studio_agent_id=None)

    def start_job(_request: ActionRequest) -> ActionResult:
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-missing-studio-agent",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert (
        payload["error"]["data"]["code"]
        == "workspace_authorization_agent_not_registered"
    )


def test_a2a_workspace_authorization_valid_eddsa_token_reaches_action_handler(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    captured: dict[str, str] = {}

    def start_job(request: ActionRequest) -> ActionResult:
        assert request.workspace_authorization is not None
        captured["field_name_stays_exact"] = "workspace_authorization"
        captured["grant_id"] = request.workspace_authorization.grant_id
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-eddsa-ok",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["result"]["status"] == "ok"
    assert captured == {
        "field_name_stays_exact": "workspace_authorization",
        "grant_id": "grant-1",
    }


def test_a2a_workspace_authorization_eddsa_jwks_token_reaches_action_handler(
    server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    key = ed25519.Ed25519PrivateKey.generate()
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        jwks_url="https://studio.example.test/.well-known/jwks.json",
        leeway_seconds=0,
    )
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        kid="workspace-grant-key-1",
    )
    jwks_fetch_count = 0

    def get_jwks(_url: str, timeout: int) -> _JwksResponse:
        nonlocal jwks_fetch_count
        assert timeout == 5
        jwks_fetch_count += 1
        return _JwksResponse({
            "keys": [
                _ed25519_jwk(
                    key.public_key(),
                    kid="workspace-grant-key-1",
                )
            ]
        })

    monkeypatch.setattr(
        "supervaizer.workspace_authorization.httpx.get",
        get_jwks,
    )
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-eddsa-jwks-ok",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["result"]["status"] == "ok"
    assert called is True

    called = False
    second_response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-eddsa-jwks-cached",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert second_response.status_code == 200
    assert second_response.json()["result"]["status"] == "ok"
    assert called is True
    assert jwks_fetch_count == 1


@pytest.mark.asyncio
async def test_a2a_workspace_authorization_jwks_load_runs_off_event_loop(
    server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    key = ed25519.Ed25519PrivateKey.generate()
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        jwks_url="https://studio.example.test/.well-known/offloaded-jwks.json",
        leeway_seconds=0,
    )
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        kid="workspace-grant-key-offloaded",
    )
    event_loop_thread = threading.get_ident()
    fetch_threads: list[int] = []

    def get_jwks(_url: str, timeout: int) -> _JwksResponse:
        assert timeout == 5
        fetch_threads.append(threading.get_ident())
        return _JwksResponse({
            "keys": [
                _ed25519_jwk(
                    key.public_key(),
                    kid="workspace-grant-key-offloaded",
                )
            ]
        })

    monkeypatch.setattr("supervaizer.workspace_authorization.httpx.get", get_jwks)
    register_action_handler(
        server_fixture, "job.start", lambda _request: ActionResult(status="ok")
    )

    response = await dispatch_json_rpc(
        server_fixture,
        {
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-eddsa-jwks-offloaded",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
        workspace_authorization_token=token,
    )

    assert response.error is None
    assert response.result is not None
    assert response.result["status"] == "ok"
    assert fetch_threads
    assert event_loop_thread not in fetch_threads


def test_a2a_workspace_authorization_wrong_alg_fails_before_handler(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        header_overrides={"alg": "HS256"},
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-wrong-alg",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_unsupported_alg"


@pytest.mark.parametrize("header", [[], "not-an-object", None])
def test_a2a_workspace_authorization_non_object_header_fails_before_handler(
    server_fixture: Server,
    header: object,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _sign_eddsa_jwt_parts(
        key,
        header=header,
        claims={
            "iss": "https://studio.example.test",
            "aud": f"supervaizer-server:{server_fixture.server_id}",
            "sub": "workspace-agent-grant:grant-1",
            "grant_id": "grant-1",
            "workspace_id": "workspace-1",
            "workspace_slug": "workspace",
            "agent_id": agent.server_agent_id or agent.id,
            "agent_slug": agent.slug,
            "server_id": server_fixture.server_id,
            "scopes": [SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
        },
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-non-object-header",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_malformed"


def test_a2a_workspace_authorization_malformed_pem_fails_before_handler(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        public_key_pem="not a pem public key",
        leeway_seconds=0,
    )
    key = ed25519.Ed25519PrivateKey.generate()
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-malformed-pem",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_invalid_key"


def test_a2a_workspace_authorization_rsa_public_key_fails_before_handler(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_with_rsa_public_key(server_fixture)
    ed25519_key = ed25519.Ed25519PrivateKey.generate()
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        ed25519_key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-rsa-public-key",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_invalid_key"


@pytest.mark.parametrize(
    "jwk",
    [
        {
            "kty": "OKP",
            "crv": "Ed25519",
            "kid": "workspace-grant-key-invalid",
            "x": "!!!!",
        },
        {
            "kty": "OKP",
            "crv": "Ed25519",
            "kid": "workspace-grant-key-invalid",
            "x": "dG9vLXNob3J0",
        },
        {
            "kty": "OKP",
            "crv": "X25519",
            "kid": "workspace-grant-key-invalid",
            "x": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        },
    ],
)
def test_a2a_workspace_authorization_malformed_jwks_key_fails_before_handler(
    server_fixture: Server,
    monkeypatch: pytest.MonkeyPatch,
    jwk: dict[str, object],
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    key = ed25519.Ed25519PrivateKey.generate()
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        jwks_url="https://studio.example.test/.well-known/invalid-jwks.json",
        leeway_seconds=0,
    )
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        kid="workspace-grant-key-invalid",
    )
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    def get_jwks(_url: str, timeout: int) -> _JwksResponse:
        assert timeout == 5
        return _JwksResponse({"keys": [jwk]})

    monkeypatch.setattr("supervaizer.workspace_authorization.httpx.get", get_jwks)
    register_action_handler(server_fixture, "job.start", start_job)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-malformed-jwks-key",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_invalid_jwk"


@pytest.mark.parametrize("key_entry", [None, "not-a-key", []])
def test_a2a_workspace_authorization_non_object_jwks_key_fails_before_handler(
    server_fixture: Server,
    monkeypatch: pytest.MonkeyPatch,
    key_entry: object,
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    key = ed25519.Ed25519PrivateKey.generate()
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        jwks_url="https://studio.example.test/.well-known/non-object-jwks.json",
        leeway_seconds=0,
    )
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        kid="workspace-grant-key-non-object",
    )
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    def get_jwks(_url: str, timeout: int) -> _JwksResponse:
        assert timeout == 5
        return _JwksResponse({"keys": [key_entry]})

    monkeypatch.setattr("supervaizer.workspace_authorization.httpx.get", get_jwks)
    register_action_handler(server_fixture, "job.start", start_job)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-non-object-jwks-key",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_invalid_jwks"


def test_a2a_workspace_authorization_missing_scope_blocks_surface_handler(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def load_surface(_request: SurfaceRequest) -> dict[str, object]:
        nonlocal called
        called = True
        return {"surface": "job.start", "document": {"type": "Form"}}

    register_surface_handler(server_fixture, "job.start", load_surface)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_SURFACE_LOAD_METHOD],
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-scope",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": _v2_surface_payload(surface="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == "workspace_authorization_missing_scope"


@pytest.mark.parametrize(
    ("token_overrides", "token_value", "expected_code"),
    [
        ({"exp": 1, "iat": 1}, None, "workspace_authorization_expired"),
        (
            {"aud": "supervaizer-server:another-server"},
            None,
            "workspace_authorization_wrong_audience",
        ),
        (
            {"server_id": "another-server"},
            None,
            "workspace_authorization_wrong_server",
        ),
        (
            {"agent_slug": "another-agent"},
            None,
            "workspace_authorization_wrong_agent",
        ),
        (
            {"agent_id": "another-agent-id"},
            None,
            "workspace_authorization_wrong_agent",
        ),
        (None, "not-a-jwt", "workspace_authorization_malformed"),
    ],
)
def test_a2a_workspace_authorization_failures_block_action_handler(
    server_fixture: Server,
    token_overrides: dict[str, object] | None,
    token_value: str | None,
    expected_code: str,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = token_value or _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        claim_overrides=token_overrides,
    )
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": f"rpc-workspace-auth-{expected_code}",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    payload = response.json()
    assert response.status_code == 200
    assert called is False
    assert payload["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert payload["error"]["data"]["code"] == expected_code


def test_a2a_controller_serializes_v2_action_replay_safety(
    server_fixture: Server,
) -> None:
    agent_slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent_slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.sync"],
    )

    def sync_job(_request: ActionRequest) -> dict[str, object]:
        return {
            "status": "ok",
            "replay_safety": {
                "dedupe_keys": ["job-123", "rev-1"],
                "convergent": True,
                "strictly_idempotent_response": False,
            },
        }

    register_action_handler(server_fixture, "job.sync", sync_job)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-replay-safety-1",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.sync", agent_slug=agent_slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["result"]["replay_safety"] == {
        "dedupe_keys": ["job-123", "rev-1"],
        "stable_external_ids_required": True,
        "strictly_idempotent_response": False,
        "convergent": True,
    }


def test_a2a_controller_action_errors_do_not_leak_exception_details(
    server_fixture: Server,
) -> None:
    agent_slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent_slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )

    def start_job(_request: ActionRequest) -> ActionResult:
        raise RuntimeError("database password secret-value leaked")

    register_action_handler(server_fixture, "job.start", start_job)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-error-1",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent_slug),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "rpc-error-1"
    assert payload["error"]["code"] == JSON_RPC_INTERNAL_ERROR
    assert payload["error"]["data"] == {
        "agent_slug": agent_slug,
        "action": "job.start",
    }
    assert "secret-value" not in response.text


def test_a2a_surface_handler_failure_returns_safe_json_rpc_error(
    server_fixture: Server,
) -> None:
    agent_slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent_slug,
        scopes=[SUPERVAIZER_SURFACE_LOAD_METHOD, "job.start"],
    )

    def fail_surface(_request: SurfaceRequest) -> dict[str, object]:
        raise RuntimeError("secret-value")

    register_surface_handler(server_fixture, "job.start", fail_surface)
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-surface-failure",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": _v2_surface_payload(surface="job.start", agent_slug=agent_slug),
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "jsonrpc": "2.0",
        "id": "rpc-surface-failure",
        "error": {
            "code": JSON_RPC_INTERNAL_ERROR,
            "message": "Surface handler failed",
            "data": {"agent_slug": agent_slug, "surface": "job.start"},
        },
    }
    assert "secret-value" not in response.text


def test_a2a_controller_publishes_v2_action_effects(
    server_fixture: Server,
) -> None:
    agent_slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent_slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    queue = subscribe_events(server_fixture)

    def start_job(_request: ActionRequest) -> ActionResult:
        return ActionResult(
            status="ok",
            effects=[
                Effect(
                    type="job.started",
                    job_id="job-123",
                    data={"started_at": datetime(2026, 11, 25, 10, 30, tzinfo=UTC)},
                )
            ],
        )

    try:
        register_action_handler(server_fixture, "job.start", start_job)
        client = TestClient(server_fixture.app)

        response = client.post(
            "/a2a",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": "rpc-event-1",
                "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
                "params": _v2_action_payload(action="job.start", agent_slug=agent_slug),
            },
        )

        assert response.status_code == 200
        event = queue.get_nowait()
        assert event["event"] == A2A_EFFECT_EVENT
        assert event["data"] == {
            "agent_slug": agent_slug,
            "action": "job.start",
            "request_id": "request-1",
            "effects": [
                {
                    "type": "job.started",
                    "job_id": "job-123",
                    "data": {"started_at": "2026-11-25T10:30:00Z"},
                }
            ],
        }
    finally:
        unsubscribe_events(server_fixture, queue)


def test_a2a_controller_dispatches_registered_v2_surface(
    server_fixture: Server,
) -> None:
    agent_slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent_slug,
        scopes=[SUPERVAIZER_SURFACE_LOAD_METHOD, "job.start"],
    )

    def load_job_start(request: SurfaceRequest) -> dict[str, object]:
        assert request.surface == "job.start"
        return {
            "surface": "job.start",
            "a2ui_version": "v0.8",
            "document": {"type": "Form", "fields": []},
        }

    register_surface_handler(server_fixture, "job.start", load_job_start)
    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-surface-2",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": _v2_surface_payload(surface="job.start", agent_slug=agent_slug),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "rpc-surface-2"
    assert payload["result"] == {
        "surface": "job.start",
        "a2ui_version": "v0.8",
        "a2ui_catalog_version": None,
        "document": {"type": "Form", "fields": []},
    }


def test_server_v2_action_decorator_registers_handler(server_fixture: Server) -> None:
    agent_slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent_slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start.preview"],
    )

    @server_fixture.action("job.start.preview")
    def preview_job_start(request: ActionRequest) -> dict[str, object]:
        assert request.action == "job.start.preview"
        return {"status": "ok", "effects": [{"type": "job.start.previewed"}]}

    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-4",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(
                action="job.start.preview", agent_slug=agent_slug
            ),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "rpc-4"
    assert payload["result"] == {
        "status": "ok",
        "effects": [{"type": "job.start.previewed"}],
    }


def test_server_registers_agent_v2_method_handlers() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    agent = Agent(
        name="Agent Name",
        version="1.0.0",
        registration=build_agent_registration(
            agent_id="agent-name",
            agent_slug="agent-name",
            display_name="Agent Name",
            agent_card_url="/.well-known/agents/agent-name_agent.json",
            controller_url="/a2a",
            a2ui_catalog_version="test.0",
        ),
        action_methods=ActionMethods(
            refresh=ActionMethod(method="tests.test_a2a._test_agent_refresh")
        ),
    )
    server = Server(
        agents=[agent],
        private_key=private_key,
        api_key="test-api-key",
        admin_interface=False,
    )
    headers = _authorized_a2a_headers(
        server,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, AGENT_REFRESH_ACTION],
    )
    client = TestClient(server.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-agent-refresh",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(
                action=AGENT_REFRESH_ACTION,
                agent_slug=agent.slug,
            ),
        },
    )

    assert response.status_code == 200
    assert response.json()["result"] == {
        "status": "ok",
        "effects": [{"type": AGENT_REFRESH_EFFECT, "request_id": "request-1"}],
    }


def test_server_v2_surface_decorator_registers_handler(server_fixture: Server) -> None:
    agent_slug = server_fixture.agents[0].slug
    headers = _authorized_a2a_headers(
        server_fixture,
        agent_slug=agent_slug,
        scopes=[SUPERVAIZER_SURFACE_LOAD_METHOD, "job.start"],
    )

    @server_fixture.surface("job.start")
    def load_job_start(request: SurfaceRequest) -> dict[str, object]:
        assert request.surface == "job.start"
        return {
            "surface": "job.start",
            "document": {"type": "Form", "submit": {"action": "job.start"}},
        }

    client = TestClient(server_fixture.app)

    response = client.post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "rpc-surface-3",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": _v2_surface_payload(surface="job.start", agent_slug=agent_slug),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "rpc-surface-3"
    assert payload["result"]["surface"] == "job.start"
    assert payload["result"]["document"]["submit"] == {"action": "job.start"}


def test_v2_action_handlers_are_scoped_by_agent_slug(server_fixture: Server) -> None:
    first_slug = server_fixture.agents[0].slug
    registration = build_agent_registration(
        agent_slug="second-agent",
        display_name="Second Agent",
        a2ui_catalog_version="test-1.0.0",
    ).model_dump(mode="json")
    second_agent = Agent(
        name="Second Agent",
        author="authorName",
        developer="Dev",
        version="1.0.0",
        description="description",
        registration=registration,
    )
    server_fixture.agents.append(second_agent)
    key = _enable_workspace_authorization_eddsa(
        server_fixture,
        agent_slug=first_slug,
        studio_agent_id=f"studio-{first_slug}",
    )
    second_agent.server_agent_id = f"studio-{second_agent.slug}"
    first_token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=first_slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    second_token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=second_agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )

    register_action_handler(
        server_fixture,
        "job.start",
        lambda _request: {"status": "ok", "effects": [{"type": "first-agent"}]},
        agent_slug=first_slug,
    )
    register_action_handler(
        server_fixture,
        "job.start",
        lambda _request: {"status": "ok", "effects": [{"type": "second-agent"}]},
        agent_slug=second_agent.slug,
    )
    client = TestClient(server_fixture.app)

    first_response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, first_token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-5",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=first_slug),
        },
    )
    second_response = client.post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, second_token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-6",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(
                action="job.start", agent_slug=second_agent.slug
            ),
        },
    )

    assert first_response.json()["result"]["effects"] == [{"type": "first-agent"}]
    assert second_response.json()["result"]["effects"] == [{"type": "second-agent"}]


def test_v2_action_registration_requires_agent_slug_for_multi_agent_server(
    server_fixture: Server,
) -> None:
    registration = build_agent_registration(
        agent_slug="second-agent",
        display_name="Second Agent",
        a2ui_catalog_version="test-1.0.0",
    ).model_dump(mode="json")
    server_fixture.agents.append(
        Agent(
            name="Second Agent",
            author="authorName",
            developer="Dev",
            version="1.0.0",
            description="description",
            registration=registration,
        )
    )

    with pytest.raises(ValueError, match="agent_slug is required"):
        server_fixture.register_action(
            "job.start",
            lambda _request: ActionResult(status="ok"),
        )


def _v2_action_payload(
    action: str, agent_slug: str = "agent-interviewer"
) -> dict[str, object]:
    return {
        "request_id": "request-1",
        "actor": {"user_id": "user-1"},
        "workspace": {"id": "workspace-1", "slug": "workspace"},
        "mission_id": "mission-1",
        "agent_slug": agent_slug,
        "surface": "job.start",
        "action": action,
        "input": {"campaign_id": "campaign-1"},
        "draft_session_id": "draft-1",
    }


def _v2_surface_payload(
    surface: str, agent_slug: str = "agent-interviewer"
) -> dict[str, object]:
    return {
        "request_id": "request-1",
        "actor": {"user_id": "user-1"},
        "workspace": {"id": "workspace-1", "slug": "workspace"},
        "mission_id": "mission-1",
        "agent_slug": agent_slug,
        "surface": surface,
        "input": {"campaign_id": "campaign-1"},
        "draft_session_id": "draft-1",
    }


def _enable_workspace_authorization_with_rsa_public_key(
    server: Server,
) -> rsa.RSAPrivateKey:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key_pem = (
        key
        .public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    server.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        public_key_pem=public_key_pem,
        leeway_seconds=0,
    )
    return key


def _enable_workspace_authorization_eddsa(
    server: Server,
    *,
    studio_agent_id: str | None = "studio-agent-1",
    agent_slug: str | None = None,
) -> ed25519.Ed25519PrivateKey:
    key = ed25519.Ed25519PrivateKey.generate()
    public_key_pem = (
        key
        .public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    server.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        public_key_pem=public_key_pem,
        leeway_seconds=0,
    )
    if studio_agent_id:
        agent = (
            next(item for item in server.agents if item.slug == agent_slug)
            if agent_slug
            else server.agents[0]
        )
        agent.server_agent_id = studio_agent_id
    return key


def _workspace_authorization_eddsa_token(
    server: Server,
    key: ed25519.Ed25519PrivateKey,
    *,
    agent_slug: str,
    scopes: list[str],
    workspace_id: str = "workspace-1",
    workspace_slug: str = "workspace",
    expires_in: int = 300,
    kid: str | None = None,
    header_overrides: dict[str, object] | None = None,
    claim_overrides: dict[str, object] | None = None,
) -> str:
    agent = next(agent for agent in server.agents if agent.slug == agent_slug)
    now = int(time.time())
    claims = {
        "iss": "https://studio.example.test",
        "aud": f"supervaizer-server:{server.server_id}",
        "sub": "workspace-agent-grant:grant-1",
        "grant_id": "grant-1",
        "workspace_id": workspace_id,
        "workspace_slug": workspace_slug,
        "agent_id": agent.server_agent_id or agent.id,
        "agent_slug": agent.slug,
        "server_id": server.server_id,
        "scopes": scopes,
        "agent_workspace_ref": "agent-workspace-1",
        "iat": now,
        "exp": now + expires_in,
        "jti": "token-1",
    }
    header: dict[str, object] = {"alg": "EdDSA", "typ": "JWT"}
    if kid:
        header["kid"] = kid
    if header_overrides:
        header.update(header_overrides)
    if claim_overrides:
        claims.update(claim_overrides)
    return _sign_eddsa_jwt(key, header, claims)


def _sign_eddsa_jwt(
    key: ed25519.Ed25519PrivateKey,
    header: dict[str, object],
    claims: dict[str, object],
) -> str:
    encoded_header = _base64url_json(header)
    encoded_claims = _base64url_json(claims)
    signing_input = f"{encoded_header}.{encoded_claims}".encode("ascii")
    signature = key.sign(signing_input)
    return f"{encoded_header}.{encoded_claims}.{_base64url(signature)}"


def _sign_eddsa_jwt_parts(
    key: ed25519.Ed25519PrivateKey,
    *,
    header: object,
    claims: object,
) -> str:
    encoded_header = _base64url_json_value(header)
    encoded_claims = _base64url_json_value(claims)
    signing_input = f"{encoded_header}.{encoded_claims}".encode("ascii")
    signature = key.sign(signing_input)
    return f"{encoded_header}.{encoded_claims}.{_base64url(signature)}"


def _ed25519_jwk(
    public_key: ed25519.Ed25519PublicKey, *, kid: str
) -> dict[str, object]:
    public_bytes = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return {
        "kty": "OKP",
        "crv": "Ed25519",
        "kid": kid,
        "alg": "EdDSA",
        "use": "sig",
        "x": _base64url(public_bytes),
    }


class _JwksResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return self._payload


def _base64url_json(value: dict[str, object]) -> str:
    return _base64url_json_value(value)


def _base64url_json_value(value: object) -> str:
    return _base64url(json.dumps(value, separators=(",", ":")).encode("utf-8"))


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def test_a2a_schema_conformance(agent_fixture: Agent) -> None:
    """Test that the A2A output conforms to the JSON schema."""
    # Define a minimal A2A schema for validation
    a2a_agent_schema = {
        "type": "object",
        "required": [
            "name",
            "description",
            "developer",
            "version",
            "human_url",
            "contact_information",
            "api_endpoints",
            "tools",
        ],
        "properties": {
            "name": {"type": "string"},
            "description": {"type": "string"},
            "developer": {
                "type": "object",
                "required": ["name"],
                "properties": {"name": {"type": "string"}},
            },
            "version": {"type": "string"},
            "human_url": {"type": "string"},
            "contact_information": {"type": "object"},
            "api_endpoints": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["type", "url", "name"],
                    "properties": {
                        "type": {"type": "string"},
                        "url": {"type": "string"},
                        "name": {"type": "string"},
                    },
                },
            },
            "tools": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["name", "description", "input_schema"],
                    "properties": {
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "input_schema": {"type": "object"},
                    },
                },
            },
        },
    }

    a2a_agents_list_schema = {
        "type": "object",
        "required": ["schema_version", "agents"],
        "properties": {
            "schema_version": {"type": "string", "const": "a2a_2023_v1"},
            "agents": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": [
                        "name",
                        "description",
                        "developer",
                        "version",
                        "agent_card_url",
                    ],
                    "properties": {
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "developer": {"type": "string"},
                        "version": {"type": "string"},
                        "agent_card_url": {"type": "string"},
                    },
                },
            },
        },
    }

    base_url = "http://test.example.com"

    # Create and validate agent card
    try:
        card = create_agent_card(agent_fixture, base_url)
        jsonschema.validate(instance=card, schema=a2a_agent_schema)
    except jsonschema.exceptions.ValidationError as e:
        pytest.fail(f"Agent card does not conform to schema: {e}")

    # Create and validate agents list
    try:
        agents_list = create_agents_list([agent_fixture], base_url)
        jsonschema.validate(instance=agents_list, schema=a2a_agents_list_schema)
    except jsonschema.exceptions.ValidationError as e:
        pytest.fail(f"Agents list does not conform to schema: {e}")


@pytest.mark.parametrize("includes_server", [True, False])
def test_a2a_workspace_authorization_checks_list_audience(
    server_fixture: Server, includes_server: bool
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    audiences = ["supervaizer-server:other"]
    if includes_server:
        audiences.append(f"supervaizer-server:{server_fixture.server_id}")
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        claim_overrides={"aud": audiences},
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-list-audience",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert called is includes_server
    if includes_server:
        assert response.json()["result"]["status"] == "ok"
    else:
        assert response.json()["error"]["data"]["code"] == (
            "workspace_authorization_wrong_audience"
        )


@pytest.mark.parametrize("kid", [None, "", 123])
def test_a2a_workspace_authorization_rejects_invalid_jwks_key_id(
    server_fixture: Server, monkeypatch: pytest.MonkeyPatch, kid: object
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        jwks_url="https://studio.example.test/.well-known/jwks.json",
        leeway_seconds=0,
    )
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    def unexpected_fetch(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Invalid key identifiers must not trigger a JWKS fetch")

    monkeypatch.setattr(
        "supervaizer.workspace_authorization.httpx.get", unexpected_fetch
    )
    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        ed25519.Ed25519PrivateKey.generate(),
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        header_overrides={"kid": kid},
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-invalid-key-id",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert (
        response.json()["error"]["data"]["code"]
        == "workspace_authorization_missing_kid"
    )
    assert called is False


def test_a2a_workspace_authorization_jwks_outage_fails_closed(
    server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        jwks_url="https://studio.example.test/.well-known/unavailable-jwks.json",
        leeway_seconds=0,
    )
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    def unavailable(url: str, *, timeout: int) -> None:
        assert url == "https://studio.example.test/.well-known/unavailable-jwks.json"
        assert timeout == 5
        raise httpx.ConnectError("private network detail")

    monkeypatch.setattr("supervaizer.workspace_authorization.httpx.get", unavailable)
    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        ed25519.Ed25519PrivateKey.generate(),
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        kid="unavailable-key",
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-jwks-outage",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    error = response.json()["error"]
    assert error["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert error["data"]["code"] == "workspace_authorization_jwks_unavailable"
    assert "private network detail" not in response.text
    assert called is False


def test_a2a_workspace_authorization_rejects_non_base64_signature(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token + "!!!!"),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-non-base64-signature",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    error = response.json()["error"]
    assert error["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert error["data"]["code"] == "workspace_authorization_malformed"
    assert called is False


@pytest.mark.parametrize("body", [{"id": "bad-1"}, {"id": "bad-2", "method": 42}])
def test_a2a_invalid_request_keeps_id_and_returns_validation_details(
    server_fixture: Server, body: dict[str, object]
) -> None:
    response = TestClient(server_fixture.app).post(
        "/a2a", headers=_a2a_write_headers(server_fixture), json=body
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == body["id"]
    assert payload["error"]["code"] == JSON_RPC_INVALID_PARAMS
    assert payload["error"]["message"] == "Invalid JSON-RPC request"
    assert payload["error"]["data"]["errors"]


def test_a2a_invalid_request_does_not_echo_input(server_fixture: Server) -> None:
    secret = "private-request-value"
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={"id": "invalid-input", "method": {"credential": secret}},
    )

    assert response.status_code == 200
    assert response.json()["error"]["code"] == JSON_RPC_INVALID_PARAMS
    assert secret not in response.text


@pytest.mark.parametrize("request_key", ["action_request", "surface_request"])
def test_a2a_rejects_nested_job_parameters_for_unknown_methods(
    server_fixture: Server, request_key: str
) -> None:
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={
            "id": "nested-parameters",
            "method": "unknown.method",
            "params": {request_key: {"encrypted_agent_parameters": "private-value"}},
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "nested-parameters"
    assert payload["error"]["code"] == JSON_RPC_INVALID_PARAMS
    assert payload["error"]["data"]["code"] == "invalid_encrypted_agent_parameters"
    assert "private-value" not in response.text


@pytest.mark.parametrize("case", ["invalid-keys", "unknown-kid"])
def test_a2a_workspace_authorization_rejects_unusable_jwks(
    server_fixture: Server, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    key = ed25519.Ed25519PrivateKey.generate()
    jwks_url = f"https://studio.example.test/.well-known/{case}.json"
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        jwks_url=jwks_url,
        leeway_seconds=0,
    )
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    def get_jwks(url: str, *, timeout: int) -> _JwksResponse:
        assert url == jwks_url
        assert timeout == 5
        keys: object = (
            {}
            if case == "invalid-keys"
            else [_ed25519_jwk(key.public_key(), kid="other")]
        )
        return _JwksResponse({"keys": keys})

    monkeypatch.setattr("supervaizer.workspace_authorization.httpx.get", get_jwks)
    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        kid="requested-key",
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-unusable-jwks",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    expected_code = (
        "workspace_authorization_invalid_jwks"
        if case == "invalid-keys"
        else "workspace_authorization_unknown_kid"
    )
    assert response.json()["error"]["data"]["code"] == expected_code
    assert called is False


@pytest.mark.parametrize("payload", [[], None, "invalid"])
def test_a2a_rejects_non_object_jwks_payload(
    server_fixture: Server, mocker: Any, payload: object
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    key = ed25519.Ed25519PrivateKey.generate()
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        jwks_url="https://studio.example.test/.well-known/non-object.json",
        leeway_seconds=0,
    )
    jwks_response = mocker.Mock()
    jwks_response.json.return_value = payload
    mocker.patch(
        "supervaizer.workspace_authorization.httpx.get", return_value=jwks_response
    )
    handler = mocker.Mock(return_value=ActionResult(status="ok"))
    register_action_handler(server_fixture, "job.start", handler)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        kid="requested-key",
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-non-object-jwks",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert (
        response.json()["error"]["data"]["code"]
        == "workspace_authorization_invalid_jwks"
    )
    handler.assert_not_called()


@pytest.mark.parametrize(
    ("claim_overrides", "expected_code"),
    [
        (
            {"iss": "https://another-issuer.example.test"},
            "workspace_authorization_wrong_issuer",
        ),
        ({"iss": None}, "workspace_authorization_invalid_claims"),
        ({"scopes": "job.start"}, "workspace_authorization_invalid_claims"),
    ],
)
def test_a2a_rejects_untrusted_issuer_and_invalid_claims(
    server_fixture: Server,
    mocker: Any,
    claim_overrides: dict[str, object],
    expected_code: str,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    handler = mocker.Mock(return_value=ActionResult(status="ok"))
    register_action_handler(server_fixture, "job.start", handler)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        claim_overrides=claim_overrides,
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-invalid-claims",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["error"]["data"]["code"] == expected_code
    handler.assert_not_called()


@pytest.mark.parametrize("change", ["url", "kid"])
def test_a2a_jwks_cache_separates_urls_and_key_ids(
    server_fixture: Server, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    agent = server_fixture.agents[0]
    agent.server_agent_id = "studio-agent-1"
    first_key = ed25519.Ed25519PrivateKey.generate()
    second_key = ed25519.Ed25519PrivateKey.generate()
    first_url = f"https://studio.example.test/{change}/first-jwks"
    second_url = (
        f"https://studio.example.test/{change}/second-jwks"
        if change == "url"
        else first_url
    )
    first_kid = "first-key"
    second_kid = "first-key" if change == "url" else "second-key"
    requests: list[str] = []

    def get_jwks(url: str, timeout: int) -> _JwksResponse:
        assert timeout == 5
        requests.append(url)
        keys = [_ed25519_jwk(first_key.public_key(), kid=first_kid)]
        if change == "kid" or url == second_url:
            if change == "url":
                keys.clear()
            keys.append(_ed25519_jwk(second_key.public_key(), kid=second_kid))
        return _JwksResponse({"keys": keys})

    monkeypatch.setattr("supervaizer.workspace_authorization.httpx.get", get_jwks)
    register_action_handler(
        server_fixture, "job.start", lambda _request: ActionResult(status="ok")
    )
    client = TestClient(server_fixture.app)
    for url, kid, key in [
        (first_url, first_kid, first_key),
        (second_url, second_kid, second_key),
        (first_url, first_kid, first_key),
    ]:
        server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
            enabled=True,
            issuer="https://studio.example.test",
            jwks_url=url,
            leeway_seconds=0,
        )
        token = _workspace_authorization_eddsa_token(
            server_fixture,
            key,
            agent_slug=agent.slug,
            scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
            kid=kid,
        )
        response = client.post(
            "/a2a",
            headers=_a2a_workspace_headers(server_fixture, token),
            json={
                "jsonrpc": "2.0",
                "id": "rpc-jwks-cache",
                "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
                "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
            },
        )
        assert response.status_code == 200
        assert response.json()["result"]["status"] == "ok"

    assert requests == [first_url, second_url]


@pytest.mark.parametrize("claim", ["workspace_id", "workspace_slug"])
def test_a2a_rejects_token_for_a_different_workspace(
    server_fixture: Server, claim: str
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    called = False

    def start_job(_request: ActionRequest) -> ActionResult:
        nonlocal called
        called = True
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
        claim_overrides={claim: "other-workspace"},
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-workspace-auth-mismatch",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert (
        response.json()["error"]["data"]["code"]
        == "workspace_authorization_wrong_workspace"
    )
    assert called is False


def test_a2a_awaits_async_action_handler_with_verified_workspace(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    received: list[str] = []

    async def start_job(request: ActionRequest) -> ActionResult:
        assert request.workspace_authorization is not None
        received.append(request.workspace_authorization.grant_id)
        return ActionResult(status="ok")

    register_action_handler(server_fixture, "job.start", start_job)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_ACTION_INVOKE_METHOD, "job.start"],
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-async-action",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["id"] == "rpc-async-action"
    assert response.json()["result"]["status"] == "ok"
    assert received == ["grant-1"]


def test_a2a_authorization_error_preserves_json_rpc_request_id(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_eddsa(server_fixture)

    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, "invalid-token"),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-rejected-token",
            "method": SUPERVAIZER_ACTION_INVOKE_METHOD,
            "params": _v2_action_payload(action="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["id"] == "rpc-rejected-token"
    assert response.json()["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert (
        response.json()["error"]["data"]["code"] == "workspace_authorization_malformed"
    )


def test_a2a_awaits_async_surface_handler_with_verified_workspace(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    key = _enable_workspace_authorization_eddsa(server_fixture)
    received: list[str] = []

    async def load_surface(request: SurfaceRequest) -> dict[str, object]:
        assert request.workspace_authorization is not None
        received.append(request.workspace_authorization.grant_id)
        return {"surface": "job.start", "document": {"type": "Form"}}

    register_surface_handler(server_fixture, "job.start", load_surface)
    token = _workspace_authorization_eddsa_token(
        server_fixture,
        key,
        agent_slug=agent.slug,
        scopes=[SUPERVAIZER_SURFACE_LOAD_METHOD, "job.start"],
    )
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, token),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-async-surface",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": _v2_surface_payload(surface="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["id"] == "rpc-async-surface"
    assert response.json()["result"]["document"] == {"type": "Form"}
    assert received == ["grant-1"]


def test_a2a_surface_authorization_error_preserves_json_rpc_request_id(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    _enable_workspace_authorization_eddsa(server_fixture)

    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_workspace_headers(server_fixture, "invalid-token"),
        json={
            "jsonrpc": "2.0",
            "id": "rpc-rejected-surface-token",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": _v2_surface_payload(surface="job.start", agent_slug=agent.slug),
        },
    )

    assert response.status_code == 200
    assert response.json()["id"] == "rpc-rejected-surface-token"
    assert response.json()["error"]["code"] == JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED
    assert (
        response.json()["error"]["data"]["code"] == "workspace_authorization_malformed"
    )


def test_agent_card_describes_api_key_location(agent_fixture: Agent) -> None:
    card = create_agent_card(agent_fixture, "https://controller.example")

    assert card["authentication"]["in"] == "header"
    assert card["authentication"]["name"] == "X-API-Key"


@pytest.mark.parametrize(
    ("statuses", "expected_in_progress", "expected_success_rate"),
    [
        ([a2a_model.EntityStatus.FAILED], 0, 0),
        ([a2a_model.EntityStatus.IN_PROGRESS], 1, 0),
        (
            [
                a2a_model.EntityStatus.COMPLETED,
                a2a_model.EntityStatus.COMPLETED,
                a2a_model.EntityStatus.IN_PROGRESS,
            ],
            1,
            200 / 3,
        ),
    ],
)
def test_health_statistics_for_job_statuses(
    agent_fixture: Agent,
    monkeypatch: pytest.MonkeyPatch,
    statuses: list[a2a_model.EntityStatus],
    expected_in_progress: int,
    expected_success_rate: float,
) -> None:
    jobs_registry = Mock()
    jobs_registry.get_agent_jobs.return_value = {
        str(index): Mock(status=status) for index, status in enumerate(statuses)
    }
    monkeypatch.setattr(a2a_model, "Jobs", lambda: jobs_registry)

    health = create_health_data([agent_fixture])
    statistics = health["agents"][agent_fixture.id]["statistics"]

    assert statistics["in_progress_jobs"] == expected_in_progress
    assert statistics["success_rate"] == pytest.approx(expected_success_rate)
    assert datetime.fromisoformat(health["timestamp"]).utcoffset() == UTC.utcoffset(
        None
    )


def test_invalid_surface_response_preserves_request_id_and_validation_details(
    server_fixture: Server,
) -> None:
    agent = server_fixture.agents[0]
    method = SUPERVAIZER_SURFACE_LOAD_METHOD
    headers = _authorized_a2a_headers(
        server_fixture, agent_slug=agent.slug, scopes=[method, "job.start"]
    )
    params = _v2_surface_payload(surface="job.start", agent_slug=agent.slug)
    params["mission"] = {"id": "other-mission", "metadata": {}}

    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": "surface-invalid-1",
            "method": method,
            "params": params,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == "surface-invalid-1"
    assert payload["error"]["code"] == JSON_RPC_INVALID_PARAMS
    assert any(
        "does not match mission_id" in error["msg"]
        for error in payload["error"]["data"]["errors"]
    )


def test_a2a_surface_load_accepts_nested_request(server_fixture: Server) -> None:
    agent = server_fixture.agents[0]

    def load_surface(request: SurfaceRequest) -> dict[str, object]:
        return {"surface": request.surface, "document": {"type": "Form", "fields": []}}

    register_surface_handler(server_fixture, "workspace_binding.create", load_surface)
    response = TestClient(server_fixture.app).post(
        "/a2a",
        headers=_a2a_write_headers(server_fixture),
        json={
            "jsonrpc": "2.0",
            "id": "nested-surface",
            "method": SUPERVAIZER_SURFACE_LOAD_METHOD,
            "params": {
                "surface_request": _v2_surface_payload(
                    surface="workspace_binding.create", agent_slug=agent.slug
                )
            },
        },
    )

    assert response.status_code == 200
    assert response.json()["result"]["surface"] == "workspace_binding.create"


def test_agent_card_endpoint_names_and_request_example(agent_fixture: Agent) -> None:
    card = create_agent_card(agent_fixture, "https://controller.example.com")

    endpoint = card["api_endpoints"][0]
    assert endpoint["name"] == "Supervaize API - A2A protocol support"
    assert endpoint["examples"] == [
        {
            "name": "Get agent info",
            "description": "Retrieve information about the agent",
            "request": {
                "method": "GET",
                "url": f"https://controller.example.com/api/supervaizer{agent_fixture.path}",
            },
        }
    ]
