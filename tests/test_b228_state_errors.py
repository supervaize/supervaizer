# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Verify deployment state write errors remain actionable."""

from pathlib import Path

import pytest

from supervaizer.deploy.state import DeploymentState, StateManager


def test_save_state_reports_and_chains_write_error(tmp_path: Path) -> None:
    manager = StateManager(tmp_path)
    manager.state_file.mkdir()
    state = DeploymentState(
        service_name="service",
        platform="cloud-run",
        environment="dev",
        region="region",
        image_tag="image:latest",
    )

    with pytest.raises(RuntimeError, match="Failed to save deployment state") as error:
        manager.save_state(state)

    assert isinstance(error.value.__cause__, IsADirectoryError)
    assert str(manager.state_file) in str(error.value)
