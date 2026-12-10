# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from types import SimpleNamespace

import pytest

from supervaizer.studio_handshake import apply_workspace_authorization_agent_bindings


def test_missing_bindings_report_all_agents_and_apply_later_binding() -> None:
    alpha = SimpleNamespace(slug="alpha", server_agent_id=None)
    beta = SimpleNamespace(slug="beta", server_agent_id=None)
    gamma = SimpleNamespace(slug="gamma", server_agent_id=None)
    server = SimpleNamespace(agents=[alpha, beta, gamma])

    with pytest.raises(RuntimeError, match=r"slug\(s\): alpha, gamma$"):
        apply_workspace_authorization_agent_bindings(
            server, [{"slug": "beta", "id": "studio-beta"}]
        )

    assert beta.server_agent_id == "studio-beta"
