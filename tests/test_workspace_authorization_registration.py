# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from types import SimpleNamespace

import pytest

from supervaizer.workspace_authorization import (
    WorkspaceAuthorizationError,
    _expected_agent_id,
)


@pytest.mark.parametrize(
    "agent", [SimpleNamespace(), SimpleNamespace(server_agent_id=None)]
)
def test_unregistered_agent_reports_authorization_error(agent: SimpleNamespace) -> None:
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        _expected_agent_id(agent)

    assert raised.value.code == "workspace_authorization_agent_not_registered"


def test_registered_agent_uses_its_server_identifier() -> None:
    agent = SimpleNamespace(server_agent_id="server-agent-1")

    assert _expected_agent_id(agent) == "server-agent-1"
