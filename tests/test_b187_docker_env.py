# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import pytest

from supervaizer.deploy.docker import get_container_env


def test_container_env_forwards_configured_log_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOG_LEVEL", "DEBUG")

    environment = get_container_env("development", 8123)

    assert environment["SUPERVAIZER_LOG_LEVEL"] == "DEBUG"
