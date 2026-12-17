# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The run number of a job call, and the "stale run" answer."""

import json

import pytest
from pydantic import ValidationError

from supervaizer.contracts import ActionRequest, ActionResult, job_run_is_stale

_REQUEST = {
    "request_id": "r1",
    "actor": {"user_id": "u1"},
    "workspace": {"id": "w1", "slug": "acme"},
    "mission_id": "m1",
    "agent_slug": "a1",
    "surface": "job.stop",
    "action": "job.stop",
    "job_id": "j1",
}


@pytest.mark.parametrize(
    ("action", "job_run", "last_started", "highest_stopped", "stale"),
    [
        # (b) a stop or complete of an earlier run
        ("job.stop", 1, 2, 1, True),
        ("job.complete", 1, 2, 1, True),
        ("job.stop", 2, 2, 1, False),
        ("job.complete", 2, 2, None, False),
        ("job.stop", 3, 2, None, False),
        ("job.stop", 0, 2, None, True),  # the number grew by 2
        # (c) a start of a run that is stopped, or older than the running one
        ("job.start", 1, None, 1, True),
        ("job.start", 0, None, 1, True),
        ("job.start", 0, None, 0, True),
        ("job.start", 2, None, 1, False),
        ("job.start", 3, 1, 1, False),  # the number grew by 2
        ("job.start", 2, 3, None, True),
        ("job.start", 3, 3, None, False),  # equal to the running one
        ("job.start", 3, 3, 3, True),
        # (d) a number that is not known
        ("job.start", None, 3, 3, False),
        ("job.stop", None, 3, 3, False),
        ("job.complete", None, 3, 3, False),
        ("job.stop", 1, None, None, False),
        ("job.stop", 1, None, 4, False),
        ("job.start", 1, None, None, False),
        # other actions are never stale
        ("job.sync", 0, 5, 5, False),
    ],
)
def test_job_run_is_stale(
    action: str,
    job_run: int | None,
    last_started: int | None,
    highest_stopped: int | None,
    stale: bool,
) -> None:
    assert job_run_is_stale(action, job_run, last_started, highest_stopped) is stale


class _Controller:
    """The bookkeeping of one job, as in the protocol doc."""

    def __init__(self) -> None:
        self.started: int | None = None
        self.stopped: int | None = None

    def call(self, action: str, job_run: int | None) -> bool:
        """Return whether the call ran."""
        if job_run_is_stale(action, job_run, self.started, self.stopped):
            return False
        if action == "job.start":
            self.started = job_run
        elif job_run is not None:
            self.stopped = max(job_run, -1 if self.stopped is None else self.stopped)
        return True


def test_late_start_and_stop_of_an_older_run_leave_the_new_run_running() -> None:
    job = _Controller()

    assert job.call("job.start", 3)  # the stop of run 2 never arrived
    assert not job.call("job.start", 2)
    assert not job.call("job.stop", 2)
    assert job.call("job.stop", 3)


def test_a_stopped_run_does_not_come_back() -> None:
    job = _Controller()

    assert job.call("job.stop", 3)  # the stop arrives before its start
    assert not job.call("job.start", 3)
    assert job.call("job.start", 4)


def test_a_start_with_no_number_clears_the_kept_start() -> None:
    job = _Controller()
    assert job.call("job.start", 3)

    assert job.call("job.start", None)
    assert job.call("job.stop", 1)


def test_request_job_run_round_trips() -> None:
    request = ActionRequest.model_validate(_REQUEST | {"job_run": 2})

    assert request.job_run == 2
    assert ActionRequest.model_validate_json(request.model_dump_json()).job_run == 2
    assert ActionRequest.model_validate(_REQUEST).job_run is None


def test_request_refuses_a_negative_job_run() -> None:
    with pytest.raises(ValidationError):
        ActionRequest.model_validate(_REQUEST | {"job_run": -1})


def test_stale_answer_is_ok_with_no_effects() -> None:
    result = ActionResult.stale()

    assert result.model_dump(mode="json", exclude_none=True) == {
        "status": "ok",
        "effects": [],
        "stale_run": True,
    }
    assert ActionResult.model_validate_json(result.model_dump_json()).stale_run


def test_stale_run_is_left_out_when_not_set() -> None:
    result = ActionResult(status="ok")

    assert "stale_run" not in result.model_dump()
    assert "stale_run" not in json.loads(result.model_dump_json())
