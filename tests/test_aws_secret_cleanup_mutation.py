# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check warnings during AWS secret cleanup."""

import pytest
from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver, ClientError


@pytest.mark.parametrize(
    ("error_code", "warns"),
    [("ResourceNotFoundException", False), ("AccessDeniedException", True)],
)
def test_secret_cleanup_reports_unexpected_errors(
    mocker: MockerFixture, error_code: str, warns: bool
) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    mocker.patch.object(aws_app_runner, "SECRET_ENV_VARS", ["SUPERVAIZER_API_KEY"])
    warning = mocker.patch.object(aws_app_runner.log, "warning")
    driver = AWSAppRunnerDriver("eu-west-1")
    error = ClientError({"Error": {"Code": error_code}}, "DeleteSecret")
    driver.secrets_client.delete_secret.side_effect = error

    driver._delete_secrets("agent-prod")

    if warns:
        warning.assert_called_once_with(
            f"Failed to delete secret agent-prod-api-key: {error}"
        )
    else:
        warning.assert_not_called()
