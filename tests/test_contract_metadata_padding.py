# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Tests for mission metadata header padding."""

import pytest

from supervaizer.contracts import decode_mission_metadata_header


def test_mission_metadata_rejects_excess_padding() -> None:
    # e30= encodes an empty JSON object; an extra padding character is invalid.
    with pytest.raises(ValueError, match="not base64url-encoded UTF-8 JSON"):
        decode_mission_metadata_header("e30==")
