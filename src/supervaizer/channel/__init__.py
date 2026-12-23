# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Controller channel: dial out to Studio, and pair to get the credential.

Importing this package does not import ``websockets``. ``OutboundChannel.run``
does, and needs the ``channel`` extra; pairing and the event sink do not.
"""

from .client import ChannelStopReason, OutboundChannel, reconnect_delay
from .dedupe import DedupeStore, MemoryDedupeStore
from .errors import (
    ChannelCredentialRejected,
    ChannelDependencyError,
    ChannelError,
    ChannelRegistrationError,
    ChannelVersionRejected,
)
from .event_sink import StudioEventSink
from .pairing import PairingError, PairingResult, pair

__all__ = [
    "ChannelCredentialRejected",
    "ChannelDependencyError",
    "ChannelError",
    "ChannelRegistrationError",
    "ChannelStopReason",
    "ChannelVersionRejected",
    "DedupeStore",
    "MemoryDedupeStore",
    "OutboundChannel",
    "PairingError",
    "PairingResult",
    "StudioEventSink",
    "pair",
    "reconnect_delay",
]
