# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Errors that stop an ``OutboundChannel``, and the URL rule it shares with pairing."""

from __future__ import annotations

from urllib.parse import urlsplit

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class ChannelError(RuntimeError):
    """A failure that ends ``OutboundChannel.run()``. The owner must act."""


class ChannelDependencyError(ChannelError, ImportError):
    """The ``websockets`` library is not installed, or cannot be used."""


class ChannelCredentialRejected(ChannelError):
    """Studio refused the controller credential (close ``4401``, HTTP 401/403)."""


class ChannelVersionRejected(ChannelError):
    """Studio refused the protocol or client version (close ``4426``).

    ``min_client_version`` and ``latest_client_version`` come from the last
    ``welcome``; both are None when Studio closed before it sent one.
    """

    def __init__(
        self,
        reason: str,
        *,
        client_version: str,
        min_client_version: str | None = None,
        latest_client_version: str | None = None,
    ) -> None:
        self.client_version = client_version
        self.min_client_version = min_client_version
        self.latest_client_version = latest_client_version
        super().__init__(
            "Studio closed the channel: unsupported protocol or client version. "
            f"client_version={client_version} "
            f"min_client_version={min_client_version or 'unknown'} "
            f"latest_client_version={latest_client_version or 'unknown'} "
            f"reason={reason or 'none'}. Update this client."
        )


class ChannelRegistrationError(ChannelError):
    """Studio refused the registration, or its handshake is not usable."""


def require_secure_url(url: str, *, scheme: str, plain_scheme: str, name: str) -> str:
    """Return ``url`` if it uses ``scheme``, or ``plain_scheme`` on a loopback host.

    The controller credential travels in a header, so plain transport is allowed
    only when the traffic stays on this machine.
    """
    parts = urlsplit(url)
    if parts.hostname and (
        parts.scheme == scheme
        or (parts.scheme == plain_scheme and parts.hostname in _LOOPBACK_HOSTS)
    ):
        return url
    raise ValueError(
        f"{name} must be a {scheme}:// URL ({plain_scheme}:// only for localhost)"
    )
