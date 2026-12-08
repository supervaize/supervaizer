# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.


from typing import TYPE_CHECKING

from supervaizer.common import log
from supervaizer.event import JobFinishedEvent

if TYPE_CHECKING:
    from supervaizer.job import Job
    from supervaizer.server import Server


def service_job_finished(job: "Job", server: "Server") -> None:
    """Send the job-finished event to Studio when a supervisor account is set."""
    if server.supervisor_account is None:
        log.warning(
            "[service_job_finished] No supervisor account defined for server, "
            "skipping finished event for job {}",
            job.id,
        )
        return
    account = server.supervisor_account
    event = JobFinishedEvent(
        job=job,
        account=account,
    )
    account.send_event_sync(sender=job, event=event)
