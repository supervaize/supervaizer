# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the target shown in a deployment plan."""

from io import StringIO

from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.commands import plan
from supervaizer.deploy.drivers.base import DeploymentPlan


def test_plan_summary_identifies_platform_and_region(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch.object(plan, "console", Console(file=output, color_system=None))
    deployment_plan = DeploymentPlan(
        platform="cloud-run",
        service_name="catalog",
        environment="staging",
        region="europe-west1",
        target_image="registry/catalog:v2",
    )

    plan._display_plan(deployment_plan)

    assert "Platform: cloud-run" in output.getvalue()
    assert "Region: europe-west1" in output.getvalue()
