# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Tests for error response logging."""

from unittest.mock import call

from pytest_mock import MockerFixture

from supervaizer.server_utils import ErrorType, create_error_response


def test_error_response_logs_detail_and_traceback(mocker: MockerFixture) -> None:
    log_error = mocker.patch("supervaizer.server_utils.log.error")

    create_error_response(
        ErrorType.INTERNAL_ERROR,
        detail="Storage request failed",
        status_code=500,
        traceback="Traceback details",
    )

    assert log_error.call_args_list == [
        call("Storage request failed"),
        call("Traceback details"),
    ]
