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

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, ClassVar

from .__version__ import VERSION
from .case_snapshot import case_snapshot
from .chat import ChatDeltaDetails, ChatMessageDetails, ChatMessageStatus, ChatUsage
from .common import SvBaseModel
from .contracts import CaseSnapshot, EventType
from .lifecycle import EntityStatus

if TYPE_CHECKING:
    from .agent import Agent
    from .case import Case, CaseNodeUpdate
    from .job import Job
    from .server import Server


class AbstractEvent(SvBaseModel):
    supervaizer_VERSION: ClassVar[str] = VERSION
    source: dict[str, Any]
    account: Any  # Use Any to avoid Pydantic type resolution issues
    type: EventType
    object_type: str
    details: dict[str, Any]


class Event(AbstractEvent):
    """Base class for all events in the Supervaize Control system.

    Events represent messages sent from agents to the control system to communicate
    status, anomalies, deliverables and other information.

    Inherits from AbstractEvent which defines the core event attributes:
        - source: The source/origin of the event (e.g. agent/server URI)
        - type: The EventType enum indicating the event category
        - account: The account that the event belongs to
        - details: A dictionary containing event-specific details

    Tests in tests/test_event.py
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)

    @property
    def payload(self) -> dict[str, Any]:
        """
        Returns the payload for the event.
        This must be a dictionary that can be serialized to JSON to be sent in the request body.
        """
        return {
            "source": self.source,
            "workspace": f"{self.account.workspace_id}",
            "event_type": f"{self.type.value}",
            "object_type": self.object_type,
            "details": self.details,
        }


class AgentRegisterEvent(Event):
    """Event sent when an agent registers with the control system.

    Test in tests/test_agent_register_event.py
    """

    def __init__(
        self,
        agent: "Agent",
        account: Any,  # Use Any to avoid type resolution issues
        polling: bool = True,
    ) -> None:
        super().__init__(
            type=EventType.AGENT_REGISTER,
            account=account,
            source={"agent": agent.slug},
            object_type="agent",
            details=agent.registration_info | {"polling": polling},
        )


class ServerRegisterEvent(Event):
    def __init__(
        self,
        account: Any,  # Use Any to avoid type resolution issues
        server: "Server",
    ) -> None:
        super().__init__(
            type=EventType.SERVER_REGISTER,
            source={"server": server.uri},
            account=account,
            object_type="server",
            details=server.registration_info,
        )


class JobStartConfirmationEvent(Event):
    def __init__(
        self,
        job: "Job",
        account: Any,  # Use Any to avoid type resolution issues
    ) -> None:
        super().__init__(
            type=EventType.JOB_START_CONFIRMATION,
            account=account,
            source={"job": job.id},
            object_type="job",
            details=job.registration_info,
        )


class JobFinishedEvent(Event):
    def __init__(self, job: "Job", account: Any) -> None:
        # Check if job has responses, otherwise use the job's current status
        if job.responses:
            details = job.responses[-1].status
        else:
            details = job.status

        event_type = (
            EventType.JOB_END
            if details == EntityStatus.COMPLETED
            else EventType.JOB_ERROR
        )

        super().__init__(
            type=event_type,
            account=account,
            source={"job": job.id},
            object_type="job",
            details=job.registration_info,
        )


def _job_event_source(job_id: str) -> dict[str, Any]:
    if not job_id or not job_id.strip():
        raise ValueError("A Supervaizer job event requires the Studio job id")
    return {"job": job_id}


class JobUpdatedEvent(Event):
    """Push a Supervaizer v2 job, case and step patch to Studio.

    Studio applies only the keys that are present. A case is sent with the
    fields the agent set: a case without ``steps`` keeps its steps in Studio.

    Tests in tests/test_job_events.py
    """

    def __init__(
        self,
        job_id: str,
        account: Any,
        job: dict[str, Any] | None = None,
        cases: Sequence[CaseSnapshot | dict[str, Any]] | None = None,
        removed_cases: Sequence[dict[str, Any]] | None = None,
        reason: str | None = None,
        revision: int | None = None,
    ) -> None:
        details: dict[str, Any] = {}
        if revision is not None:
            if type(revision) is not int or revision < 0:
                raise ValueError("revision must be an integer of 0 or more")
            details["revision"] = revision
        if job is not None:
            details["job"] = job
        if cases is not None:
            details["cases"] = [
                case.model_dump(mode="json", exclude_unset=True)
                if isinstance(case, CaseSnapshot)
                else case
                for case in cases
            ]
        if removed_cases is not None:
            details["removed_cases"] = list(removed_cases)
        if reason is not None:
            details["reason"] = reason
        super().__init__(
            type=EventType.JOB_UPDATED,
            account=account,
            source=_job_event_source(job_id),
            object_type="job",
            details=details,
        )


class JobRefreshRequestedEvent(Event):
    """Ask Studio to call ``job.sync`` on the agent for one job.

    Tests in tests/test_job_events.py
    """

    def __init__(
        self,
        job_id: str,
        account: Any,
        input: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> None:
        details: dict[str, Any] = {}
        if input is not None:
            details["input"] = input
        if reason is not None:
            details["reason"] = reason
        super().__init__(
            type=EventType.JOB_REFRESH_REQUESTED,
            account=account,
            source=_job_event_source(job_id),
            object_type="job",
            details=details,
        )


class ChatDeltaEvent(Event):
    """Send the new part of a streamed chat reply to Studio.

    Tests in tests/test_chat_events.py
    """

    def __init__(
        self,
        job_id: str,
        account: Any,
        *,
        reply_to: str,
        message_id: str,
        seq: int,
        text: str,
    ) -> None:
        details = ChatDeltaDetails(
            reply_to=reply_to, message_id=message_id, seq=seq, text=text
        )
        super().__init__(
            type=EventType.CHAT_DELTA,
            account=account,
            source=_job_event_source(job_id),
            object_type="job",
            details=details.model_dump(mode="json"),
        )


class ChatMessageEvent(Event):
    """Send the full chat message of the agent to Studio. Studio stores it.

    Tests in tests/test_chat_events.py
    """

    def __init__(
        self,
        job_id: str,
        account: Any,
        *,
        reply_to: str,
        message_id: str,
        text: str,
        status: ChatMessageStatus = "done",
        awaiting_reply: bool = False,
        usage: ChatUsage | None = None,
    ) -> None:
        details = ChatMessageDetails(
            reply_to=reply_to,
            message_id=message_id,
            text=text,
            status=status,
            awaiting_reply=awaiting_reply,
            usage=usage,
        )
        super().__init__(
            type=EventType.CHAT_MESSAGE,
            account=account,
            source=_job_event_source(job_id),
            object_type="job",
            details=details.model_dump(mode="json"),
        )


class CaseStartEvent(JobUpdatedEvent):
    """Push a new case to Studio, as a ``supervaizer.job.updated`` event.

    Tests in tests/test_case_events.py
    """

    def __init__(
        self,
        case: "Case",
        account: Any,  # Use Any to avoid type resolution issues
        revision: int | None = None,
    ) -> None:
        super().__init__(
            job_id=case.job_id,
            account=account,
            cases=[case_snapshot(case)],
            revision=revision,
        )


class CaseUpdateEvent(JobUpdatedEvent):
    """Push a case with one new or changed step to Studio.

    The event holds the complete case and all its steps.

    Tests in tests/test_case_events.py
    """

    def __init__(
        self,
        case: "Case",
        account: Any,
        update: "CaseNodeUpdate",
        revision: int | None = None,
    ) -> None:
        super().__init__(
            job_id=case.job_id,
            account=account,
            cases=[case_snapshot(case, update)],
            revision=revision,
        )
