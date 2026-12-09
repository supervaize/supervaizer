# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the service identity used for AWS deployment planning."""

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_plan_queries_the_selected_service_in_the_deployment_account(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("eu-west-3", "project")
    mocker.patch.object(driver, "_get_account_id", return_value="123456789012")
    driver.apprunner_client.describe_service.return_value = {
        "Service": {"ServiceUrl": "https://app.aws", "Status": "RUNNING"}
    }

    driver.plan_deployment("agent", "prod", "image:v2")

    driver.apprunner_client.describe_service.assert_called_once_with(
        ServiceArn="arn:aws:apprunner:eu-west-3:123456789012:service/agent-prod"
    )
