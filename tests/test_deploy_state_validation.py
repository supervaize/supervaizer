# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check deployment state validation for supported targets."""

from pathlib import Path

import pytest

from supervaizer.deploy.state import DeploymentState, StateManager


def make_state(**changes: str) -> DeploymentState:
    values = {
        "service_name": "service",
        "platform": "cloud-run",
        "environment": "dev",
        "region": "region",
        "image_tag": "image:latest",
    }
    return DeploymentState(**(values | changes))


@pytest.mark.parametrize("platform", ["cloud-run", "aws-app-runner", "do-app-platform"])
@pytest.mark.parametrize("environment", ["dev", "staging", "prod"])
def test_supported_deployment_targets_are_valid(
    tmp_path: Path, platform: str, environment: str
) -> None:
    state = make_state(platform=platform, environment=environment)

    assert StateManager(tmp_path).validate_state(state)


@pytest.mark.parametrize(
    "field", ["service_name", "platform", "environment", "image_tag"]
)
def test_empty_required_deployment_fields_are_invalid(
    tmp_path: Path, field: str
) -> None:
    state = make_state(**{field: ""})

    assert not StateManager(tmp_path).validate_state(state)
