# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Public validation errors preserve useful details for API clients."""

import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from supervaizer.agent import Agent
from supervaizer.routes import create_agent_route
from supervaizer.server import Server


def test_malformed_parameter_response_has_message(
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
    assert response.json()["message"] == "Agent parameter validation failed"


def test_decryption_error_detail_reaches_client(
    server_fixture: Server, agent_fixture: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    def reject_ciphertext(*args: Any, **kwargs: Any) -> str:
        raise ValueError("invalid ciphertext")

    monkeypatch.setattr("supervaizer.routes.common.decrypt_value", reject_ciphertext)
    app = FastAPI()
    app.state.server = server_fixture
    app.include_router(create_agent_route(server_fixture, agent_fixture))
    client = TestClient(app, headers={"X-API-Key": server_fixture.api_key or ""})

    response = client.post(
        f"{agent_fixture.path}/validate-agent-parameters",
        json={"encrypted_agent_parameters": "broken"},
    )

    assert response.status_code == 200
    assert response.json()["errors"] == ["Decryption failed: invalid ciphertext"]
