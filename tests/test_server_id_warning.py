# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The warning for a server id that the SDK made for this process only."""

from __future__ import annotations

from typing import Any

import pytest
import respx
from pytest_mock import MockerFixture

import supervaizer.server as server_module
from supervaizer import Account, Agent, ApiSuccess, Server, server_config

from .fake_controller import SERVER_ID, HandlerLog, build_controller
from .fake_studio import FakeStudio, Running, mock_events

VARIABLE = "SUPERVAIZER_SERVER_ID"


@pytest.fixture(autouse=True)
def first_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start each test as a new process with no server id in the environment."""
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.setattr(server_config, "_generated_server_ids", set())
    monkeypatch.setattr(server_config, "_server_id_warning_logged", False)


@pytest.fixture
def warnings(mocker: MockerFixture) -> list[str]:
    messages: list[str] = []
    mocker.patch.object(server_module.log, "warning", side_effect=messages.append)
    mocker.patch.object(server_config.log, "warning", side_effect=messages.append)
    mocker.patch("uvicorn.run")
    mocker.patch(
        "supervaizer.account.Account.register_server_sync",
        return_value=ApiSuccess(message="registered", detail={}),
    )
    mocker.patch("supervaizer.agent.Agent.update_agent_from_server")
    mocker.patch.object(Server, "_validate_studio_a2a_workspace_authorization")
    mocker.patch.object(Server, "_validate_registration_handshake")
    return messages


def build_server(agent: Agent, account: Account | None, **kwargs: Any) -> Server:
    return Server(
        agents=[agent],
        supervisor_account=account,
        scheme="http",
        host="localhost",
        port=8001,
        environment="test",
        mac_addr="E2-AC-ED-22-BF-B2",
        debug=False,
        a2a_endpoints=True,
        **kwargs,
    )


def id_warnings(messages: list[str]) -> list[str]:
    return [message for message in messages if VARIABLE in message]


def test_a_generated_server_id_is_announced_with_its_effect_and_fix(
    agent_fixture: Agent, account_fixture: Account, warnings: list[str]
) -> None:
    server = build_server(agent_fixture, account_fixture)

    server.launch(log_level=None)

    expected = (
        "[Server launch] SUPERVAIZER_SERVER_ID is not set to at least 6 "
        "characters: the server id is new at each start and nothing stores it. "
        "Studio then finds the server record again only by its URL, and two "
        "controllers of one workspace that register from the same address can "
        "end on one server record. Set one fixed value for each controller, for "
        f"example SUPERVAIZER_SERVER_ID={server.server_id}"
    )
    assert id_warnings(warnings) == [expected]


def test_a_configured_server_id_is_silent(
    monkeypatch: pytest.MonkeyPatch,
    agent_fixture: Agent,
    account_fixture: Account,
    warnings: list[str],
) -> None:
    monkeypatch.setenv(VARIABLE, "my-controller-1")

    build_server(agent_fixture, account_fixture).launch(log_level=None)

    assert id_warnings(warnings) == []


def test_a_too_short_server_id_is_replaced_and_announced(
    monkeypatch: pytest.MonkeyPatch,
    agent_fixture: Agent,
    account_fixture: Account,
    warnings: list[str],
) -> None:
    monkeypatch.setenv(VARIABLE, "abcde")

    build_server(agent_fixture, account_fixture).launch(log_level=None)

    assert len(id_warnings(warnings)) == 1


def test_a_controller_that_does_not_register_is_silent(
    agent_fixture: Agent, warnings: list[str]
) -> None:
    build_server(agent_fixture, None).launch(log_level=None)

    assert id_warnings(warnings) == []


def test_the_warning_is_logged_once_per_process(
    agent_fixture: Agent, account_fixture: Account, warnings: list[str]
) -> None:
    first = build_server(agent_fixture, account_fixture)
    second = build_server(agent_fixture, account_fixture)

    first.launch(log_level=None)
    first.launch(log_level=None)
    second.launch(log_level=None)

    assert first.server_id == second.server_id
    assert len(id_warnings(warnings)) == 1


def test_a_server_id_given_to_the_server_is_silent(
    agent_fixture: Agent, account_fixture: Account, warnings: list[str]
) -> None:
    """A paired controller passes the server id that pairing returned."""
    server = build_server(agent_fixture, account_fixture, server_id=SERVER_ID)

    server.launch(log_level=None)

    assert server.server_id == SERVER_ID
    assert id_warnings(warnings) == []


@pytest.mark.asyncio
async def test_an_outbound_channel_controller_is_silent(
    monkeypatch: pytest.MonkeyPatch, warnings: list[str]
) -> None:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        mock_events(router)
        controller = build_controller(HandlerLog())
        async with FakeStudio() as studio, Running(studio, controller) as running:
            await running.connection()

    assert controller.server_id == SERVER_ID
    assert id_warnings(warnings) == []
