# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Verify App Runner polling reports terminal failures promptly."""

import pytest
from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


@pytest.mark.parametrize("status", ["CREATE_FAILED", "UPDATE_FAILED", "DELETE_FAILED"])
def test_terminal_status_fails_without_retry(
    status: str, mocker: MockerFixture
) -> None:
    driver = AWSAppRunnerDriver.__new__(AWSAppRunnerDriver)
    driver.apprunner_client = mocker.Mock()
    driver.apprunner_client.describe_service.return_value = {
        "Service": {"Status": status, "ServiceUrl": ""}
    }
    mocker.patch.object(aws_app_runner.time, "time", side_effect=[0.0, 0.0, 1.0])
    sleep = mocker.patch.object(aws_app_runner.time, "sleep")

    with pytest.raises(RuntimeError, match=f"Service failed with status: {status}"):
        driver._wait_for_service_ready("arn:service", 1)

    sleep.assert_not_called()
    driver.apprunner_client.describe_service.assert_called_once_with(
        ServiceArn="arn:service"
    )
