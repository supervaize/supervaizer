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

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from supervaizer import (
    Account,
    Agent,
    AgentRegisterEvent,
    Case,
    CaseNodeUpdate,
    CaseStartEvent,
    CaseUpdateEvent,
    Event,
    EventType,
    JobFinishedEvent,
    JobStartConfirmationEvent,
    Server,
    ServerRegisterEvent,
)
from supervaizer.job import Job, JobContext, JobResponse
from supervaizer.lifecycle import EntityStatus


def test_event(event_fixture: Event) -> None:
    assert isinstance(event_fixture, Event)
    assert event_fixture.type == EventType.AGENT_WAKEUP
    assert event_fixture.source == {"test": "value"}
    assert event_fixture.details == {"test": "value"}
    assert set(event_fixture.payload) == {
        "source",
        "workspace",
        "event_type",
        "object_type",
        "details",
    }


def test_agent_register_event(agent_fixture: Agent, account_fixture: Account) -> None:
    agent_register_event = AgentRegisterEvent(
        agent=agent_fixture,
        account=account_fixture,
        polling=False,
    )
    default_agent_register_event = AgentRegisterEvent(
        agent=agent_fixture,
        account=account_fixture,
    )

    assert isinstance(agent_register_event, AgentRegisterEvent)
    assert agent_register_event.type == EventType.AGENT_REGISTER
    assert agent_register_event.source == {"agent": agent_fixture.slug}
    assert agent_register_event.details["name"] == "agentName"
    assert agent_register_event.details["polling"] is False
    assert default_agent_register_event.details["polling"] is True
    assert agent_register_event.payload["source"] == {"agent": agent_fixture.slug}
    assert agent_register_event.payload["workspace"] == account_fixture.workspace_id
    assert agent_register_event.payload["event_type"] == EventType.AGENT_REGISTER.value
    assert agent_register_event.payload["object_type"] == "agent"


def test_server_register_event(
    server_fixture: Server, account_fixture: Account
) -> None:
    server_register_event = ServerRegisterEvent(
        server=server_fixture,
        account=account_fixture,
    )
    assert isinstance(server_register_event, ServerRegisterEvent)
    assert server_register_event.type == EventType.SERVER_REGISTER
    assert server_register_event.source == {"server": server_fixture.uri}
    assert server_register_event.details == server_fixture.registration_info


def test_server_register_payload_object_type(
    server_fixture: Server, account_fixture: Account
) -> None:
    event = ServerRegisterEvent(server=server_fixture, account=account_fixture)

    assert event.payload["object_type"] == "server"


def test_case_start_event(case_fixture: Case, account_fixture: Account) -> None:
    case_start_event = CaseStartEvent(
        case=case_fixture,
        account=account_fixture,
    )
    assert isinstance(case_start_event, CaseStartEvent)
    assert case_start_event.type == EventType.CASE_START
    assert case_start_event.source == {
        "job": case_fixture.job_id,
        "case": case_fixture.id,
    }
    assert case_start_event.details == case_fixture.registration_info
    assert case_start_event.payload["object_type"] == "case"


def test_case_update_event(
    case_fixture: Case,
    account_fixture: Account,
    case_node_update_fixture: CaseNodeUpdate,
) -> None:
    case_update_event = CaseUpdateEvent(
        case=case_fixture,
        account=account_fixture,
        update=case_node_update_fixture,
    )
    assert isinstance(case_update_event, CaseUpdateEvent)
    assert case_update_event.type == EventType.CASE_UPDATE
    assert case_update_event.source == {
        "job": case_fixture.job_id,
        "case": case_fixture.id,
    }
    assert case_update_event.details == case_node_update_fixture.registration_info
    assert case_update_event.payload["workspace"] == account_fixture.workspace_id
    assert case_update_event.payload["object_type"] == "case"


def test_job_start_confirmation_event(
    job_fixture: Job, account_fixture: Account
) -> None:
    job_start_confirmation_event = JobStartConfirmationEvent(
        job=job_fixture,
        account=account_fixture,
    )
    assert isinstance(job_start_confirmation_event, JobStartConfirmationEvent)
    assert job_start_confirmation_event.type == EventType.JOB_START_CONFIRMATION
    assert job_start_confirmation_event.source == {"job": job_fixture.id}
    assert job_start_confirmation_event.details == job_fixture.registration_info
    assert job_start_confirmation_event.payload["object_type"] == "job"


def test_job_finished_event(job_fixture: Job, account_fixture: Account) -> None:
    job_finished_event = JobFinishedEvent(
        job=job_fixture,
        account=account_fixture,
    )
    assert isinstance(job_finished_event, JobFinishedEvent)


def test_event_payload_json_encodable_with_metadata_datetime(
    context_fixture: JobContext,
    account_fixture: Account,
) -> None:
    """Metadata with datetime/type must JSON-encode for httpx (event.details → payload)."""
    dt = datetime(2024, 6, 15, 10, 30, 0, tzinfo=UTC)
    job = Job.new(
        job_context=context_fixture,
        agent_name="test-agent",
        metadata={"scheduled_at": dt, "kind": str},
    )
    job_event = JobStartConfirmationEvent(job=job, account=account_fixture)
    json.dumps(job_event.payload)
    assert job_event.details["metadata"]["scheduled_at"] == dt.isoformat()
    assert job_event.details["metadata"]["kind"] == "str"

    case = Case(
        id=str(uuid4()),
        job_id=context_fixture.job_id,
        account=account_fixture,
        status=EntityStatus.IN_PROGRESS,
        name="n",
        description="d",
        metadata={"at": dt},
    )
    case_event = CaseStartEvent(case=case, account=account_fixture)
    json.dumps(case_event.payload)
    assert case_event.details["metadata"]["at"] == dt.isoformat()


@pytest.mark.parametrize(
    ("job_status", "response_statuses", "expected_type"),
    [
        (EntityStatus.COMPLETED, [], EventType.JOB_END),
        (EntityStatus.FAILED, [], EventType.JOB_ERROR),
        (
            EntityStatus.FAILED,
            [EntityStatus.FAILED, EntityStatus.COMPLETED],
            EventType.JOB_END,
        ),
        (
            EntityStatus.COMPLETED,
            [EntityStatus.COMPLETED, EntityStatus.FAILED],
            EventType.JOB_ERROR,
        ),
        (
            EntityStatus.COMPLETED,
            [EntityStatus.COMPLETED, EntityStatus.FAILED, EntityStatus.COMPLETED],
            EventType.JOB_END,
        ),
    ],
)
def test_job_finished_event_uses_latest_response_status(
    job_fixture: Job,
    account_fixture: Account,
    job_status: EntityStatus,
    response_statuses: list[EntityStatus],
    expected_type: EventType,
) -> None:
    job_fixture.status = job_status
    job_fixture.responses = [
        JobResponse(job_id=job_fixture.id, status=status, message="finished")
        for status in response_statuses
    ]

    event = JobFinishedEvent(job=job_fixture, account=account_fixture)

    assert event.type == expected_type
    assert event.source == {"job": job_fixture.id}
    assert event.payload["object_type"] == "job"
    assert event.details == job_fixture.registration_info
