# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import shlex

from supervaizer.account_service import _event_curl


def test_event_curl_keeps_multiple_headers_as_separate_arguments() -> None:
    command = _event_curl(
        "https://studio.example.test/events",
        {"Content-Type": "application/json", "Authorization": "Bearer credential"},
    )

    assert shlex.split(command) == [
        "curl",
        "-X",
        "POST",
        "https://studio.example.test/events",
        "-H",
        "Content-Type: application/json",
        "-H",
        "Authorization: Bearer ***",
    ]
