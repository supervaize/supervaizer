# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from supervaizer.workspace_authorization import WorkspaceAuthorizationError


def test_workspace_authorization_error_preserves_response_message() -> None:
    error = WorkspaceAuthorizationError("invalid_scope", "Required scope is missing")

    assert error.code == "invalid_scope"
    assert error.message == "Required scope is missing"
    assert str(error) == "Required scope is missing"
