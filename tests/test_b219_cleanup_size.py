# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from io import StringIO
from pathlib import Path

from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.commands.clean import clean_deployment


def test_cleanup_reports_size_of_large_deployment(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    deployment = tmp_path / "deployment"
    deployment.mkdir()
    with (deployment / "image.tar").open("wb") as artifact:
        artifact.truncate(100 * 1024 * 1024)
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.clean.console", Console(file=output, width=200)
    )

    clean_deployment(deployment, force=True)

    assert "Summary: 1 files, 100.00 MB" in output.getvalue()
    assert "Space freed: 100.00 MB" in output.getvalue()
    assert not deployment.exists()
