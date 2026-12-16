# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Observable results from deployment utility functions."""

from io import StringIO
from unittest.mock import Mock

from rich.console import Console

from supervaizer.deploy.utils import display_service_target, prerequisites_met


def test_missing_prerequisites_are_reported() -> None:
    output = StringIO()
    console = Console(file=output, force_terminal=False, width=100)
    driver = Mock()
    driver.check_prerequisites.return_value = ["Install provider CLI", "Log in"]

    assert prerequisites_met(driver, console) is False
    assert "Prerequisites not met:" in output.getvalue()
    assert "Install provider CLI" in output.getvalue()
    assert "Log in" in output.getvalue()


def test_satisfied_prerequisites_allow_deployment() -> None:
    output = StringIO()
    console = Console(file=output, force_terminal=False)
    driver = Mock()
    driver.check_prerequisites.return_value = []

    assert prerequisites_met(driver, console) is True
    assert output.getvalue() == ""


def test_service_coordinates_include_optional_values() -> None:
    output = StringIO()
    console = Console(file=output, force_terminal=False, width=100)

    display_service_target(
        console, "orders", "staging", "eu-west-1", "project-42", port=8080
    )

    assert output.getvalue().splitlines() == [
        "Service name: orders",
        "Environment: staging",
        "Region: eu-west-1",
        "Port: 8080",
        "Project ID: project-42",
    ]
