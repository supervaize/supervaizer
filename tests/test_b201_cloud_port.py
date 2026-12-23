# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the port sent to Cloud Run."""

from typing import cast
from unittest.mock import Mock

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import cloud_run
from supervaizer.deploy.drivers.cloud_run import CloudRunDriver


def test_cloud_run_service_uses_requested_container_port(mocker: MockerFixture) -> None:
    mocker.patch.object(cloud_run, "GOOGLE_CLOUD_AVAILABLE", True)
    mocker.patch.object(cloud_run, "run_v2")
    mocker.patch.object(cloud_run, "secretmanager")
    mocker.patch.object(cloud_run, "artifactregistry_v1")
    driver = CloudRunDriver("us-central1", "project-1")

    driver._create_or_update_service("agent-dev", "image:tag", 9090, {}, {})

    request = cast(Mock, driver.run_client).update_service.call_args.kwargs["request"]
    container = request["service"]["template"]["containers"][0]
    assert container["ports"] == [{"container_port": 9090}]
