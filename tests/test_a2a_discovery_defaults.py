# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from supervaizer import Agent
from supervaizer.protocol.a2a import create_agents_list


def test_agents_list_uses_default_developer_without_author_or_developer(
    agent_fixture: Agent,
) -> None:
    agent = agent_fixture.model_copy(update={"developer": None, "author": None})

    result = create_agents_list([agent], "https://controller.example.com")

    assert result["agents"][0]["developer"] == "Supervaize"


def test_agents_list_returns_discovery_metadata(agent_fixture: Agent) -> None:
    result = create_agents_list([agent_fixture], "https://controller.example.com")

    assert result == {
        "schema_version": "a2a_2023_v1",
        "agents": [
            {
                "name": "agentName",
                "description": "description",
                "developer": "Dev",
                "version": "1.0.0",
                "agent_card_url": (
                    f"https://controller.example.com/.well-known/agents/{agent_fixture.slug}_agent.json"
                ),
            }
        ],
    }


def test_agents_list_uses_author_when_developer_missing(agent_fixture: Agent) -> None:
    agent = agent_fixture.model_copy(update={"developer": None})

    result = create_agents_list([agent], "https://controller.example.com")

    assert result["agents"][0]["developer"] == "authorName"
