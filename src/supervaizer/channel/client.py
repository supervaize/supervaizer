# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``OutboundChannel``: a ``Controller`` dials out to Studio, with no web server."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Callable, Coroutine, Sequence
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import urlsplit

from ..__version__ import VERSION
from ..common import log
from ..controller_registry import Controller
from .calls import CallRunner
from .dedupe import DedupeStore, MemoryDedupeStore
from .errors import (
    ChannelCredentialRejected,
    ChannelError,
    ChannelVersionRejected,
    require_secure_url,
)
from .event_sink import StudioEventSink
from .frames import (
    CLOSE_CREDENTIAL_REJECTED,
    CLOSE_REPLACED,
    CLOSE_SERVICE_RESTART,
    CLOSE_UNSUPPORTED_VERSION,
    MAX_ENVIRONMENT_CHARS,
    MAX_OTHER_FRAME_BYTES,
    bounded_reason,
    encode_frame,
)
from .session import Session
from .transport import load_websockets

WS_PATH = "/ws/controllers/"


class ChannelStopReason(StrEnum):
    """Why ``run()`` returned. Failures that need the owner raise instead."""

    STOPPED = "stopped"  # the host called stop()
    REPLACED = "replaced"  # 4409: a newer connection took this credential


def reconnect_delay(attempt: int, close_code: int | None) -> float:
    """Seconds to wait: 1 to 30 s with jitter; at once after ``1012``."""
    if close_code == CLOSE_SERVICE_RESTART:
        return random.uniform(0.0, 1.0)
    high = min(30.0, 2.0 ** (min(attempt, 10) + 1))
    return random.uniform(max(1.0, high / 2), high)


class OutboundChannel:
    """Serve the requests of Studio over one WebSocket that the controller opens.

    ::

        credential = load_pairing_result()  # the host stored it
        account = credential.account()
        controller = Controller(
            agents=[agent],
            account=account,
            server_id=credential.server_id,
            workspace_authorization=credential.workspace_authorization(),
            event_sink=StudioEventSink(account),
        )
        await OutboundChannel(controller, ws_url=credential.ws_url).run()

    Args:
        controller: It needs ``account`` (the controller credential),
            ``server_id``, enabled ``workspace_authorization`` and agents that
            have ``registration_info`` and an assignable ``server_agent_id``.
        ws_url: From pairing. When omitted it is ``wss://<api host>/ws/controllers/``.
        client_name: Name that ``hello`` carries.
        client_version: Version that Studio compares with its minimum.
        capabilities: Names that ``hello`` carries.
        dedupe_store: Where answered requests are kept. In memory by default.
        environment: Optional environment name for the registration.
        stop_grace_seconds: Time that running calls get when the channel stops.
        delay: Seconds to wait before a reconnect, from attempt and close code.

    Raises:
        ValueError: a missing or invalid setting.
    """

    def __init__(
        self,
        controller: Controller,
        *,
        ws_url: str | None = None,
        client_name: str = "supervaizer",
        client_version: str = VERSION,
        capabilities: Sequence[str] = (),
        dedupe_store: DedupeStore | None = None,
        environment: str | None = None,
        stop_grace_seconds: float = 5.0,
        delay: Callable[[int, int | None], float] = reconnect_delay,
    ) -> None:
        account = controller.account
        if account is None:
            raise ValueError(
                "OutboundChannel needs Controller(account=...): it holds the "
                "controller credential"
            )
        if not controller.server_id:
            raise ValueError("OutboundChannel needs Controller(server_id=...)")
        if not controller.workspace_authorization.enabled:
            raise ValueError(
                "OutboundChannel needs enabled workspace_authorization on the "
                "Controller: without it no Studio request can be verified"
            )
        if not controller.agents or any(
            getattr(agent, "registration_info", None) is None
            for agent in controller.agents
        ):
            raise ValueError(
                "OutboundChannel needs at least one agent, and each agent needs "
                "registration_info"
            )
        require_secure_url(
            account.api_url,
            scheme="https",
            plain_scheme="http",
            name="account.api_url",
        )
        parts = urlsplit(account.api_url)
        scheme = "ws" if parts.scheme == "http" else "wss"
        self.ws_url = require_secure_url(
            ws_url or f"{scheme}://{parts.netloc}{WS_PATH}",
            scheme="wss",
            plain_scheme="ws",
            name="ws_url",
        )
        if environment is not None and len(environment) > MAX_ENVIRONMENT_CHARS:
            raise ValueError(
                f"OutboundChannel needs an environment of at most "
                f"{MAX_ENVIRONMENT_CHARS} characters: Studio cannot store a longer one"
            )
        self.controller = controller
        self.stop_grace_seconds = stop_grace_seconds
        self._delay = delay
        self._running = False
        self._stopping = asyncio.Event()
        ready = asyncio.Event()
        self._session = Session(
            controller,
            account,
            ws_url=self.ws_url,
            client_name=client_name,
            client_version=client_version,
            capabilities=list(capabilities),
            environment=environment,
            ready=ready,
            stopping=self._stopping,
        )
        self._calls = CallRunner(
            controller,
            dedupe_store or MemoryDedupeStore(),
            self._session.send,
            ready,
        )
        self._session.calls = self._calls
        # Checked here: in ``run()`` the refusal would be a reconnect loop.
        hello = encode_frame(self._session._hello("0" * 64))  # a digest's length
        if len(hello.encode("utf-8")) > MAX_OTHER_FRAME_BYTES:
            raise ValueError(
                f"The hello frame is above {MAX_OTHER_FRAME_BYTES} bytes, and Studio "
                "closes the connection on it: shorten client_name, client_version, "
                "capabilities or the agent list"
            )
        self.client_version = client_version
        # Studio orders the job pushes of an outbound controller by revision.
        account.require_job_revision()

    @property
    def connected(self) -> bool:
        """True between ``welcome`` and the end of the connection."""
        return self._session.connected

    async def wait_connected(self) -> None:
        """Return when the channel is connected: at once, or at the next ``welcome``.

        It also waits through reconnects. After ``run()`` has ended it waits for
        a new ``run()``, so give it a timeout or watch the ``run()`` task too.
        Call it from the event loop of ``run()``. It returns at ``welcome``, and
        Studio can still close the channel with 4401 after it.

        Raises:
            ChannelError: ``run()`` ended during the wait.
        """
        await self._session.wait_connected()

    def set_state(
        self,
        state: Literal["ready", "degraded"],
        reason: str | BaseException | None = None,
    ) -> None:
        """Set what the heartbeat reports, and send one at once.

        Studio refuses ``job.start`` while the state is ``degraded``. Call it
        from the event loop of ``run()``.

        The ``reason`` is cut at 500 characters. For an exception it is the class
        name and the message; for a pydantic ``ValidationError``, the places and
        types only. Do not put a secret or a payload in it.
        """
        if state not in {"ready", "degraded"}:
            raise ValueError("state must be 'ready' or 'degraded'")
        if (state == "degraded") != bool(reason):
            raise ValueError("A degraded state needs a reason; a ready state has none")
        self._session.set_state(
            state, None if reason is None else bounded_reason(reason)
        )

    def stop(self) -> None:
        """Ask ``run()`` to end. Call it from the event loop of ``run()``."""
        self._stopping.set()

    async def run(self) -> ChannelStopReason:
        """Connect, serve and reconnect until ``stop()`` or a final close code.

        Raises:
            ChannelDependencyError: ``websockets`` is not installed.
            ChannelCredentialRejected: ``4401`` or HTTP 401/403. Do not retry.
            ChannelVersionRejected: ``4426``. Update the client.
            ChannelRegistrationError: Studio refused the registration.
        """
        if self._running:
            raise RuntimeError("This OutboundChannel is already running")
        try:
            load_websockets()
            self._running = True
            try:
                return await self._reconnect_loop()
            finally:
                await self._close()
        finally:
            self._session.wake_waiters(
                ChannelError("run() ended before the channel connected")
            )

    async def _reconnect_loop(self) -> ChannelStopReason:
        while not self._stopping.is_set():
            finished, code = await self._until_stop(self._session.serve())
            if not finished:
                break
            if code == CLOSE_REPLACED:
                log.warning("[Channel] A newer connection took over. Stopping.")
                return ChannelStopReason.REPLACED
            if code == CLOSE_CREDENTIAL_REJECTED:
                raise ChannelCredentialRejected(
                    "Studio closed the channel (4401): the controller credential "
                    "is wrong or revoked. Pair this controller again."
                )
            if code == CLOSE_UNSUPPORTED_VERSION:
                welcome = self._session.welcome
                raise ChannelVersionRejected(
                    self._session.close_reason,
                    client_version=self.client_version,
                    min_client_version=getattr(welcome, "min_client_version", None),
                    latest_client_version=getattr(
                        welcome, "latest_client_version", None
                    ),
                )
            wait = self._delay(self._session.attempt, code)
            if code != CLOSE_SERVICE_RESTART:
                self._session.attempt += 1
            log.info("[Channel] Reconnect in {:.1f}s (close code {})", wait, code)
            await self._until_stop(asyncio.sleep(wait))
        return ChannelStopReason.STOPPED

    async def _until_stop(
        self, work: Coroutine[Any, Any, int | None]
    ) -> tuple[bool, int | None]:
        """Run ``work`` until it ends or ``stop()``. Return (ended, result).

        On ``stop()`` the running calls get their grace time first, while the
        connection is still open, so their responses reach Studio.
        """
        task = asyncio.create_task(work)
        stop = asyncio.create_task(self._stopping.wait())
        try:
            await asyncio.wait({task, stop}, return_when=asyncio.FIRST_COMPLETED)
            if task.done():
                return True, task.result()
            await self._calls.drain(self.stop_grace_seconds)
            # A cancel alone would close the socket with 1011.
            await self._session.close()
            return False, None
        finally:
            task.cancel()
            stop.cancel()
            await asyncio.gather(task, stop, return_exceptions=True)

    async def _close(self) -> None:
        try:
            if not self._stopping.is_set():
                await self._calls.drain(self.stop_grace_seconds)
            await self._calls.cancel()
            sink = self.controller.event_sink
            if isinstance(sink, StudioEventSink):
                await sink.aclose(self.stop_grace_seconds)
        finally:
            self._stopping.clear()
            self._running = False
