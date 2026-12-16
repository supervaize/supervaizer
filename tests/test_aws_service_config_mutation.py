# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the App Runner service update request."""

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_update_uses_account_scoped_service_arn(mocker: MockerFixture) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("us-east-1", "account")
    mocker.patch.object(driver, "_get_account_id", return_value="123456789012")

    arn = driver._create_or_update_service(
        "agent-prod", "image:v2", 9000, {"MODE": "prod"}, {"KEY": "arn:secret"}
    )

    expected_arn = "arn:aws:apprunner:us-east-1:123456789012:service/agent-prod"
    assert arn == expected_arn
    request = driver.apprunner_client.update_service.call_args.kwargs
    assert request["ServiceArn"] == expected_arn
    assert request["SourceConfiguration"] == {
        "ImageRepository": {
            "ImageIdentifier": "image:v2",
            "ImageConfiguration": {
                "Port": "9000",
                "RuntimeEnvironmentVariables": {"MODE": "prod"},
                "RuntimeEnvironmentSecrets": {"KEY": "arn:secret"},
            },
            "ImageRepositoryType": "ECR",
        },
        "AutoDeploymentsEnabled": False,
    }
