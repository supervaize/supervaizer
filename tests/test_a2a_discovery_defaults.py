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
