# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Runs the ``request`` frames of a channel: dedupe, deadline, unsent responses.

The tasks belong to this object, not to a connection, so a call goes on when the
socket drops and its response leaves on the next connection.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from ..common import log
from ..controller_registry import Controller
from ..protocol.a2a.controller import (
    SUPERVAIZER_ACTION_INVOKE_METHOD,
    JsonRpcResponse,
    PreparedCall,
    prepare_json_rpc,
)
from .dedupe import (
    JOB_MESSAGE_TTL_SECONDS,
    JOB_START_TTL_SECONDS,
    REQUEST_TTL_SECONDS,
    DedupeStore,
    MemoryDedupeStore,
)
from .frames import (
    DEFAULT_MAX_FRAME_BYTES,
    RequestFrame,
    encode_response,
    error_body,
)

# Sends one encoded frame. False when there is no usable connection.
Sender = Callable[[str], Awaitable[bool]]

_DEADLINE_MARGIN_SECONDS = 0.5
# An unsent response is kept this long past its deadline. Studio ignores a late
# one, and a busy event loop must not drop one that is only just late.
_LATE_SECONDS = 5.0


class CallRunner:
    def __init__(
        self,
        controller: Controller,
        store: DedupeStore,
        send: Sender,
        ready: asyncio.Event,
    ) -> None:
        self._controller = controller
        self._store = store
        # Answers that the store refused to write. Without them a job could run twice.
        self._unwritten = MemoryDedupeStore()
        self._send = send
        self._ready = ready  # set once registration applied Studio's handshake
        self.max_frame_bytes = DEFAULT_MAX_FRAME_BYTES
        self._tasks: set[asyncio.Task[Any]] = set()
        self._answering: set[str] = set()
        self._running: dict[str, asyncio.Task[dict[str, Any]]] = {}
        # request id -> (response body, loop time of the request deadline)
        self._outbox: dict[str, tuple[dict[str, Any], float]] = {}

    def submit(self, frame: RequestFrame) -> None:
        """Start to answer one request. A repeat of a running id is ignored."""
        if frame.id in self._answering:
            return
        self._answering.add(frame.id)
        deadline = asyncio.get_running_loop().time() + frame.deadline_ms / 1000
        self._spawn(self._answer(frame, deadline)).add_done_callback(
            lambda _: self._answering.discard(frame.id)
        )

    async def flush(self) -> None:
        """Send the responses that have no confirmed send yet."""
        for request_id in list(self._outbox):
            entry = self._outbox.pop(request_id, None)
            if entry is None:
                continue
            body, deadline = entry
            if deadline + _LATE_SECONDS <= asyncio.get_running_loop().time():
                log.warning(
                    "[Channel] Response dropped: the caller stopped waiting. id={}",
                    request_id,
                )
                continue
            frame = encode_response(request_id, body, self.max_frame_bytes)
            sent = False
            try:
                sent = await self._send(frame)
            finally:
                # Also on cancellation: the connection can end during a send.
                if not sent:
                    self._outbox.setdefault(request_id, entry)
            if not sent:
                return

    async def drain(self, grace_seconds: float) -> None:
        """Wait up to ``grace_seconds`` for the running calls."""
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=grace_seconds)

    async def cancel(self) -> None:
        """Cancel the calls that still run, and wait until they end."""
        tasks = set(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _spawn(self, work: Any) -> asyncio.Task[Any]:
        task: asyncio.Task[Any] = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _answer(self, frame: RequestFrame, deadline: float) -> None:
        rpc_id = frame.body.get("id")
        work = self._spawn(self._resolve(frame))
        margin = min(_DEADLINE_MARGIN_SECONDS, frame.deadline_ms / 10_000)
        remaining = deadline - margin - asyncio.get_running_loop().time()
        done, _ = await asyncio.wait({work}, timeout=max(remaining, 0))
        if not done:
            log.warning("[Channel] Request passed its deadline. id={}", frame.id)
            await self._deliver(
                frame.id,
                error_body(rpc_id, "Deadline exceeded", code="deadline_exceeded"),
                deadline,
            )
            # The handler goes on: keep its real answer for a repeat of this id.
            body, key = await work
            if key is not None:
                await self._remember(key, body)
            return
        body, key = work.result()
        if key is None:
            await self._deliver(frame.id, body, deadline)
        else:
            await self._finish(frame.id, key, body, deadline)

    async def _resolve(self, frame: RequestFrame) -> tuple[dict[str, Any], str | None]:
        """Return the answer of one request, and the key that must keep it.

        The workspace check comes first: a refused request reads no stored answer,
        joins no running call, and leaves nothing behind.
        """
        rpc_id = frame.body.get("id")
        # The check needs the audience and agent ids of the registration.
        await self._ready.wait()
        try:
            prepared = await prepare_json_rpc(
                self._controller,
                frame.body,
                workspace_authorization_token=frame.workspace_authorization,
            )
            if isinstance(prepared, JsonRpcResponse):
                return _response_body(prepared), None
        except Exception:
            log.exception("[Channel] Dispatch failed. id={}", frame.id)
            return _dispatch_failure(rpc_id), None
        # A kept answer belongs to the workspace, agent and action that made it.
        request_key = json.dumps(["request", frame.id, *prepared.scope])
        try:
            cached = await self._lookup(request_key)
        except Exception:
            # Without the store the channel cannot know whether this request ran.
            log.exception("[Channel] Dedupe store read failed. id={}", frame.id)
            return _store_failure(rpc_id), None
        if cached is not None:
            return cached, None
        job_key = _idempotency_key(frame.body)
        execution = self._execution(
            frame, prepared, job_key[0] if job_key else request_key, job_key
        )
        return {**await execution, "id": rpc_id}, request_key

    def _execution(
        self,
        frame: RequestFrame,
        prepared: PreparedCall,
        key: str,
        job_key: tuple[str, float] | None,
    ) -> asyncio.Task[dict[str, Any]]:
        running = self._running.get(key)
        if running is None:
            running = self._spawn(self._execute(frame, prepared, job_key))
            self._running[key] = running
            running.add_done_callback(lambda _: self._running.pop(key, None))
        return running

    async def _execute(
        self,
        frame: RequestFrame,
        prepared: PreparedCall,
        job_key: tuple[str, float] | None,
    ) -> dict[str, Any]:
        if job_key is not None:
            try:
                cached = await self._lookup(job_key[0])
            except Exception:
                log.exception("[Channel] Dedupe store read failed. id={}", frame.id)
                return _store_failure(frame.body.get("id"))
            if cached is not None:
                return cached
        try:
            body = _response_body(await prepared.run())
        except Exception:
            log.exception("[Channel] Dispatch failed. id={}", frame.id)
            return _dispatch_failure(frame.body.get("id"))
        # A failed job.start or job.message is not kept: Studio may try the same
        # key again. A job.message that got chat.busy is such an answer.
        if job_key is not None and body.get("result", {}).get("status") == "ok":
            await self._remember(job_key[0], body, job_key[1])
        return body

    async def _lookup(self, key: str) -> dict[str, Any] | None:
        kept = await self._unwritten.get(key)
        return kept if kept is not None else await self._store.get(key)

    async def _remember(
        self, key: str, body: dict[str, Any], ttl: float = REQUEST_TTL_SECONDS
    ) -> None:
        try:
            await self._store.put(key, body, ttl)
        except Exception:
            log.exception(
                "[Channel] Dedupe store write failed. The answer is kept in this "
                "process only. key={}",
                key,
            )
            await self._unwritten.put(key, body, ttl)

    async def _finish(
        self, request_id: str, key: str, body: dict[str, Any], deadline: float
    ) -> None:
        await self._remember(key, body)
        await self._deliver(request_id, body, deadline)

    async def _deliver(
        self, request_id: str, body: dict[str, Any], deadline: float
    ) -> None:
        self._outbox[request_id] = (body, deadline)
        await self.flush()


def _response_body(response: JsonRpcResponse) -> dict[str, Any]:
    """Return the response as it goes into a frame: no null member but ``id``."""
    body = response.model_dump(mode="json")
    return {k: v for k, v in body.items() if v is not None or k == "id"}


def _dispatch_failure(rpc_id: Any) -> dict[str, Any]:
    return error_body(rpc_id, "Dispatch failed", code="dispatch_failed")


def _store_failure(rpc_id: Any) -> dict[str, Any]:
    return error_body(rpc_id, "Dedupe store failed", code="dedupe_store_failed")


# Actions that the channel deduplicates by ``idempotency_key``, and for how long.
_IDEMPOTENT_ACTIONS = {
    "job.start": JOB_START_TTL_SECONDS,
    "job.message": JOB_MESSAGE_TTL_SECONDS,
}


def _idempotency_key(body: dict[str, Any]) -> tuple[str, float] | None:
    """Return the dedupe key and time to live of a ``job.start`` or ``job.message``.

    The call needs an ``idempotency_key``. The key holds the action name, the
    workspace id, the agent slug and the idempotency key; its ``job.start`` form
    did not change.
    """
    if body.get("method") != SUPERVAIZER_ACTION_INVOKE_METHOD:
        return None
    params = body.get("params")
    if not isinstance(params, dict):
        return None
    action = params.get("action_request", params)
    if not isinstance(action, dict) or action.get("action") not in _IDEMPOTENT_ACTIONS:
        return None
    idempotency_key = action.get("idempotency_key")
    if not isinstance(idempotency_key, str) or not idempotency_key:
        return None
    workspace = action.get("workspace")
    workspace_id = workspace.get("id") if isinstance(workspace, dict) else None
    name = action["action"]
    key = json.dumps([name, workspace_id, action.get("agent_slug"), idempotency_key])
    return key, _IDEMPOTENT_ACTIONS[name]
