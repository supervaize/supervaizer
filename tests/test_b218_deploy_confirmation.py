# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from collections.abc import Callable
from io import StringIO
from pathlib import Path

import pytest
from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.commands.clean import (
    clean_deployment,
    clean_docker_artifacts,
    clean_state_only,
)


@pytest.mark.parametrize(
    ("cleanup", "warnings"),
    [
        (
            clean_deployment,
            (
                "permanently delete all deployment artifacts",
                "Deployment state",
                "Configuration files",
            ),
        ),
        (
            clean_docker_artifacts,
            (
                "delete Docker-related files only",
                "Deployment state and configuration will be preserved",
            ),
        ),
        (
            clean_state_only,
            (
                "delete deployment state only",
                "Generated Docker files will be preserved",
                "redeploy to recreate the state",
            ),
        ),
    ],
)
def test_cleanup_explains_scope_before_requesting_confirmation(
    cleanup: Callable[..., None],
    warnings: tuple[str, ...],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    deployment = tmp_path / ".deployment"
    deployment.mkdir()
    (deployment / "Dockerfile").write_text("image")
    (deployment / "state.json").write_text("state")
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.clean.console", Console(file=output, width=200)
    )

    def decline_after_checking_warnings(prompt: str) -> bool:
        for warning in warnings:
            assert warning in output.getvalue()
        return False

    confirm = mocker.patch(
        "supervaizer.deploy.commands.clean.Confirm.ask",
        side_effect=decline_after_checking_warnings,
    )

    cleanup()

    confirm.assert_called_once()
    assert (deployment / "Dockerfile").exists()
    assert (deployment / "state.json").exists()
