# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Tests for encrypted parameter routes."""

import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from supervaizer.agent import Agent
from supervaizer.routes import create_agent_route
from supervaizer.server import Server


def test_encrypted_parameter_routes_use_the_controller_key(
    server_fixture: Server, agent_fixture: Agent
) -> None:
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})
    parameters = [{"name": "parameter1", "value": "updated"}]
    encrypted = server_fixture.encrypt(json.dumps(parameters))

    validation = client.post(
        f"{agent_fixture.path}/validate-agent-parameters",
        json={"encrypted_agent_parameters": encrypted},
    )
    assert validation.status_code == 200
    assert validation.json()["valid"] is True

    update = client.post(
        f"{agent_fixture.path}/parameters", json={"parameters_encrypted": encrypted}
    )
    assert update.status_code == 200
    assert agent_fixture.parameters_setup is not None
    assert agent_fixture.parameters_setup.definitions["parameter1"].value == "updated"


@pytest.mark.parametrize(
    "parameter",
    [{"name": 7, "value": "updated"}, {"name": "parameter1"}],
)
def test_validation_rejects_malformed_parameter_list_items(
    server_fixture: Server, agent_fixture: Agent, parameter: dict[str, Any]
) -> None:
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})
    encrypted = server_fixture.encrypt(json.dumps([parameter]))

    response = client.post(
        f"{agent_fixture.path}/validate-agent-parameters",
        json={"encrypted_agent_parameters": encrypted},
    )

    assert "encrypted_agent_parameters" in response.json()["invalid_parameters"]


def test_validation_accepts_agent_without_parameter_setup(
    server_fixture: Server, agent_fixture: Agent
) -> None:
    agent_fixture.parameters_setup = None
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})

    response = client.post(f"{agent_fixture.path}/validate-agent-parameters", json={})

    assert response.status_code == 200
    assert response.json() == {
        "valid": True,
        "message": "Agent has no parameter setup defined",
        "errors": [],
        "invalid_parameters": {},
    }


def test_validation_accepts_empty_optional_parameters(
    server_fixture: Server, agent_fixture: Agent
) -> None:
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})

    response = client.post(f"{agent_fixture.path}/validate-agent-parameters", json={})

    assert response.status_code == 200
    assert response.json() == {
        "valid": True,
        "message": "Agent parameters validated successfully",
        "errors": [],
        "invalid_parameters": {},
    }


def test_validation_reports_invalid_encrypted_parameters(
    server_fixture: Server, agent_fixture: Agent
) -> None:
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})

    response = client.post(
        f"{agent_fixture.path}/validate-agent-parameters",
        json={"encrypted_agent_parameters": "not encrypted"},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["valid"] is False
    assert result["message"].startswith("Failed to decrypt agent parameters:")
    assert result["errors"]
    assert (
        result["invalid_parameters"]["encrypted_agent_parameters"]
        == result["errors"][0]
    )


def test_validation_reports_malformed_list_as_invalid(
    server_fixture: Server, agent_fixture: Agent
) -> None:
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})
    encrypted = server_fixture.encrypt(json.dumps([{"name": "parameter1"}]))

    response = client.post(
        f"{agent_fixture.path}/validate-agent-parameters",
        json={"encrypted_agent_parameters": encrypted},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["valid"] is False
    assert result["errors"]
    assert (
        result["invalid_parameters"]["encrypted_agent_parameters"]
        == result["errors"][0]
    )


def test_validation_reports_unknown_parameter_as_invalid(
    server_fixture: Server, agent_fixture: Agent
) -> None:
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})
    encrypted = server_fixture.encrypt(json.dumps({"unknown": "value"}))

    response = client.post(
        f"{agent_fixture.path}/validate-agent-parameters",
        json={"encrypted_agent_parameters": encrypted},
    )

    assert response.status_code == 200
    result = response.json()
    assert result["valid"] is False
    assert result["message"] == "Agent parameter validation failed"
    assert "unknown" in result["invalid_parameters"]


def test_validation_accepts_encrypted_empty_string(
    server_fixture: Server, agent_fixture: Agent
) -> None:
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})

    response = client.post(
        f"{agent_fixture.path}/validate-agent-parameters",
        json={"encrypted_agent_parameters": server_fixture.encrypt("")},
    )

    assert response.status_code == 200
    assert response.json()["valid"] is True
    assert response.json()["errors"] == []
