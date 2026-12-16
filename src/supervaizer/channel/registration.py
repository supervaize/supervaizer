# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``server.register`` for a controller that dials out: no URL, no API key, no probe.

Studio's answer carries the token audience and the Studio id of each agent.
Both are applied to the ``Controller``; without them it refuses every request.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, cast

import httpx
from cryptography.hazmat.primitives import serialization

from ..__version__ import VERSION
from ..account import Account
from ..common import SvBaseModel
from ..contracts import (
    API_VERSION,
    EventType,
    ServerRegistrationContract,
    controller_contract_info,
)
from ..controller_registry import Controller
from ..event import Event
from ..studio_handshake import apply_workspace_authorization_handshake
from .errors import ChannelCredentialRejected, ChannelRegistrationError

TRANSPORT = "outbound_channel"
# Studio sets these during registration, so they do not count as a change.
_STUDIO_AGENT_FIELDS = frozenset({
    "server_agent_id",
    "server_agent_status",
    "server_agent_onboarding_status",
})
# 4xx answers that a later attempt can solve.
_RETRY_STATUSES = frozenset({408, 425, 429})


def build_registration_details(
    controller: Controller, environment: str | None = None
) -> dict[str, Any]:
    """Build the ``server.register`` details of an outbound controller."""
    details: dict[str, Any] = {
        "server_id": controller.server_id,
        "url": "",
        "uri": f"server:{controller.server_id}",
        "transport": TRANSPORT,
        "api_version": API_VERSION,
        "controller_version": VERSION,
        **controller_contract_info(),
        "agents": [
            dict(cast(Any, agent).registration_info) for agent in controller.agents
        ],
    }
    if environment is not None:
        details["environment"] = environment
    if controller.private_key is not None:
        details["public_key"] = (
            controller.private_key
            .public_key()
            .public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode("utf-8")
        )
    details = SvBaseModel.serialize_value(details)
    ServerRegistrationContract.model_validate(details)
    return details


def registration_digest(details: dict[str, Any]) -> str:
    """Digest of what the controller declares, without the Studio-set fields."""
    declared = details | {
        "agents": [
            {k: v for k, v in agent.items() if k not in _STUDIO_AGENT_FIELDS}
            for agent in details["agents"]
        ]
    }
    canonical = json.dumps(declared, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def register(
    controller: Controller, account: Account, details: dict[str, Any]
) -> None:
    """Send the registration and apply Studio's handshake to ``controller``.

    Raises:
        ChannelCredentialRejected: Studio answered 401.
        ChannelRegistrationError: Studio refused it; a retry cannot help.
        httpx.HTTPError: a failure that a later attempt can solve.
    """
    event = Event(
        type=EventType.SERVER_REGISTER,
        account=account,
        source={"server": details["uri"]},
        object_type="server",
        details=details,
    )
    try:
        result = await account.send_event(sender=None, event=event)
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        if status == 401:
            raise ChannelCredentialRejected(
                "Studio refused the controller credential on registration (HTTP 401)"
            ) from error
        if error.response.is_client_error and status not in _RETRY_STATUSES:
            raise ChannelRegistrationError(
                f"Studio refused the registration (HTTP {status}): "
                f"{error.response.text[:500]}"
            ) from error
        raise
    except (ValueError, AttributeError) as error:
        raise ChannelRegistrationError(
            "Studio answered the registration with a body that is not a JSON object"
        ) from error

    response = result.detail.get("object") if isinstance(result.detail, dict) else None
    handshake = (
        response.get("supervaizer_handshake") if isinstance(response, dict) else None
    )
    if not isinstance(handshake, dict):
        raise ChannelRegistrationError(
            "Studio registration answer holds no supervaizer_handshake, so the "
            "token audience and agent ids are unknown"
        )
    try:
        apply_workspace_authorization_handshake(controller, handshake)
    except (RuntimeError, AttributeError) as error:
        # AttributeError: an agent whose server_agent_id cannot be assigned.
        raise ChannelRegistrationError(str(error)) from error
