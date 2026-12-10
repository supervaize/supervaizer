# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from supervaizer import Agent
from supervaizer.protocol.a2a.model import create_agent_card


def test_agent_card_explains_authentication_scope(agent_fixture: Agent) -> None:
    card = create_agent_card(agent_fixture, "https://controller.example.com")

    assert card["authentication"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": (
            "Required on /api/* and /a2a. Most /a2a actions and surfaces also "
            "require X-Supervaize-Workspace-Authorization: Bearer <token>; "
            "bootstrap and local-mode exceptions apply. /.well-known/* discovery "
            "is public."
        ),
    }
