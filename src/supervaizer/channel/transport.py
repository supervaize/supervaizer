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
from .frames import MAX_RECEIVE_BYTES

if TYPE_CHECKING:
    from types import ModuleType

OPEN_TIMEOUT_SECONDS = 10.0
MIN_WEBSOCKETS_MAJOR = 15


class _NoDebug(logging.LoggerAdapter):
    """``websockets`` prints the handshake headers, with the credential, at DEBUG."""

    def isEnabledFor(self, level: int) -> bool:
        return level > logging.DEBUG and self.logger.isEnabledFor(level)


def load_websockets() -> ModuleType:
    """Return ``websockets``, or raise when it is absent or too old."""
    try:
        import websockets
    except ImportError as error:
        raise ChannelDependencyError(
            "OutboundChannel needs the websockets library. Install it with "
            "`uv add 'supervaizer[channel]'`."
        ) from error
    found = websockets.__version__
    if int(found.split(".")[0]) < MIN_WEBSOCKETS_MAJOR:
        raise ChannelDependencyError(
            f"OutboundChannel needs websockets {MIN_WEBSOCKETS_MAJOR}.0 or later, "
            f"found {found}. Upgrade it in this environment."
        )
    import websockets.asyncio.client

    return websockets


def connect(ws_url: str, credential: str) -> Any:
    """Return the ``websockets`` connection context for one channel session."""
    base: Any = load_websockets().asyncio.client.connect
    if not hasattr(base, "process_redirect"):
        raise ChannelDependencyError(
            "This websockets version gives no way to refuse redirects, so the "
            "controller credential could reach another host."
        )

    class NoRedirect(base):
        # websockets 15 keeps ``Authorization`` on a redirect to another host.
        def process_redirect(self, exc: Exception) -> Exception:
            return exc

    return NoRedirect(
        ws_url,
        additional_headers={"Authorization": f"Bearer {credential}"},
        user_agent_header=f"supervaizer/{VERSION}",
        open_timeout=OPEN_TIMEOUT_SECONDS,
        max_size=MAX_RECEIVE_BYTES,
        logger=_NoDebug(logging.getLogger("supervaizer.channel"), {}),
    )
