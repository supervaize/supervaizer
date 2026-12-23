# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Verify environment-file comment handling."""

import os
from pathlib import Path

import pytest

from supervaizer.cli import _load_environment_file


def test_comment_with_assignment_is_not_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / "controller.env"
    env_file.write_text("# B211_COMMENTED=ignored\nB211_ACTIVE=loaded\n")
    monkeypatch.delenv("# B211_COMMENTED", raising=False)
    monkeypatch.delenv("B211_ACTIVE", raising=False)

    _load_environment_file(str(env_file))

    assert "# B211_COMMENTED" not in os.environ
    assert os.environ["B211_ACTIVE"] == "loaded"
