# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check the public checkpoint action contract."""

import pytest
from pydantic import ValidationError

from supervaizer.contracts import AgentCapabilities


def test_checkpoint_adds_resume_without_removing_declared_actions() -> None:
    capabilities = AgentCapabilities.model_validate({
        "rule_checkpoints": {"phases": ["before"]},
        "actions": [{"id": "custom.action"}],
    })

    assert [action.id for action in capabilities.actions] == [
        "custom.action",
        "rule.checkpoint.resume",
    ]


def test_checkpoint_does_not_duplicate_declared_resume_action() -> None:
    capabilities = AgentCapabilities.model_validate({
        "rule_checkpoints": {"phases": ["before"]},
        "actions": [{"id": "rule.checkpoint.resume"}],
    })

    assert [action.id for action in capabilities.actions] == ["rule.checkpoint.resume"]


def test_generated_resume_action_requires_write_access() -> None:
    capabilities = AgentCapabilities.model_validate({
        "rule_checkpoints": {"phases": ["before"]},
    })

    assert len(capabilities.actions) == 1
    action = capabilities.actions[0]
    assert action.id == "rule.checkpoint.resume"
    assert action.mutating is True
    assert action.scope == "job"


def test_scheduled_start_requires_job_start_action() -> None:
    with pytest.raises(ValidationError, match="scheduled_start requires"):
        AgentCapabilities.model_validate({
            "scheduled_start": True,
            "actions": [{"id": "job.stop"}],
        })


def test_scheduled_start_accepts_declared_job_start_action() -> None:
    capabilities = AgentCapabilities.model_validate({
        "scheduled_start": True,
        "actions": [{"id": "job.stop"}, {"id": "job.start"}],
    })

    assert capabilities.scheduled_start is True
    assert [action.id for action in capabilities.actions] == ["job.stop", "job.start"]
