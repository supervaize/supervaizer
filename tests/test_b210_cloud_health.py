# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check Cloud Run health-check configuration."""

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import cloud_run
from supervaizer.deploy.drivers.cloud_run import CloudRunDriver


def test_health_check_forwards_the_requested_timeout(mocker: MockerFixture) -> None:
    mocker.patch.object(cloud_run, "GOOGLE_CLOUD_AVAILABLE", True)
    mocker.patch.object(cloud_run, "run_v2")
    mocker.patch.object(cloud_run, "secretmanager")
    mocker.patch.object(cloud_run, "artifactregistry_v1")
    driver = CloudRunDriver("us-central1", "project-1")
    enhanced = mocker.patch.object(driver, "verify_health_enhanced", return_value=True)

    assert driver.verify_health("https://agent.example.com", timeout=17) is True

    enhanced.assert_called_once_with("https://agent.example.com", timeout=17)
