# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Verify the environment passed to a deployed controller."""

from supervaizer.deploy.commands.up import build_service_env


def test_service_environment_preserves_selected_environment() -> None:
    variables, _ = build_service_env("staging", 8080, {})

    assert variables["SUPERVAIZER_ENVIRONMENT"] == "staging"
