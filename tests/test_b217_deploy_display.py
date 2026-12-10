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


def test_down_shows_saved_deployment_before_confirmation(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    output = StringIO()
    mocker.patch.object(down, "console", Console(file=output, color_system=None))
    state = mocker.Mock(
        service_url="https://service.example",
        image_tag="registry.example/app:v7",
        status="running",
    )
    manager = mocker.patch.object(down, "StateManager").return_value
    manager.load_state.return_value = state
    driver_factory = mocker.patch.object(down, "create_driver")

    displayed_at_prompt: list[str] = []

    def cancel(prompt: str) -> bool:
        displayed_at_prompt.append(output.getvalue())
        return False

    mocker.patch.object(down.Confirm, "ask", side_effect=cancel)
    down.deploy_down("cloud-run", "service", "production", source_dir=tmp_path)

    assert len(displayed_at_prompt) == 1
    assert "Service URL: https://service.example" in displayed_at_prompt[0]
    assert "Image Tag: registry.example/app:v7" in displayed_at_prompt[0]
    assert "Status: running" in displayed_at_prompt[0]
    driver_factory.assert_not_called()
