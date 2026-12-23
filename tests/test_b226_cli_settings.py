# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check precedence of CLI settings over shell settings."""

from pathlib import Path

import pytest
from pytest_mock import MockerFixture
from typer.testing import CliRunner

from supervaizer import cli


def test_explicit_log_level_overrides_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUPERVAIZER_LOG_LEVEL", "WARNING")
    monkeypatch.delenv("SUPERVAIZER_SCRIPT_PATH", raising=False)
    mocker.patch.object(cli, "_check_version", return_value=(True, None))
    launch = mocker.patch.object(cli, "_launch_local_fallback")

    result = CliRunner().invoke(cli.app, ["start", "--local", "--log-level", "DEBUG"])

    assert result.exit_code == 0, result.stdout
    assert launch.call_args.args[-1] == "DEBUG"
