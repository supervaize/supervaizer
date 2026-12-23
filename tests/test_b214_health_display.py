# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from io import StringIO

from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.health import display_health_results


def test_health_table_identifies_its_columns(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.health.console",
        Console(file=output, color_system=None, width=120),
    )

    display_health_results({})

    rendered = output.getvalue()
    assert "Endpoint" in rendered
    assert "┃ Status ┃" in rendered
    assert "Response Time" in rendered
    assert "Status Code" in rendered
    assert "Error" in rendered
