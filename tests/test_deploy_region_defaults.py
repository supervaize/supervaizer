# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Deployment region defaults for each supported provider."""

import pytest

from supervaizer.deploy.utils import get_default_region


@pytest.mark.parametrize(
    ("platform", "region"),
    [
        ("cloud-run", "us-central1"),
        ("aws-app-runner", "us-east-1"),
        ("do-app-platform", "nyc3"),
        ("unknown", "us-central1"),
    ],
)
def test_provider_default_region(platform: str, region: str) -> None:
    assert get_default_region(platform) == region
