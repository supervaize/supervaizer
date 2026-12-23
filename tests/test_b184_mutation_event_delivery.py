# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check diagnostics when event delivery cannot reach Studio."""

import httpx
import pytest
from pytest_mock import MockerFixture

from supervaizer import Account, account_service
from supervaizer.event import Event
from supervaizer.server import Server


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("error_type", [httpx.ConnectError, httpx.ConnectTimeout])
async def test_connection_failure_reports_endpoint_and_event(
    asynchronous: bool,
    error_type: type[httpx.HTTPError],
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    error = error_type("connection failed")
    client = "_httpx_client" if asynchronous else "_sync_httpx_client"
    mocker.patch(f"supervaizer.account_service.{client}.post", side_effect=error)
    logger = mocker.patch("supervaizer.account_service.log")

    with pytest.raises(error_type) as raised:
        if asynchronous:
            await account_service.send_event(
                account_fixture, server_fixture, event_fixture
            )
        else:
            account_service.send_event_sync(
                account_fixture, server_fixture, event_fixture
            )

    assert raised.value is error
    messages = [str(call.args[0]) for call in logger.error.call_args_list]
    assert any(
        account_fixture.url_event in message and "not available" in message
        for message in messages
    )
    assert any(
        event_fixture.type.name in message and "connection failed" in message
        for message in messages
    )
