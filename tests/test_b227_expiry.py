# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import pytest

from supervaizer.workspace_authorization import (
    WorkspaceAuthorizationClaims,
    WorkspaceAuthorizationError,
    _validate_claim_times,
)


@pytest.mark.parametrize("leeway", [0, 5])
def test_expiration_rejects_exact_boundary(leeway: int) -> None:
    claims = WorkspaceAuthorizationClaims(
        iss="studio",
        aud="server",
        grant_id="grant-1",
        workspace_id="workspace-1",
        agent_id="agent-1",
        agent_slug="agent",
        server_id="server-1",
        scopes=["read"],
        exp=100,
    )

    _validate_claim_times(claims, leeway_seconds=leeway, now=99 + leeway)
    with pytest.raises(WorkspaceAuthorizationError) as raised:
        _validate_claim_times(claims, leeway_seconds=leeway, now=100 + leeway)
    assert raised.value.code == "workspace_authorization_expired"
