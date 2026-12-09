# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the errors that help developers fix agent registration."""

import pytest

from supervaizer.agent import Agent
from supervaizer.contracts import build_agent_registration
from supervaizer.data_resource import DataResource


def test_missing_registration_error_identifies_agent_and_builder() -> None:
    with pytest.raises(ValueError) as error:
        Agent(name="Inventory Agent", registration=None)  # type: ignore[arg-type]

    assert str(error.value) == (
        "Agent 'Inventory Agent' requires registration; use build_agent_registration()"
    )


def test_duplicate_resource_error_identifies_agent_and_resource() -> None:
    registration = build_agent_registration(
        agent_slug="inventory-agent",
        display_name="Inventory Agent",
        a2ui_catalog_version="v1",
    )
    resource = DataResource(name="items", fields=[], on_list=list, read_only=True)

    with pytest.raises(ValueError) as error:
        Agent(
            name="Inventory Agent",
            registration=registration,
            data_resources=[resource, resource],
        )

    assert "Duplicate DataResource name 'items' on agent 'Inventory Agent'" in str(
        error.value
    )
