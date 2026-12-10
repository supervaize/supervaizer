# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Verify CLI environment-file values that contain equals signs."""

import os
from pathlib import Path

import pytest

from supervaizer.cli import _load_environment_file


def test_environment_file_preserves_equals_in_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / "controller.env"
    env_file.write_text("B205_CLI_VALUE=first=second\n")
    monkeypatch.delenv("B205_CLI_VALUE", raising=False)

    _load_environment_file(str(env_file))

    assert os.environ["B205_CLI_VALUE"] == "first=second"
