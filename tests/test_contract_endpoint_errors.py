# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check actionable errors for registered endpoint templates."""

import pytest

from supervaizer.contracts import ControllerEndpoint, resolve_controller_endpoint


def test_missing_endpoint_parameter_names_parameter_and_endpoint() -> None:
    contract = {"endpoints": {"GET_JOB_STATUS": "/jobs/{job_id}"}}

    with pytest.raises(KeyError) as error:
        resolve_controller_endpoint(contract, ControllerEndpoint.GET_JOB_STATUS)

    assert error.value.args == (
        "Missing parameter 'job_id' for controller endpoint 'GET_JOB_STATUS'",
    )
