# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""One connection of a channel: hello, welcome, registration, heartbeat, frames."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from pydantic import ValidationError

from ..__version__ import VERSION
from ..account import Account
from ..common import log
from ..contracts import CONTROLLER_CONTRACT_VERSION
from ..controller_registry import Controller
from .calls import CallRunner
from .errors import ChannelCredentialRejected, ChannelError
from .frames import (
    MAX_RECEIVE_BYTES,
    PROTOCOL_VERSION,
    RequestFrame,
    WelcomeFrame,
    encode_frame,
    encode_response,
    error_body,
)
from .registration import build_registration_details, register, registration_digest
from .transport import connect, load_websockets

WELCOME_TIMEOUT_SECONDS = 10.0


class Session:
    """Serves one connection at a time. It keeps what survives a reconnect."""

    calls: CallRunner

    def __init__(
        self,
        controller: Controller,
        account: Account,
        *,
        ws_url: str,
        client_name: str,
        client_version: str,
        capabilities: list[str],
        environment: str | None,
        ready: asyncio.Event,
        stopping: asyncio.Event,
    ) -> None:
        self.controller = controller
        self.account = account
        self.ws_url = ws_url
        self.client_name = client_name
        self.client_version = client_version
        self.capabilities = capabilities
        self.environment = environment
        self.ready = ready
        self.stopping = stopping
        self.attempt = 0  # reconnect attempts since the last good connection
        self.welcome: WelcomeFrame | None = None
        self.close_reason = ""
        self._socket: Any = None
        self._waiters: set[asyncio.Future[None]] = set()
        self._state: tuple[str, str | None] = ("ready", None)
        self._state_changed = asyncio.Event()
        self._registered_digest: str | None = None

    @property
    def connected(self) -> bool:
        return self._socket is not None

    async def wait_connected(self) -> None:
        if self.connected:
            return
        waiter = asyncio.get_running_loop().create_future()
        self._waiters.add(waiter)
        try:
            await waiter
        finally:
            self._waiters.discard(waiter)

    def wake_waiters(self, error: ChannelError | None = None) -> None:
        """End every ``wait_connected``: welcomed, or ``error``."""
        for waiter in self._waiters:
            if waiter.done():
                continue
            if error is None:
                waiter.set_result(None)
            else:
                waiter.set_exception(error)

    def set_state(self, state: str, reason: str | None) -> None:
        self._state = (state, reason)
        self._state_changed.set()

    async def close(self) -> None:
        """Close the open connection with ``1000``, if there is one."""
        if self._socket is not None:
            await self._socket.close()

    async def send(self, frame: str) -> bool:
        """Send one frame. False when there is no open connection."""
        socket = self._socket
        if socket is None:
            return False
        try:
            await socket.send(frame)
        except load_websockets().exceptions.ConnectionClosed:
            return False
        return True

    async def serve(self) -> int | None:
        """Connect and serve until the connection ends. Return its close code.

        None means the connection failed with no close code; a retry may work.
        """
        websockets = load_websockets()
        self.close_reason = ""
        # Built before the ``try``: a wrong ``registration_info`` is a host error
        # that must end ``run()``, not start a retry.
        details = build_registration_details(self.controller, self.environment)
        try:
            async with connect(self.ws_url, self.account.api_key) as socket:
                try:
                    return await self._serve(socket, details)
                finally:
                    self._socket = None
        except websockets.exceptions.InvalidStatus as error:
            status = error.response.status_code
            if status in {401, 403}:
                raise ChannelCredentialRejected(
                    f"Studio refused the channel handshake (HTTP {status}): check "
                    "the controller credential, or pair this controller again."
                ) from error
            log.warning("[Channel] Studio refused the connection: HTTP {}", status)
        except websockets.exceptions.ConnectionClosed as error:
            if error.rcvd is None:
                return None
            self.close_reason = error.rcvd.reason
            return error.rcvd.code
        except (
            OSError,
            TimeoutError,
            ValueError,  # a welcome frame that does not fit the protocol
            httpx.HTTPError,  # registration: a later attempt can work
            websockets.exceptions.WebSocketException,
        ) as error:
            log.warning(
                "[Channel] Connection failed: {}: {}",
                type(error).__name__,
                str(error)[:300],
            )
        return None

    async def _serve(self, socket: Any, details: dict[str, Any]) -> int | None:
        digest = registration_digest(details)
        await socket.send(encode_frame(self._hello(digest)))
        welcome = WelcomeFrame.model_validate_json(
            await asyncio.wait_for(socket.recv(), WELCOME_TIMEOUT_SECONDS)
        )
        if welcome.max_frame_bytes > MAX_RECEIVE_BYTES:
            raise ChannelError(
                f"Studio announced max_frame_bytes={welcome.max_frame_bytes}, and "
                f"this SDK receives at most {MAX_RECEIVE_BYTES}. Update supervaizer, "
                "or lower the limit in Studio."
            )
        self.welcome = welcome
        self.calls.max_frame_bytes = welcome.max_frame_bytes
        self._socket = socket
        self.wake_waiters()
        log.info("[Channel] Connected. session_id={}", welcome.session_id)
        # Responses that wait go first: their callers have a deadline.
        await self.calls.flush()

        reader = asyncio.create_task(self._read(socket))
        heartbeat = asyncio.create_task(self._heartbeat(socket, welcome.heartbeat_s))
        registration = asyncio.create_task(self._register(details, digest))
        tasks = {reader, heartbeat, registration}
        try:
            pending = set(tasks)
            while reader in pending and heartbeat in pending:
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    task.result()
                if registration in done:
                    self.attempt = 0
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        await socket.wait_closed()
        self.close_reason = socket.close_reason or ""
        return socket.close_code

    def _hello(self, digest: str) -> dict[str, Any]:
        return {
            "type": "hello",
            "protocol": PROTOCOL_VERSION,
            "client_name": self.client_name,
            "client_version": self.client_version,
            "sdk_version": VERSION,
            "contract_version": CONTROLLER_CONTRACT_VERSION,
            "agents": [agent.slug for agent in self.controller.agents],
            "registration_digest": digest,
            "capabilities": self.capabilities,
        }

    async def _register(self, details: dict[str, Any], digest: str) -> None:
        if digest == self._registered_digest:
            return
        # Requests wait: they need the audience and agent ids of this answer.
        self.ready.clear()
        await register(self.controller, self.account, details)
        self._registered_digest = digest
        self.ready.set()

    async def _heartbeat(self, socket: Any, interval: float) -> None:
        websockets = load_websockets()
        while True:
            self._state_changed.clear()
            state, reason = self._state
            frame = {"type": "heartbeat", "state": state}
            if reason is not None:
                frame["reason"] = reason
            try:
                await socket.send(encode_frame(frame))
            except websockets.exceptions.ConnectionClosed:
                return
            await self.calls.flush()
            try:
                await asyncio.wait_for(self._state_changed.wait(), interval)
            except TimeoutError:
                pass

    async def _read(self, socket: Any) -> None:
        websockets = load_websockets()
        try:
            async for message in socket:
                await self._handle(message)
        except websockets.exceptions.ConnectionClosed:
            return

    async def _handle(self, message: str | bytes) -> None:
        try:
            data = json.loads(message)
        except ValueError:
            log.error("[Channel] Studio sent a frame that is not JSON. Ignored.")
            return
        if not isinstance(data, dict) or data.get("type") != "request":
            log.warning("[Channel] Unknown frame ignored.")
            return
        size = len(message.encode() if isinstance(message, str) else message)
        if size > self.calls.max_frame_bytes:
            log.error(
                "[Channel] Request is larger than max_frame_bytes. id={} bytes={}",
                str(data.get("id"))[:100],
                size,
            )
            await self._refuse(
                data, "Request is larger than max_frame_bytes", "request_too_large"
            )
            return
        try:
            frame = RequestFrame.model_validate(data)
        except ValueError as error:
            # Places and types only: the text of the error quotes the request.
            where: object = type(error).__name__
            if isinstance(error, ValidationError):
                where = [(item["type"], item["loc"]) for item in error.errors()]
            log.error("[Channel] Invalid request frame: {}", str(where)[:500])
            await self._refuse(data, "Invalid request frame", "invalid_request_frame")
            return
        if self.stopping.is_set():
            await self._refuse(data, "Controller is stopping", "controller_stopping")
            return
        self.calls.submit(frame)

    async def _refuse(self, data: dict[str, Any], message: str, code: str) -> None:
        request_id = data.get("id")
        if not isinstance(request_id, str):
            return
        body = data.get("body")
        rpc_id = body.get("id") if isinstance(body, dict) else None
        await self.send(
            encode_response(
                request_id,
                error_body(rpc_id, message, code=code),
                self.calls.max_frame_bytes,
            )
        )
