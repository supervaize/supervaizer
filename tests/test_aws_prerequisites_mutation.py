# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_prerequisites_check_cli_and_sts(mocker: MockerFixture) -> None:
    client = mocker.Mock()
    client.get_caller_identity.return_value = {"Account": "123456789012"}
    boto_client = mocker.patch.object(
        aws_app_runner.boto3, "client", return_value=client
    )
    cli = mocker.patch.object(aws_app_runner.subprocess, "run")
    driver = AWSAppRunnerDriver("us-east-1")
    boto_client.reset_mock()

    assert driver.check_prerequisites() == []
    cli.assert_called_once_with(
        ["aws", "--version"], capture_output=True, text=True, check=True
    )
    boto_client.assert_any_call("sts")
    client.get_caller_identity.assert_called()


def test_prerequisites_report_unexpected_credentials_failure(
    mocker: MockerFixture,
) -> None:
    client = mocker.Mock()
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=client)
    mocker.patch.object(aws_app_runner.subprocess, "run")
    driver = AWSAppRunnerDriver("us-east-1")
    client.get_caller_identity.side_effect = [
        RuntimeError("denied"),
        {"Account": "123"},
    ]

    assert driver.check_prerequisites() == ["AWS credentials check failed: denied"]
