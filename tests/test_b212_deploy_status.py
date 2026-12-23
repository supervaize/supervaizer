# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from io import StringIO

import pytest
from rich.console import Console

from supervaizer.deploy.commands import status
from supervaizer.deploy.drivers.base import DeploymentResult


def test_live_service_url_has_its_own_value(monkeypatch: pytest.MonkeyPatch) -> None:
    output = StringIO()
    monkeypatch.setattr(status, "console", Console(file=output, width=100))
    service_url = "https://agent.example"

    status._display_service_status(
        DeploymentResult(success=True, service_url=service_url)
    )

    row = next(line for line in output.getvalue().splitlines() if "Service URL" in line)
    assert row.split("│")[2].strip() == service_url
