# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import pytest

from supervaizer.contracts import WorkspaceAuthorizationSettings
from supervaizer.workspace_authorization import (
    validate_workspace_authorization_settings,
)


@pytest.mark.parametrize(
    ("settings", "missing_names"),
    [
        (WorkspaceAuthorizationSettings(enabled=True), ("issuer",)),
        (
            WorkspaceAuthorizationSettings(enabled=True, issuer="studio"),
            ("public_key_pem", "jwks_url"),
        ),
    ],
)
def test_invalid_auth_configuration_names_missing_settings(
    settings: WorkspaceAuthorizationSettings, missing_names: tuple[str, ...]
) -> None:
    with pytest.raises(ValueError) as raised:
        validate_workspace_authorization_settings(settings)

    for name in missing_names:
        assert name in str(raised.value)
