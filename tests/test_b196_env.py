# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import pytest

from supervaizer.deploy.docker import get_container_env


@pytest.mark.parametrize("log_level", [None, ""])
def test_container_defaults_to_info_for_unset_or_empty_log_level(
    monkeypatch: pytest.MonkeyPatch, log_level: str | None
) -> None:
    if log_level is None:
        monkeypatch.delenv("SUPERVAIZER_LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("SUPERVAIZER_LOG_LEVEL", log_level)

    assert get_container_env("development", 8123)["SUPERVAIZER_LOG_LEVEL"] == "INFO"
