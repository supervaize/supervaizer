# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import pytest

from supervaizer.common import is_local_mode


def test_local_mode_enabled_by_true(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")

    assert is_local_mode() is True


def test_local_mode_disabled_when_setting_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)

    assert is_local_mode() is False


def test_local_mode_accepts_uppercase_true(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "TRUE")

    assert is_local_mode() is True
