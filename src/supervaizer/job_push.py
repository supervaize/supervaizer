# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The two answers of Studio that mean a job event must not be sent again.

Studio answers HTTP 409 with ``code``: ``job_final`` when the job has ended, or
``stale_revision`` when it holds a newer push. ``job_final`` also answers a
refresh request and a chat event. Every other answer is a plain HTTP error. A controller reads
``code`` and ignores fields that it does not know.
"""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from typing import Any

import httpx

from .common import ApiError, log
from .contracts import EventType
from .event import Event

# Last revision per (api_url, workspace_id, job_id), for every Account instance
# of the process. An entry goes when Studio says the job has ended. At
# _MAX_REVISIONS entries, the jobs that were used longest ago go, but only those
# whose revision is below the clock: a job that lost its entry restarts from the
# clock, so its next revision is still higher. A revision ahead of the clock
# (learned from a stale answer) stays until the clock passes it.
_MAX_REVISIONS = 1024
_revisions: OrderedDict[tuple[str, str, str], int] = OrderedDict()
_revisions_lock = threading.Lock()
# Studio answers ``job_final`` to these events when the job has ended. A chat
# event never gets ``stale_revision``: it holds no revision.
_JOB_EVENT_TYPES = frozenset({
    EventType.JOB_UPDATED,
    EventType.JOB_REFRESH_REQUESTED,
    EventType.CHAT_DELTA,
    EventType.CHAT_MESSAGE,
})
# A final status of Studio is a short word. Anything else can be quoted text.
_STATUS_WORD = re.compile(r"[a-z0-9_]{1,32}")
# The part of a refused value that an error message shows.
_SHOWN_CHARS = 20


def next_job_revision(api_url: str, workspace_id: str, job_id: str) -> int:
    """Return a revision that is higher than every one seen for this job.

    It is at least the time in milliseconds, so that the counter of a restarted
    process goes on without storage.
    """
    if not job_id or not job_id.strip():
        raise ValueError("A job revision requires the Studio job id")
    key = (api_url, workspace_id, job_id)
    with _revisions_lock:
        revision = max(_revisions.get(key, -1) + 1, time.time_ns() // 1_000_000)
        _store_revision(key, revision)
    return revision


def _raise_job_revision(key: tuple[str, str, str], seen: int) -> None:
    with _revisions_lock:
        _store_revision(key, max(_revisions.get(key, -1), seen))


def _store_revision(key: tuple[str, str, str], revision: int) -> None:
    """Set the revision of a job. The caller holds ``_revisions_lock``."""
    _revisions[key] = revision
    _revisions.move_to_end(key)
    # Drop only an entry that the clock has passed: the next revision of that
    # job is then still higher. An entry ahead of the clock stays until it is.
    now = time.time_ns() // 1_000_000
    for old in list(_revisions):
        if len(_revisions) <= _MAX_REVISIONS:
            break
        if _revisions[old] < now:
            del _revisions[old]


class JobFinalError(RuntimeError):
    """Studio holds a final status for this job: stop its run.

    Not an ``httpx.HTTPError``, so that a handler of network errors cannot keep
    a finished job running.

    Attributes:
        job_id: Studio job id.
        final_status: Status that Studio holds, as received, or None.
        revision: The revision that was pushed, or None.
    """

    def __init__(
        self, job_id: str, final_status: str | None, revision: int | None
    ) -> None:
        super().__init__(
            f"Job push rejected: code=job_final job_id={job_id} "
            f"final_status={final_status} revision={revision}"
        )
        self.job_id = job_id
        self.final_status = final_status
        self.revision = revision


class JobWorkspaceError(ValueError):
    """The workspace of a call is missing, blank, a number or not a slug.

    The SDK raises it before any request: nothing was sent. It is a
    ``ValueError``, so a caller that catches ``ValueError`` still catches it.
    A field-limit error of a chat post is a pydantic ``ValidationError``, also
    a ``ValueError`` but never this class: catch this class first to tell the
    two apart.
    """


def shown_value(value: str) -> str:
    """A refused value for an error message: at most ``_SHOWN_CHARS`` of it."""
    if len(value) <= _SHOWN_CHARS:
        return repr(value)
    return f"{value[:_SHOWN_CHARS]!r}... ({len(value)} characters)"


def refuse_workspace_number(where: str, value: object) -> None:
    """Refuse the number of a workspace (its id) where a call needs its slug.

    The one check for every call that takes a workspace. It does not check the
    workspace of the account, which is configuration.

    Raises:
        JobWorkspaceError: when ``value`` is an integer or a text of only
            digits. The message starts with ``where``.

    Tested in tests/test_workspace_number.py
    """
    if isinstance(value, int) or (isinstance(value, str) and value.strip().isdigit()):
        raise JobWorkspaceError(
            f"{where}: workspace {shown_value(str(value).strip())} is a number, not "
            "a workspace slug. Pass the slug: account.job_workspace(request) gives "
            "it for the job of a request. Nothing was sent."
        )


class StaleRevisionResult(ApiError):
    """Studio dropped this push because it holds a newer one. The run goes on.

    An ``ApiError``, so that code which reads ``ApiError`` fields after a push
    that did not succeed works. ``payload`` is None: the request body does not
    go into the text of the result.

    Attributes:
        job_id: Studio job id.
        revision: The revision that was pushed, or None.
        current_revision: The revision that Studio holds, or None.
    """

    def __init__(
        self,
        job_id: str,
        revision: int | None,
        current_revision: int | None,
        *,
        url: str,
        exception: httpx.HTTPStatusError,
    ) -> None:
        super().__init__(
            message="Job push dropped: Studio holds a newer revision",
            code="409",
            detail={
                "code": "stale_revision",
                "job_id": job_id,
                "revision": revision,
                "current_revision": current_revision,
            },
            exception=exception,
            url=url,
        )
        self.job_id = job_id
        self.revision = revision
        self.current_revision = current_revision


def rejected_job_push(
    event: Event, url: str, error: httpx.HTTPError
) -> StaleRevisionResult | None:
    """Read the answer of a failed send.

    Returns:
        The result of a stale push, or None when the failure is any other one.

    Raises:
        JobFinalError: when Studio says that the job has ended.
    """
    if event.type not in _JOB_EVENT_TYPES:
        return None
    if (
        not isinstance(error, httpx.HTTPStatusError)
        or error.response.status_code != 409
    ):
        return None
    body = _json_object(error.response)
    code = body.get("code")
    job_id = event.source.get("job", "")
    revision = event.details.get("revision")
    if code == "job_final":
        final = JobFinalError(job_id, body.get("final_status"), revision)
        account = event.account
        with _revisions_lock:
            _revisions.pop((account.api_url, account.workspace_id, job_id), None)
        log.info(f"[Job push] {_final_log_text(final)}")
        # The HTTP error adds nothing, and its text would end up in tracebacks.
        raise final from None
    # Studio answers a refresh request or a chat event only with job_final.
    if code != "stale_revision" or event.type != EventType.JOB_UPDATED:
        return None
    current = body.get("current_revision")
    if type(current) is int:
        account = event.account
        _raise_job_revision((account.api_url, account.workspace_id, job_id), current)
    else:
        current = None
    log.warning(
        f"[Job push] Dropped: code=stale_revision job_id={job_id} "
        f"revision={revision} current_revision={current}"
    )
    return StaleRevisionResult(job_id, revision, current, url=url, exception=error)


def _final_log_text(final: JobFinalError) -> str:
    """Return the text of the error without free text of Studio."""
    text = str(final)
    status: Any = final.final_status  # as received: not always a string
    if status is not None and not (
        isinstance(status, str) and _STATUS_WORD.fullmatch(status)
    ):
        text = text.replace(
            f"final_status={status}", f"final_status_chars={len(str(status))}"
        )
    return text[:300]


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
