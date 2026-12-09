# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check AWS teardown scope."""

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_destroy_targets_service_and_removes_secrets_by_default(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("eu-west-1", "account")
    mocker.patch.object(driver, "_get_account_id", return_value="123456789012")
    delete_secrets = mocker.patch.object(driver, "_delete_secrets")

    result = driver.destroy_service("agent", "prod")

    assert result.success is True
    driver.apprunner_client.delete_service.assert_called_once_with(
        ServiceArn="arn:aws:apprunner:eu-west-1:123456789012:service/agent-prod"
    )
    delete_secrets.assert_called_once_with("agent-prod")
