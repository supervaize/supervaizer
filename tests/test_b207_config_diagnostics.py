# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from types import SimpleNamespace

import pytest

from supervaizer.studio_handshake import validate_studio_a2a_workspace_authorization


def test_studio_a2a_error_names_required_environment_settings() -> None:
    server = SimpleNamespace(
        a2a_endpoints=True,
        supervisor_account=object(),
        workspace_authorization=SimpleNamespace(enabled=False),
    )

    with pytest.raises(RuntimeError) as raised:
        validate_studio_a2a_workspace_authorization(server)

    message = str(raised.value)
    assert "SUPERVAIZER_WORKSPACE_AUTH_REQUIRED=true" in message
    assert "SUPERVAIZER_WORKSPACE_AUTH_ISSUER" in message
    assert "SUPERVAIZER_WORKSPACE_AUTH_PUBLIC_KEY" in message
    assert "SUPERVAIZER_WORKSPACE_AUTH_JWKS_URL" in message
