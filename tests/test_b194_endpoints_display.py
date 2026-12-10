# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from io import StringIO

from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.health import (
    HealthCheckResult,
    HealthStatus,
    display_health_results,
)


def test_health_report_distinguishes_healthy_and_unhealthy_status_colors(
    mocker: MockerFixture,
) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.health.console",
        Console(
            file=output,
            force_terminal=True,
            color_system="standard",
            no_color=False,
            width=120,
        ),
    )
    results = {
        "/ready": HealthCheckResult(status=HealthStatus.HEALTHY, response_time=0.1),
        "/failed": HealthCheckResult(status=HealthStatus.UNHEALTHY, response_time=0.0),
    }

    display_health_results(results)

    assert "\x1b[32mhealthy\x1b[0m" in output.getvalue()
    assert "\x1b[31munhealthy\x1b[0m" in output.getvalue()
