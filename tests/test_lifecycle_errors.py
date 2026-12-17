# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import logging
from types import SimpleNamespace

import pytest

from supervaizer.lifecycle import EntityLifecycle, EntityStatus


def test_invalid_transition_reports_entity_and_statuses(
    caplog: pytest.LogCaptureFixture,
) -> None:
    entity = SimpleNamespace(
        status=EntityStatus.STOPPED, finished_at=None, id="job-1", name="Example"
    )

    with caplog.at_level(logging.WARNING, logger="supervaizer.lifecycle"):
        success, error = EntityLifecycle.transition(entity, EntityStatus.COMPLETED)

    assert success is False
    assert error == (
        "Invalid transition: EntityStatus.STOPPED → EntityStatus.COMPLETED "
        "for SimpleNamespace job-1 (Example)"
    )
    # The name is free text (a case name can hold customer data): not in the log.
    assert caplog.messages == [error.removesuffix(" (Example)")]
    assert entity.status == EntityStatus.STOPPED
