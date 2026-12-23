# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""What the log says about an event that Studio did not take.

The line holds what identifies the event. It never holds the text of the payload
or of the answer of Studio, which can quote the request. A header or a reason
phrase of the answer is such text too.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from .common import payload_bytes
from .event import Event

_ID_KEYS = ("job_id", "case_id", "step_id", "event_id", "idempotency_key")
_NUMBER_KEYS = ("revision", "index")
_MAX_ID_CHARS = 80
_MAX_IDS = 10
_MAX_MESSAGE_CHARS = 300
# These errors come before any byte of an answer: the text is not from Studio.
_NO_ANSWER_ERRORS = (httpx.ConnectError, httpx.TimeoutException)
# The error code of Studio is a short word. Anything else can be quoted text.
_ERROR_CODE = re.compile(r"[a-z0-9_.-]{1,64}")
_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


def describe_failed_send(
    event: Event, url: str, payload: Any, error: httpx.HTTPError
) -> str:
    """Return the log text of a failed or refused send."""
    parts = [f"type={event.type.name}", *_ids(event)]
    if isinstance(error, httpx.HTTPStatusError):
        response = error.response
        parts.append(f"status={response.status_code} {loggable_request_id(response)}")
        if code := _error_code(response):
            parts.append(f"code={code}")
    parts.append(f"url={url}")
    parts.append(f"error={type(error).__name__}")
    # The text of a status error holds the reason phrase of Studio. The text of
    # a protocol or decoding error can quote the bytes of a malformed answer.
    # Only an error that fails before Studio answers keeps its text.
    if isinstance(error, _NO_ANSWER_ERRORS):
        parts.append(f"message={str(error)[:_MAX_MESSAGE_CHARS]!r}")
    elif not isinstance(error, httpx.HTTPStatusError):
        parts.append(f"message_chars={len(str(error))}")
    parts.append(f"payload_bytes={payload_bytes(payload)}")
    return " ".join(parts)


def loggable_request_id(response: httpx.Response) -> str:
    """Return the ``X-Request-ID`` of an answer as a log field.

    A value that is not a plain id is given by its length only.
    """
    value = response.headers.get("X-Request-ID")
    if value is None:
        return "request_id='unavailable'"
    if _REQUEST_ID.fullmatch(value):
        return f"request_id={value!r}"
    return f"request_id_chars={len(value)}"


def _ids(event: Event) -> list[str]:
    """Return the ids that the event holds, as ``name=value``."""
    found: dict[str, Any] = {
        key: event.source.get(key) for key in ("job", "case", "agent")
    }
    for key in _ID_KEYS:
        name = key.removesuffix("_id")
        found[name] = found.get(name) or event.details.get(key)
    for key in _NUMBER_KEYS:
        value = event.details.get(key)
        found[key] = value if type(value) is int else None
    cases = event.details.get("cases")
    if isinstance(cases, list):
        found["cases"] = _joined_ids(cases)
        steps = [
            step
            for case in cases
            if isinstance(case, dict) and isinstance(case.get("steps"), list)
            for step in case["steps"]
        ]
        found["steps"] = _joined_ids(steps)
    return [
        f"{name}={str(value)[:_MAX_ID_CHARS]}"
        for name, value in found.items()
        if isinstance(value, (str, int)) and value != ""
    ]


def _joined_ids(items: list[Any]) -> str:
    ids = [
        str(item["id"])[:_MAX_ID_CHARS]
        for item in items[:_MAX_IDS]
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    ]
    return ",".join(ids)


def _error_code(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    code = body.get("code") if isinstance(body, dict) else None
    if isinstance(code, str) and _ERROR_CODE.fullmatch(code):
        return code
    return None
