# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import pytest

from supervaizer import Server
from supervaizer.contracts import ActionRequest, VerifiedWorkspaceContext
from supervaizer.protocol.a2a.controller import _load_job_parameters


@pytest.mark.parametrize("missing", ["job_id", "workspace"])
def test_encrypted_parameters_require_job_and_verified_workspace(
    server_fixture: Server, missing: str
) -> None:
    request = ActionRequest.model_construct(
        action="job.start",
        agent_slug="agent",
        job_id=None if missing == "job_id" else "job-1",
    )
    workspace = VerifiedWorkspaceContext(
        grant_id="grant-1",
        workspace_id="workspace-1",
        agent_id="agent-1",
        agent_slug="agent",
        server_id="server-1",
    )

    with pytest.raises(ValueError, match="require an authorized job"):
        _load_job_parameters(
            server_fixture,
            request,
            None if missing == "workspace" else workspace,
            "envelope",
        )


def test_encrypted_parameters_reject_unknown_agent(server_fixture: Server) -> None:
    request = ActionRequest.model_construct(
        action="job.start", agent_slug="unknown-agent", job_id="job-1"
    )
    workspace = VerifiedWorkspaceContext(
        grant_id="grant-1",
        workspace_id="workspace-1",
        agent_id="agent-1",
        agent_slug="unknown-agent",
        server_id="server-1",
    )

    with pytest.raises(ValueError, match="has not enabled encrypted job parameters"):
        _load_job_parameters(server_fixture, request, workspace, "envelope")
