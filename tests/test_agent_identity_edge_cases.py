# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Characterize Agent Studio identity edge cases before lifecycle changes."""

from typing import Any
from unittest.mock import Mock

import pytest
from slugify import slugify

from supervaizer.agent import Agent
from supervaizer.common import ApiError, ApiSuccess
from supervaizer.contracts import build_agent_registration


class FalseyAccount:
    """Account sentinel that preserves legacy falsey-account behavior."""

    def __bool__(self) -> bool:
        return False

    def get_agent_by(self, **kwargs: Any) -> ApiSuccess:
        raise AssertionError(f"Unexpected Studio lookup: {kwargs}")


def _server(account: Any) -> Mock:
    server = Mock()
    server.supervisor_account = account
    return server


def _success(detail: dict[str, Any]) -> ApiSuccess:
    return ApiSuccess(message="ok", detail=detail, code=200)


def _agent(**kwargs: Any) -> Agent:
    name = kwargs.pop("name", "Identity Edge Agent")
    registration = build_agent_registration(
        agent_slug=slugify(name),
        display_name=name,
        a2ui_catalog_version="identity-edge.1",
    )
    return Agent(name=name, registration=registration, **kwargs)


def test_update_replaces_empty_agent_id_with_studio_agent_id() -> None:
    agent = _agent(server_agent_id="")
    account = Mock()
    account.get_agent_by.return_value = _success({"id": "studio-agent-1"})

    updated = agent.update_agent_from_server(_server(account))

    assert updated is agent
    assert agent.server_agent_id == "studio-agent-1"
    account.get_agent_by.assert_called_once_with(agent_slug=agent.slug)


def test_update_uses_existing_studio_agent_id_and_keeps_it_stable() -> None:
    agent = _agent(server_agent_id="studio-agent-1")
    account = Mock()
    account.get_agent_by.return_value = _success({"id": "studio-agent-1"})

    updated = agent.update_agent_from_server(_server(account))

    assert updated is agent
    assert agent.server_agent_id == "studio-agent-1"
    account.get_agent_by.assert_called_once_with(agent_id="studio-agent-1")


def test_update_rejects_empty_agent_id_when_studio_omits_agent_id() -> None:
    agent = _agent(server_agent_id="")
    account = Mock()
    account.get_agent_by.return_value = _success({"status": "ready"})

    with pytest.raises(ValueError, match="response did not include agent id"):
        agent.update_agent_from_server(_server(account))


def test_update_raises_when_studio_provider_returns_none() -> None:
    agent = _agent()
    account = Mock()
    account.get_agent_by.return_value = None

    with pytest.raises(AttributeError):
        agent.update_agent_from_server(_server(account))


def test_update_rejects_non_object_studio_response() -> None:
    agent = _agent()
    account = Mock()
    account.get_agent_by.return_value = ApiSuccess(message="ok", detail=None)

    with pytest.raises(
        ValueError,
        match="^Agent update from Studio failed: response body must be an object$",
    ):
        agent.update_agent_from_server(_server(account))


def test_update_reports_studio_lookup_failure_without_http_response() -> None:
    agent = _agent(server_agent_id="studio-agent-1")
    account = Mock()
    account.get_agent_by.return_value = ApiError(
        message="Connection failed", exception=ConnectionError("unreachable")
    )

    with pytest.raises(RuntimeError, match="no response") as error:
        agent.update_agent_from_server(_server(account))

    assert f"slug={agent.slug}" in str(error.value)
    assert "server_agent_id=studio-agent-1" in str(error.value)


def test_update_skips_falsey_studio_account_without_lookup() -> None:
    agent = _agent()

    updated = agent.update_agent_from_server(_server(FalseyAccount()))

    assert updated is None


@pytest.mark.parametrize("wrapper", ["object", "agent", "data"])
def test_update_reads_supported_studio_agent_response_shapes(wrapper: str) -> None:
    agent = _agent()
    account = Mock()
    account.get_agent_by.return_value = _success({
        wrapper: {"id": "studio-agent-1", "status": "ready"}
    })

    updated = agent.update_agent_from_server(_server(account))

    assert updated is agent
    assert agent.server_agent_id == "studio-agent-1"
    assert agent.server_agent_status == "ready"


def test_agent_accepts_action_methods_as_dictionary() -> None:
    agent = _agent(
        action_methods={
            "refresh": {"method": "tests.test_agent.refresh_agent", "timeout": 45}
        }
    )

    assert agent.action_methods is not None
    assert agent.action_methods.refresh is not None
    assert agent.action_methods.refresh.method == "tests.test_agent.refresh_agent"
    assert agent.action_methods.refresh.timeout == 45
    assert "agent.refresh" in agent.action_ids


def test_update_reports_sorted_response_keys_when_agent_id_is_missing() -> None:
    agent = _agent()
    account = Mock()
    account.get_agent_by.return_value = _success({"status": "ready", "name": "Agent"})

    with pytest.raises(ValueError) as error:
        agent.update_agent_from_server(_server(account))

    assert "response_keys=['name', 'status']" in str(error.value)
    assert f"slug={agent.slug}" in str(error.value)
