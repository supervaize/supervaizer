# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, You can obtain one at
# https://mozilla.org/MPL/2.0/.

from types import SimpleNamespace

from supervaizer.contracts import WorkspaceContext
from supervaizer.workspace_authorization import build_local_mode_workspace_context


def test_local_workspace_context_preserves_the_workspace_slug() -> None:
    agent = SimpleNamespace(id="agent-1", slug="agent")
    server = SimpleNamespace(server_id="server-1", agents=[agent])
    workspace = WorkspaceContext(id="workspace-1", slug="workspace-slug")

    context = build_local_mode_workspace_context(
        server=server,
        required_scopes=["read"],
        request_workspace=workspace,
        agent_slug="agent",
    )

    assert context.workspace_slug == "workspace-slug"
