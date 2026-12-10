# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the identity used for an App Runner service update."""

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_update_targets_service_in_the_current_aws_account(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("eu-west-1", "account")
    mocker.patch.object(driver, "_get_account_id", return_value="123456789012")

    arn = driver._create_or_update_service("agent-prod", "image:v2", 9000, {}, {})

    expected = "arn:aws:apprunner:eu-west-1:123456789012:service/agent-prod"
    assert arn == expected
    assert (
        driver.apprunner_client.update_service.call_args.kwargs["ServiceArn"]
        == expected
    )
    driver.apprunner_client.create_service.assert_not_called()
