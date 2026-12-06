# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import uuid
from typing import TYPE_CHECKING

import pytest
from pytest_mock import MockerFixture

from supervaizer.job import Job
from supervaizer.job_service import (
    service_job_finished,
)
from supervaizer.lifecycle import EntityStatus

if TYPE_CHECKING:
    from supervaizer.agent import Agent
    from supervaizer.job import JobContext
    from supervaizer.server import Server


def test_service_job_finished(server_fixture: "Server", mocker: MockerFixture) -> None:
    """Test service_job_finished function correctly sends the JobFinishedEvent."""
    # Create a mock job
    mock_job = mocker.MagicMock(spec=Job)
    mock_job.id = str(uuid.uuid4())

    # Mock JobFinishedEvent
    mock_event = mocker.MagicMock()
    mock_event_class = mocker.patch("supervaizer.job_service.JobFinishedEvent")
    mock_event_class.return_value = mock_event

    # Mock account send_event to avoid actual API calls
    mock_send_event = mocker.patch(
        "supervaizer.account_service.send_event_sync", return_value=None
    )

    # Call the function
    service_job_finished(job=mock_job, server=server_fixture)

    # Assert JobFinishedEvent was created correctly
    mock_event_class.assert_called_once_with(
        job=mock_job,
        account=server_fixture.supervisor_account,
    )

    # Assert the event was sent to the account
    mock_send_event.assert_called_once()


def test_service_job_finished_without_account(
    server_fixture: "Server", mocker: MockerFixture
) -> None:
    """Test service_job_finished is a no-op when no account is defined."""
    # Create a mock job
    mock_job = mocker.MagicMock(spec=Job)
    mock_job.id = str(uuid.uuid4())
    mock_event_class = mocker.patch("supervaizer.job_service.JobFinishedEvent")
    mock_send_event = mocker.patch(
        "supervaizer.account_service.send_event_sync", return_value=None
    )

    # Remove supervisor account
    server_fixture.supervisor_account = None

    service_job_finished(job=mock_job, server=server_fixture)

    mock_event_class.assert_not_called()
    mock_send_event.assert_not_called()


def test_finished_job_sends_its_event_with_job_as_sender(
    server_fixture: "Server", job_fixture: Job, mocker: MockerFixture
) -> None:
    send = mocker.patch("supervaizer.account_service.send_event_sync")

    service_job_finished(job=job_fixture, server=server_fixture)

    send.assert_called_once()
    account, sender, event = send.call_args.args
    assert account is server_fixture.supervisor_account
    assert sender is job_fixture
    assert event.source == {"job": job_fixture.id}
    assert event.details == job_fixture.registration_info
