# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the default deployment plan environment."""

from pytest_mock import MockerFixture

from supervaizer.deploy.commands import plan


def test_plan_defaults_to_dev_environment(mocker: MockerFixture) -> None:
    driver = mocker.Mock()
    driver.check_prerequisites.return_value = []
    mocker.patch.object(plan, "get_supported_platforms", return_value=["cloud-run"])
    mocker.patch.object(plan, "create_driver", return_value=driver)
    mocker.patch.object(plan, "_display_plan")

    plan.plan_deployment("cloud-run", name="service", region="europe-west1")

    assert driver.plan_deployment.call_args.kwargs["environment"] == "dev"
