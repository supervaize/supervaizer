# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from unittest.mock import call

import httpx
from pytest_mock import MockerFixture

from supervaizer.deploy.health import HealthCheckConfig, HealthVerifier


def test_retry_diagnostics_use_one_based_attempt_numbers(mocker: MockerFixture) -> None:
    client = mocker.patch("supervaizer.deploy.health.httpx.Client")
    client.return_value.__enter__.return_value.get.return_value = httpx.Response(503)
    mocker.patch("supervaizer.deploy.health.time.sleep")
    debug = mocker.patch("supervaizer.deploy.health.log.debug")
    config = HealthCheckConfig(max_retries=3, base_delay=0.5)

    HealthVerifier(config).verify_health("https://service.test")

    assert debug.call_args_list == [
        call("Health check attempt 1 failed, retrying in 0.5s"),
        call("Health check attempt 2 failed, retrying in 1.0s"),
    ]
