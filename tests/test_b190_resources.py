# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from typing import Any

from supervaizer.account import Account
from supervaizer.data_resource import DataResource
from supervaizer.parameter import ParametersSetup
from tests.test_routes import _make_data_resource_server


def test_resource_crud_openapi_operation_ids(
    account_fixture: Account,
    agent_registration_fixture: dict[str, Any],
    parameters_setup_fixture: ParametersSetup,
) -> None:
    resource = DataResource(
        name="items",
        on_list=list,
        on_get=lambda item_id: {"id": item_id},
        on_create=lambda data: {**data, "id": "1"},
        on_update=lambda item_id, data: {**data, "id": item_id},
        on_delete=lambda item_id: True,
    )
    server, agent = _make_data_resource_server(
        account_fixture, agent_registration_fixture, parameters_setup_fixture, resource
    )
    paths = server.app.openapi()["paths"]
    collection = paths[f"/api/agents/{agent.slug}/data/items/"]
    item = paths[f"/api/agents/{agent.slug}/data/items/{{item_id}}"]

    assert collection["get"]["operationId"] == f"{agent.slug}_items_list"
    assert collection["post"]["operationId"] == f"{agent.slug}_items_create"
    assert item["get"]["operationId"] == f"{agent.slug}_items_get"
    assert item["put"]["operationId"] == f"{agent.slug}_items_update"
    assert item["delete"]["operationId"] == f"{agent.slug}_items_delete"
