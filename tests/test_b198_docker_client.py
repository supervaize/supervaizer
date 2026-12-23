# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from unittest.mock import patch

import pytest

from supervaizer.deploy.docker import DockerManager


def test_push_without_client_explains_how_to_enable_docker() -> None:
    manager = DockerManager(require_docker=False)

    with (
        patch("supervaizer.deploy.docker.log") as log,
        pytest.raises(RuntimeError) as caught,
    ):
        manager.push_image("agent:latest")

    assert str(caught.value) == (
        "Docker client not available. Initialize DockerManager with require_docker=True"
    )
    log.info.assert_not_called()
