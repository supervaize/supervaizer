# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import httpx
from pytest_mock import MockerFixture

from supervaizer import Account, ApiError


def test_get_agent_error_includes_failed_url(
    account_fixture: Account, mocker: MockerFixture
) -> None:
    mocker.patch("httpx.get", side_effect=httpx.HTTPError("Connection failed"))

    result = account_fixture.get_agent_by(agent_id="agent-123")

    assert isinstance(result, ApiError)
    assert result.url == f"{account_fixture.api_url_w_v1}/agents/agent-123"
