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
