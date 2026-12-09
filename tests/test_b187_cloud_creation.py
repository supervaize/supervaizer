# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the Cloud Run first-deployment request."""

from typing import cast
from unittest.mock import Mock

from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import cloud_run
from supervaizer.deploy.drivers.cloud_run import CloudRunDriver


def test_first_deployment_allows_a_missing_service(mocker: MockerFixture) -> None:
    mocker.patch.object(cloud_run, "GOOGLE_CLOUD_AVAILABLE", True)
    mocker.patch.object(cloud_run, "run_v2")
    mocker.patch.object(cloud_run, "secretmanager")
    mocker.patch.object(cloud_run, "artifactregistry_v1")
    driver = CloudRunDriver("us-central1", "project-1")
    client = cast(Mock, driver.run_client)

    driver._create_or_update_service("agent-dev", "image:tag", 8080, {}, {})

    request = client.update_service.call_args.kwargs["request"]
    assert request["allow_missing"] is True
    assert request["service"]["name"] == (
        "projects/project-1/locations/us-central1/services/agent-dev"
    )
