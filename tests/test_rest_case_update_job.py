# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from unittest.mock import MagicMock, call

import pytest
from fastapi import HTTPException

from supervaizer import routes


def test_case_update_uses_in_memory_job(monkeypatch: pytest.MonkeyPatch) -> None:
    job = object()
    registry = MagicMock()
    registry.get_job.return_value = job
    monkeypatch.setattr(routes, "Jobs", lambda: registry)

    assert routes._get_case_update_job("job-1") is job
    registry.get_job.assert_called_once_with("job-1", include_persisted=False)


def test_case_update_loads_persisted_job(monkeypatch: pytest.MonkeyPatch) -> None:
    job = object()
    registry = MagicMock()
    registry.get_job.side_effect = [None, job]
    monkeypatch.setattr(routes, "Jobs", lambda: registry)

    assert routes._get_case_update_job("job-2") is job
    assert registry.get_job.call_args_list == [
        call("job-2", include_persisted=False),
        call("job-2", include_persisted=True),
    ]


def test_case_update_rejects_missing_job(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = MagicMock()
    registry.get_job.return_value = None
    monkeypatch.setattr(routes, "Jobs", lambda: registry)

    with pytest.raises(HTTPException) as error:
        routes._get_case_update_job("missing-job")

    assert error.value.status_code == 404
    assert error.value.detail == "Job with ID missing-job not found §SRCCWU01"
    assert registry.get_job.call_args_list == [
        call("missing-job", include_persisted=False),
        call("missing-job", include_persisted=True),
    ]
