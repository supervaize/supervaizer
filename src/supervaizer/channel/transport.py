# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The only module that uses ``websockets``. The import waits until first use."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from ..__version__ import VERSION
from .errors import ChannelDependencyError
from .frames import DEFAULT_MAX_FRAME_BYTES

if TYPE_CHECKING:
    from types import ModuleType

OPEN_TIMEOUT_SECONDS = 10.0


class _NoDebug(logging.LoggerAdapter):
    """``websockets`` prints the handshake headers, with the credential, at DEBUG."""

    def isEnabledFor(self, level: int) -> bool:
        return level > logging.DEBUG and self.logger.isEnabledFor(level)


def load_websockets() -> ModuleType:
    try:
        import websockets
        import websockets.asyncio.client
    except ImportError as error:
        raise ChannelDependencyError(
            "OutboundChannel needs the websockets library. Install it with "
            "`uv add 'supervaizer[channel]'`."
        ) from error
    return websockets


def connect(ws_url: str, credential: str) -> Any:
    """Return the ``websockets`` connection context for one channel session."""
    websockets = load_websockets()
    return websockets.asyncio.client.connect(
        ws_url,
        additional_headers={"Authorization": f"Bearer {credential}"},
        user_agent_header=f"supervaizer/{VERSION}",
        open_timeout=OPEN_TIMEOUT_SECONDS,
        max_size=DEFAULT_MAX_FRAME_BYTES,
        logger=_NoDebug(logging.getLogger("supervaizer.channel"), {}),
    )
