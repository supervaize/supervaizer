# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import base64

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import AWSAppRunnerDriver


def test_registry_auth_preserves_colons_in_password(mocker: MockerFixture) -> None:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("eu-west-1", "account")
    token = base64.b64encode(b"AWS:part-one:part-two").decode()
    driver.ecr_client.get_authorization_token.return_value = {
        "authorizationData": [{"authorizationToken": token}]
    }

    assert driver.registry_auth() == {
        "username": "AWS",
        "password": "part-one:part-two",
    }
