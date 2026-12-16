# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from io import StringIO

import pytest
from rich.console import Console

from supervaizer.deploy.commands import status
from supervaizer.deploy.state import DeploymentState


@pytest.mark.parametrize("api_generated,rsa_generated", [(True, False), (False, True)])
def test_local_status_shows_each_key_generation_result(
    monkeypatch: pytest.MonkeyPatch, api_generated: bool, rsa_generated: bool
) -> None:
    output = StringIO()
    monkeypatch.setattr(status, "console", Console(file=output, width=100))
    state = DeploymentState(
        service_name="service",
        platform="cloud-run",
        environment="dev",
        region="region",
        image_tag="image",
        api_key_generated=api_generated,
        rsa_key_generated=rsa_generated,
    )

    status._display_state(state)

    lines = output.getvalue().splitlines()
    api_row = next(line for line in lines if "API Key Generated" in line)
    rsa_row = next(line for line in lines if "RSA Key Generated" in line)
    assert api_row.split("│")[2].strip() == str(api_generated)
    assert rsa_row.split("│")[2].strip() == str(rsa_generated)
