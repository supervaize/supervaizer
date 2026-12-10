# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Deployment CLI failure behavior."""

from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from supervaizer.deploy.cli import deploy_app


@pytest.mark.parametrize("command", ["plan", "up", "down", "status"])
def test_missing_platform_fails_before_deployment(
    command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "supervaizer.deploy.cli.importlib.util.find_spec", lambda _: True
    )
    check_project = Mock()
    monkeypatch.setattr("supervaizer.deploy.cli._check_pyproject_toml", check_project)

    result = CliRunner().invoke(deploy_app, [command, "--name", "service"])

    assert result.exit_code == 1
    assert "--platform is required" in result.output
    assert f"supervaizer deploy {command} --help" in result.output
    check_project.assert_not_called()
