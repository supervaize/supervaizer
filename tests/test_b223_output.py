# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check that deployment actions retain their column labels."""

from io import StringIO

from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.commands import plan
from supervaizer.deploy.drivers.base import (
    ActionType,
    DeploymentPlan,
    ResourceAction,
    ResourceType,
)


def test_plan_labels_action_columns(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch.object(
        plan, "console", Console(file=output, width=120, color_system=None)
    )
    deployment_plan = DeploymentPlan(
        platform="cloud-run",
        service_name="catalog",
        environment="staging",
        region="europe-west1",
        target_image="registry/catalog:v2",
        actions=[
            ResourceAction(ResourceType.SERVICE, ActionType.UPDATE, "catalog", "Deploy")
        ],
    )

    plan._display_plan(deployment_plan)

    lines = output.getvalue().splitlines()
    assert any(
        all(label in line for label in ("Type", "Resource", "Action", "Description"))
        for line in lines
    )
