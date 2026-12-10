# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the deployment plan presented to the user."""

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


def test_plan_shows_resource_changes_and_masks_secrets(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch.object(
        plan, "console", Console(file=output, width=200, color_system=None)
    )
    driver = mocker.Mock()
    driver.check_prerequisites.return_value = []
    driver.plan_deployment.return_value = DeploymentPlan(
        platform="cloud-run",
        service_name="catalog",
        environment="staging",
        region="europe-west1",
        target_image="registry/catalog:v2",
        current_image="registry/catalog:v1",
        current_url="https://catalog.example",
        actions=[
            ResourceAction(
                ResourceType.SERVICE,
                ActionType.UPDATE,
                "catalog-service-resource",
                "Deploy new revision",
            )
        ],
        target_env_vars={"LOG_LEVEL": "info"},
        target_secrets={"API_TOKEN": "private-token-value"},
    )
    mocker.patch.object(plan, "create_driver", return_value=driver)

    plan.plan_deployment("cloud-run", "catalog", "staging", "europe-west1")

    text = output.getvalue()
    assert "Deployment Plan for catalog-staging" in text
    assert "Target Image: registry/catalog:v2" in text
    assert "Current Image: registry/catalog:v1" in text
    assert "Current URL: https://catalog.example" in text
    assert "service" in text
    assert "catalog-service-resource" in text
    assert "update" in text
    assert "Deploy new revision" in text
    assert "LOG_LEVEL=info" in text
    assert "API_TOKEN=***" in text
    assert "private-token-value" not in text


def test_plan_reports_when_no_actions_are_required(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch.object(
        plan, "console", Console(file=output, width=200, color_system=None)
    )
    driver = mocker.Mock()
    driver.check_prerequisites.return_value = []
    driver.plan_deployment.return_value = DeploymentPlan(
        platform="cloud-run",
        service_name="catalog",
        environment="staging",
        region="europe-west1",
        target_image="registry/catalog:v2",
    )
    mocker.patch.object(plan, "create_driver", return_value=driver)

    plan.plan_deployment("cloud-run", "catalog", "staging", "europe-west1")

    assert "No actions required" in output.getvalue()
