# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import os
from pathlib import Path
from unittest.mock import patch

import pytest
from pytest_mock import MockerFixture
from typer.testing import CliRunner

from supervaizer import cli


@pytest.mark.parametrize(
    ("flag", "shell_value", "expected"),
    [("--persist", "false", "true"), ("--no-persist", "true", "false")],
)
def test_explicit_persistence_flag_overrides_shell(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    flag: str,
    shell_value: str,
    expected: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(cli, "_check_version", return_value=(True, None))
    mocker.patch.object(cli, "_launch_local_fallback")
    monkeypatch.delenv("SUPERVAIZER_SCRIPT_PATH", raising=False)

    with patch.dict(os.environ, {"SUPERVAIZER_PERSISTENCE": shell_value}):
        result = CliRunner().invoke(cli.app, ["start", "--local", flag])
        assert result.exit_code == 0, result.stdout
        assert os.environ["SUPERVAIZER_PERSISTENCE"] == expected
