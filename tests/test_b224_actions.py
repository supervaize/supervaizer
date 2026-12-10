# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from io import StringIO
from pathlib import Path

from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.commands import down


def test_down_shows_complete_target_before_confirmation(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    output = StringIO()
    mocker.patch.object(down, "console", Console(file=output, width=200))
    create_driver = mocker.patch.object(down, "create_driver")

    prompts: list[tuple[str, str]] = []

    def decline(prompt: str) -> bool:
        prompts.append((prompt, output.getvalue()))
        return False

    mocker.patch.object(down.Confirm, "ask", side_effect=decline)

    down.deploy_down(
        "cloud-run",
        "billing",
        "production",
        "europe-west1",
        "project-123",
        source_dir=tmp_path,
    )

    assert len(prompts) == 1
    prompt, preview = prompts[0]
    for target in ("cloud-run", "billing", "production", "europe-west1", "project-123"):
        assert target in preview
    assert "billing-production" in prompt
    create_driver.assert_not_called()
