# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check that AWS clients use the deployment region."""

from unittest.mock import call

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_aws_clients_use_the_deployment_region(mocker: MockerFixture) -> None:
    client = mocker.patch.object(aws_app_runner.boto3, "client")

    driver = AWSAppRunnerDriver("eu-west-3", "account")

    assert client.call_args_list == [
        call("apprunner", region_name="eu-west-3"),
        call("ecr", region_name="eu-west-3"),
        call("secretsmanager", region_name="eu-west-3"),
        call("iam", region_name="eu-west-3"),
    ]
    assert driver.region == "eu-west-3"
