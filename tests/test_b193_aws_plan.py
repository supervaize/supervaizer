# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the AWS deployment plan's provider identity."""

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_plan_identifies_aws_app_runner(mocker: MockerFixture) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("eu-west-3", "account")
    mocker.patch.object(driver, "_get_account_id", return_value="123456789012")
    driver.apprunner_client.describe_service.return_value = {
        "Service": {"ServiceUrl": "https://app.aws", "Status": "RUNNING"}
    }

    plan = driver.plan_deployment("agent", "prod", "image:v2")

    assert plan.platform == "aws-app-runner"
