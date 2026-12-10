# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from typing import Any

import pytest

from supervaizer.account import Account
from supervaizer.data_resource import DataResource
from supervaizer.parameter import ParametersSetup
from tests.test_routes import _make_data_resource_server


@pytest.mark.parametrize("importable", [False, True])
def test_import_route_requires_importable_flag(
    account_fixture: Account,
    agent_registration_fixture: dict[str, Any],
    parameters_setup_fixture: ParametersSetup,
    importable: bool,
) -> None:
    resource = DataResource(
        name="items",
        on_list=list,
        on_create=lambda data: {**data, "id": "1"},
        on_import=lambda records: {"imported": len(records)},
        importable=importable,
    )
    server, agent = _make_data_resource_server(
        account_fixture, agent_registration_fixture, parameters_setup_fixture, resource
    )

    path = f"/api/agents/{agent.slug}/data/items/import/"
    assert (path in server.app.openapi()["paths"]) is importable
