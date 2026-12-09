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


def test_agent_card_publishes_registration() -> None:
    agent = Agent(
        name="Agent Name",
        author="Author",
        version="1.0.0",
        description="Example agent",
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

    card = create_agent_card(agent, "https://controller.example.com")

    assert card["supervaizer"]["supervaizer_contract_version"] == 2
    assert card["supervaizer"]["agent"]["id"] == "agent_name"
    assert card["supervaizer"]["a2a"]["controller_url"] == "/a2a"


def test_agent_card_documentation_urls_use_controller_url(agent_fixture: Agent) -> None:
    card = create_agent_card(agent_fixture, "https://controller.example.com")

    assert card["api_endpoints"][0]["openapi_url"] == (
        "https://controller.example.com/openapi.json"
    )
    assert card["api_endpoints"][0]["docs_url"] == "https://controller.example.com/docs"
