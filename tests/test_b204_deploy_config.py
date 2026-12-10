# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check configuration passed when updating an App Runner service."""

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_service_update_preserves_instance_and_health_configuration(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("us-east-1", "account")
    mocker.patch.object(driver, "_get_account_id", return_value="123456789012")

    driver._create_or_update_service("agent-prod", "image:v2", 9000, {}, {})

    request = driver.apprunner_client.update_service.call_args.kwargs
    assert request["InstanceConfiguration"] == {"Cpu": "0.25 vCPU", "Memory": "0.5 GB"}
    assert request["HealthCheckConfiguration"] == {
        "Protocol": "HTTP",
        "Path": "/.well-known/health",
        "Interval": 10,
        "Timeout": 5,
        "HealthyThreshold": 1,
        "UnhealthyThreshold": 5,
    }
