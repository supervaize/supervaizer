# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from typing import Any

import pytest
from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


@pytest.mark.parametrize("has_environment", [False, True])
def test_public_url_update_preserves_source_configuration(
    mocker: MockerFixture, has_environment: bool
) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("us-east-1", "account")
    image_config = {"Port": "9000", "RuntimeEnvironmentSecrets": {"KEY": "arn:key"}}
    if has_environment:
        image_config["RuntimeEnvironmentVariables"] = {"MODE": "prod"}
    source: dict[str, Any] = {
        "AutoDeploymentsEnabled": False,
        "ImageRepository": {
            "ImageIdentifier": "image:latest",
            "ImageRepositoryType": "ECR",
            "ImageConfiguration": image_config,
        },
    }
    driver.apprunner_client.describe_service.return_value = {
        "Service": {"SourceConfiguration": source}
    }

    driver._set_public_url("arn:service", "https://app.aws")

    driver.apprunner_client.describe_service.assert_called_once_with(
        ServiceArn="arn:service"
    )
    expected_environment = {"SUPERVAIZER_PUBLIC_URL": "https://app.aws"}
    if has_environment:
        expected_environment["MODE"] = "prod"
    driver.apprunner_client.update_service.assert_called_once_with(
        ServiceArn="arn:service",
        SourceConfiguration={
            **source,
            "ImageRepository": {
                **source["ImageRepository"],
                "ImageConfiguration": {
                    **image_config,
                    "RuntimeEnvironmentVariables": expected_environment,
                },
            },
        },
    )
