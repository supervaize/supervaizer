# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from supervaizer.contracts import build_agent_registration


def test_registration_preserves_optional_contract_values() -> None:
    registration = build_agent_registration(
        agent_slug="reviewer",
        display_name="Reviewer",
        a2ui_catalog_version="catalog-1",
        ag_ui_version="0.1",
        a2a_transport={"json_rpc": False, "sse": False, "push_notifications": True},
        a2a_external_interop={"inbound_tasks": True, "outbound_delegation": True},
        artifact_types=[{"type": "report", "label": "Report"}],
        rule_checkpoints={"phases": ["before"], "secret_refs": ["job.fields.key"]},
    )
    payload = registration.model_dump(mode="json")

    assert payload["versions"]["ag_ui_version"] == "0.1"
    assert payload["a2a"]["transport"] == {
        "json_rpc": False,
        "sse": False,
        "push_notifications": True,
    }
    assert payload["a2a"]["external_interop"] == {
        "inbound_tasks": True,
        "outbound_delegation": True,
    }
    assert payload["capabilities"]["artifact_types"] == [
        {"type": "report", "label": "Report", "renderer_surface": None}
    ]
    assert payload["capabilities"]["rule_checkpoints"] == {
        "version": 1,
        "phases": ["before"],
        "secret_refs": ["job.fields.key"],
    }
