# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Frames of the controller channel, protocol version 1. All frames are JSON text."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import Field, ValidationError

from ..contracts import ContractModel

PROTOCOL_VERSION = 1

CLOSE_SERVICE_RESTART = 1012
CLOSE_CREDENTIAL_REJECTED = 4401
CLOSE_REPLACED = 4409
CLOSE_UNSUPPORTED_VERSION = 4426

DEFAULT_MAX_FRAME_BYTES = 8 * 1024 * 1024
# The most that the socket receives, whatever ``welcome`` says. It is twice the
# 8 MiB of the contract, so Studio can raise its limit once without a new SDK,
# and it bounds the memory that one message can take.
MAX_RECEIVE_BYTES = 16 * 1024 * 1024
# ``deadline_ms`` is a time budget from receipt. A larger value is refused: it is
# most likely an epoch timestamp, and the controller would never meet it.
MAX_DEADLINE_MS = 600_000
# Studio closes the socket on any frame above this that is not a ``response``.
MAX_OTHER_FRAME_BYTES = 64 * 1024
# Studio keeps this much of the reason of a degraded heartbeat.
MAX_REASON_CHARS = 500
# Studio stores the registration ``environment`` in a column of this size.
MAX_ENVIRONMENT_CHARS = 255

JSON_RPC_INTERNAL_ERROR = -32603


class WelcomeFrame(ContractModel):
    type: Literal["welcome"]
    session_id: str
    heartbeat_s: float = Field(gt=0)
    max_frame_bytes: int = Field(gt=0)
    min_client_version: str | None = None
    latest_client_version: str | None = None


class RequestFrame(ContractModel):
    type: Literal["request"]
    id: str
    deadline_ms: int = Field(gt=0, le=MAX_DEADLINE_MS)
    workspace_authorization: str | None = Field(default=None, repr=False)
    body: dict[str, Any]


def encode_frame(frame: dict[str, Any]) -> str:
    return json.dumps(frame, separators=(",", ":"), ensure_ascii=False)


def bounded_reason(reason: str | BaseException) -> str:
    """The reason of a degraded heartbeat: valid UTF-8, ``MAX_REASON_CHARS`` at most."""
    if isinstance(reason, ValidationError):
        # Places and types only: the text of the error quotes the input.
        places = "; ".join(
            f"{item['type']} at {'.'.join(map(str, item['loc']))}"
            for item in reason.errors()
        )
        text = f"ValidationError: {places}"
    elif isinstance(reason, BaseException):
        name, message = type(reason).__name__, str(reason)
        text = f"{name}: {message}" if message else name
    else:
        text = reason
    # A lone surrogate cannot be sent: the socket would fail at each heartbeat.
    return text[:MAX_REASON_CHARS].encode("utf-8", "replace").decode("utf-8")


def error_body(rpc_id: Any, message: str, *, code: str, **data: Any) -> dict[str, Any]:
    """A JSON-RPC error that the channel itself produces."""
    return {
        "jsonrpc": "2.0",
        "id": rpc_id if isinstance(rpc_id, (str, int)) else None,
        "error": {
            "code": JSON_RPC_INTERNAL_ERROR,
            "message": message,
            "data": {"code": code, **data},
        },
    }


def encode_response(request_id: str, body: dict[str, Any], max_frame_bytes: int) -> str:
    """Encode a ``response`` frame. A frame over the limit becomes a JSON-RPC error."""
    text = encode_frame({"type": "response", "id": request_id, "body": body})
    if len(text.encode("utf-8")) <= max_frame_bytes:
        return text
    replacement = error_body(
        body.get("id"),
        "Response is larger than max_frame_bytes",
        code="response_too_large",
        max_frame_bytes=max_frame_bytes,
    )
    return encode_frame({"type": "response", "id": request_id, "body": replacement})
