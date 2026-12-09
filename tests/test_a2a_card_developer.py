# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from supervaizer import Agent
from supervaizer.protocol.a2a.model import create_agent_card


def test_agent_card_contains_default_developer_contact(agent_fixture: Agent) -> None:
    agent = agent_fixture.model_copy(update={"developer": None, "author": None})

    card = create_agent_card(agent, "https://controller.example.com")

    assert card["developer"] == {
        "name": "Supervaize",
        "url": "https://supervaize.com/",
        "email": "info@supervaize.com",
    }


def test_agent_card_publishes_agent_metadata_and_urls(agent_fixture: Agent) -> None:
    agent = agent_fixture.model_copy(
        update={
            "name": "Example agent",
            "description": "Answers questions",
            "version": "2.3.4",
            "developer": "Example developer",
            "author": "Example author",
            "registration": None,
        }
    )

    card = create_agent_card(agent, "https://controller.example.com")

    assert card["name"] == "Example agent"
    assert card["description"] == "Answers questions"
    assert card["version"] == "2.3.4"
    assert card["version_info"] == {"current": "2.3.4"}
    assert card["developer"]["name"] == "Example developer"
    assert card["human_url"] == (
        f"https://controller.example.com/api/supervaizer{agent.path}/"
        f"{agent.instructions_path}"
    )
    assert card["api_endpoints"][0]["url"] == (
        f"https://controller.example.com/api/supervaizer{agent.path}"
    )
    assert card["tools"] == []
    assert card["authentication"]["name"] == "X-API-Key"
    assert card["contact_information"] == {
        "general": {"email": "support@supervaize.com"}
    }
    assert "supervaizer" not in card


def test_agent_card_falls_back_to_author(agent_fixture: Agent) -> None:
    agent = agent_fixture.model_copy(
        update={"developer": None, "author": "Example author"}
    )

    card = create_agent_card(agent, "https://controller.example.com")

    assert card["developer"]["name"] == "Example author"
