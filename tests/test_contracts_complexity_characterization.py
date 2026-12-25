# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import pytest
from pydantic import ValidationError

from supervaizer.contracts import (
    SetupFieldDefinition,
    build_agent_registration,
)


def test_unknown_field_types_use_string_rules() -> None:
    field = SetupFieldDefinition.model_validate({
        "id": "agent_format",
        "label": "Agent format",
        "type": "agent_specific",
        "validation": {"min_length": 3, "pattern": "^[a-z]+$"},
    })

    assert field.validation is not None
    assert field.validation.min_length == 3
    with pytest.raises(
        ValidationError, match=r"does not accept validation rules \['min'\]"
    ):
        SetupFieldDefinition.model_validate({
            "id": "agent_format",
            "label": "Agent format",
            "type": "agent_specific",
            "validation": {"min": 1},
        })


def test_derived_action_collision_keeps_the_first_derived_metadata() -> None:
    """A bare declared id adopts the first generated action's scope and order."""
    registration = build_agent_registration(
        agent_slug="contacts-agent",
        display_name="Contacts agent",
        a2ui_catalog_version="test.0",
        actions=["resource.contacts.list"],
        resources=[
            {
                "id": "contacts",
                "label": "Workspace contacts",
                "scope": "workspace",
                "operations": ["list"],
            },
            {
                "id": "contacts",
                "label": "Mission contacts",
                "scope": "mission",
                "operations": ["list"],
            },
        ],
    )

    assert [
        (action.id, action.mutating, action.scope)
        for action in registration.capabilities.actions
    ] == [("resource.contacts.list", True, "workspace")]
