# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from io import StringIO
from pathlib import Path

import pytest
from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.commands.clean import clean_docker_artifacts


def test_docker_cleanup_previews_logs_as_a_directory_before_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    logs = tmp_path / ".deployment" / "logs"
    logs.mkdir(parents=True)
    (logs / "server.log").write_text("log")
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.clean.console",
        Console(file=output, color_system=None, width=200),
    )
    mocker.patch("supervaizer.deploy.commands.clean.Confirm.ask", return_value=False)

    clean_docker_artifacts(verbose=True)

    assert "📁 logs/" in output.getvalue()
    assert (logs / "server.log").read_text() == "log"
