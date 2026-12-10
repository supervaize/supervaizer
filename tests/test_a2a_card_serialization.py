# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from datetime import UTC, datetime

from supervaizer import Agent
from supervaizer.contracts import AgentRegistration
from supervaizer.protocol.a2a.model import create_agent_card


def test_agent_card_serializes_registration_plan_values(agent_fixture: Agent) -> None:
    agent = agent_fixture.model_copy(update={"registration": None})
    agent.registration = AgentRegistration.model_validate({
        "agent": {"id": "agent", "slug": "agent", "display_name": "Agent"},
        "versions": {
            "a2ui_version": "v0.8",
            "a2ui_catalog_version": "test.0",
            "a2a_version": "0.2.6",
        },
        "a2a": {"agent_card_url": "/card", "controller_url": "/a2a"},
        "job_policy": {
            "setup": {"plan": {"generated_at": datetime(2026, 1, 2, tzinfo=UTC)}}
        },
    })

    card = create_agent_card(agent, "https://controller.example.com")

    assert card["supervaizer"]["job_policy"]["setup"]["plan"] == {
        "generated_at": "2026-01-02T00:00:00Z"
    }
