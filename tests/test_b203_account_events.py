# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from pytest_mock import MockerFixture

from supervaizer import Account, ApiSuccess


def test_send_update_case_sync_passes_update_as_sender(
    account_fixture: Account, mocker: MockerFixture
) -> None:
    case = mocker.Mock()
    update = mocker.Mock()
    expected = ApiSuccess(message="updated", detail=None)
    send = mocker.patch(
        "supervaizer.account_service.send_event_sync", return_value=expected
    )
    event_class = mocker.patch("supervaizer.event.CaseUpdateEvent")

    result = account_fixture.send_update_case_sync(case, update)

    assert result is expected
    event_class.assert_called_once_with(
        case=case, update=update, account=account_fixture, revision=None
    )
    send.assert_called_once_with(account_fixture, update, event_class.return_value)
