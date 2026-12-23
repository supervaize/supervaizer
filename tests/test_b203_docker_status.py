# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from unittest.mock import Mock, call, patch

from supervaizer.deploy.docker import DockerManager


def test_push_reports_each_registry_status_and_forwards_authentication() -> None:
    manager = DockerManager(require_docker=False)
    client = Mock()
    manager.client = client
    auth = {"username": "user", "password": "test-password"}
    client.images.push.return_value = iter([
        {"status": "Preparing"},
        {"progress": "50%"},
        {"status": "Pushed"},
    ])

    with patch("supervaizer.deploy.docker.log") as log:
        manager.push_image("registry.example/agent:v1", auth)

    client.images.push.assert_called_once_with(
        "registry.example/agent:v1", stream=True, decode=True, auth_config=auth
    )
    assert log.debug.call_args_list == [
        call("Push status: Preparing"),
        call("Push status: Pushed"),
    ]
