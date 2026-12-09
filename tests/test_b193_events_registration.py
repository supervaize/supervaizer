# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import pytest
from pytest_mock import MockerFixture

from supervaizer import Account
from supervaizer.common import ApiSuccess
from supervaizer.server import Server


@pytest.mark.asyncio
async def test_async_server_registration_dispatches_identity_and_public_url(
    account_fixture: Account, server_fixture: Server, mocker: MockerFixture
) -> None:
    expected = ApiSuccess(message="registered", detail={"status": "registered"})
    send = mocker.patch(
        "supervaizer.account_service.send_event",
        new=mocker.AsyncMock(return_value=expected),
    )

    result = await account_fixture.register_server(server_fixture)

    assert result is expected
    send.assert_awaited_once()
    account, sender, event = send.call_args.args
    assert account is account_fixture
    assert sender is server_fixture
    assert event.type.value == "server.register"
    assert event.payload["workspace"] == account_fixture.workspace_id
    assert event.source == {"server": server_fixture.uri}
    assert event.details["server_id"] == server_fixture.server_id
    assert event.details["url"] == server_fixture.public_url
