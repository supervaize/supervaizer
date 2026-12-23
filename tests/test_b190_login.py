# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Tests for environment file access during device login."""

from pathlib import Path

import pytest

from supervaizer import studio_login


@pytest.mark.parametrize("existing", [True, False])
def test_unwritable_environment_target_reports_its_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    target = tmp_path / "studio.env"
    if existing:
        target.write_text("OTHER=value\n", encoding="utf-8")
    checked = target if existing else tmp_path
    monkeypatch.setattr(studio_login.os, "access", lambda path, mode: path != checked)

    message = "Cannot write to" if existing else "Cannot create"
    with pytest.raises(studio_login.StudioLoginError) as error:
        studio_login.ensure_env_file_writable(target)

    assert str(error.value) == f"{message} {target}."
