# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Test actionable errors when registering A2A handlers."""

import pytest

from supervaizer.contracts import ActionRequest
from supervaizer.protocol.a2a.controller import register_action_handler
from supervaizer.server import Server


def test_action_registration_names_unknown_agent(server_fixture: Server) -> None:
    def handler(_request: ActionRequest) -> dict[str, str]:
        return {"status": "ok"}

    with pytest.raises(ValueError, match="Unknown agent_slug.*missing-agent"):
        register_action_handler(
            server_fixture, "job.start", handler, agent_slug="missing-agent"
        )
