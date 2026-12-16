"""A fake Studio written from the controller channel contract, version 1.

The WebSocket side is a real ``websockets`` server on localhost. The HTTPS side
(``ctrl-events``) is a ``respx`` mock, so the SDK account client runs unchanged.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections.abc import Callable
from typing import Any, Literal, Self

import httpx
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from supervaizer.account import Account
from supervaizer.channel import OutboundChannel
from supervaizer.contracts import ActionRequest, ActionResult
from supervaizer.controller_registry import Controller

CREDENTIAL = "svc-credential-9f8e7d6c5b4a"
API_URL = "https://studio.example.test"
EVENTS_URL = f"{API_URL}/w/ws1/api/v1/ctrl-events/"
ISSUER = "https://studio.example.test"
SERVER_ID = "remote-server-1"
STUDIO_SERVER_PK = "studio-server-pk"
STUDIO_AGENT_ID = "studio-agent-1"
AGENT_SLUG = "embedded-agent"
TIMEOUT = 5.0

SIGNING_KEY = ed25519.Ed25519PrivateKey.generate()
PUBLIC_KEY_PEM = (
    SIGNING_KEY
    .public_key()
    .public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    .decode("utf-8")
)


async def within(awaitable: Any, timeout: float = TIMEOUT) -> Any:
    return await asyncio.wait_for(awaitable, timeout)


async def until(predicate: Callable[[], Any], timeout: float = TIMEOUT) -> None:
    async def poll() -> None:
        while not predicate():
            await asyncio.sleep(0.005)

    await within(poll(), timeout)


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def signed_token(*scopes: str) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": f"supervaizer-server:{STUDIO_SERVER_PK}",
        "grant_id": "grant-1",
        "workspace_id": "workspace-1",
        "workspace_slug": "ws1",
        "agent_id": STUDIO_AGENT_ID,
        "agent_slug": AGENT_SLUG,
        "server_id": STUDIO_SERVER_PK,
        "scopes": ["supervaizer/action.invoke", *scopes],
        "iat": now,
        "exp": now + 300,
    }
    header = {"alg": "EdDSA", "typ": "JWT"}
    signing_input = (
        f"{_base64url(json.dumps(header).encode())}."
        f"{_base64url(json.dumps(claims).encode())}"
    )
    signature = SIGNING_KEY.sign(signing_input.encode("ascii"))
    return f"{signing_input}.{_base64url(signature)}"


def action_body(
    action: str = "job.start",
    *,
    rpc_id: str = "rpc-1",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "request_id": "request-1",
        "actor": {"user_id": "user-1"},
        "workspace": {"id": "workspace-1", "slug": "ws1"},
        "mission_id": "mission-1",
        "agent_slug": AGENT_SLUG,
        "surface": action,
        "action": action,
    }
    if idempotency_key is not None:
        params["idempotency_key"] = idempotency_key
    return {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "method": "supervaizer/action.invoke",
        "params": params,
    }


class StubAgent:
    slug = AGENT_SLUG
    id = "agent-1"
    registration = None
    parameters_setup = None

    def __init__(self) -> None:
        self.server_agent_id: str | None = None
        self.version = "1.0.0"

    @property
    def registration_info(self) -> dict[str, Any]:
        return {
            "name": "Embedded agent",
            "id": self.id,
            "slug": self.slug,
            "api_path": f"/agents/{self.slug}",
            "version": self.version,
            "server_agent_id": f"{self.server_agent_id}",
        }


class HandlerLog:
    """Handler of every action: records calls, and can wait for ``release``."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.release = asyncio.Event()
        self.release.set()
        self.fail = False
        self.message = "done"
        self.status: Literal["ok", "error"] = "ok"

    async def __call__(self, request: ActionRequest) -> ActionResult:
        self.calls.append(request.action)
        await self.release.wait()
        if self.fail:
            raise RuntimeError("handler failed")
        return ActionResult(status=self.status, message=self.message)


def build_controller(handler: HandlerLog, **kwargs: Any) -> Controller:
    controller = Controller(
        agents=[StubAgent()],
        account=Account(workspace_id="ws1", api_key=CREDENTIAL, api_url=API_URL),
        server_id=SERVER_ID,
        workspace_authorization={
            "enabled": True,
            "issuer": ISSUER,
            "public_key_pem": PUBLIC_KEY_PEM,
        },
        **kwargs,
    )
    for action in ("job.start", "job.sync"):
        controller.register_action(action, handler)
    return controller


def handshake_response(request: httpx.Request) -> httpx.Response:
    """Answer ``ctrl-events`` like Studio: a registration gets the handshake."""
    event = json.loads(request.content)
    answer: dict[str, Any] = {"id": "event-1"}
    if event["event_type"] == "server.register":
        answer["supervaizer_handshake"] = {
            "workspace_authorization": {
                "audience": f"supervaizer-server:{STUDIO_SERVER_PK}",
                "agents": [{"id": STUDIO_AGENT_ID, "slug": AGENT_SLUG}],
            }
        }
    return httpx.Response(201, json=answer)


def mock_events(router: respx.MockRouter) -> respx.Route:
    return router.post(EVENTS_URL).mock(side_effect=handshake_response)


def events_of(route: respx.Route, event_type: str) -> list[dict[str, Any]]:
    events = [json.loads(call.request.content) for call in route.calls]
    return [event for event in events if event["event_type"] == event_type]


class FakeConnection:
    def __init__(self, socket: ServerConnection, hello: dict[str, Any]) -> None:
        self.socket = socket
        self.hello = hello
        self.headers = socket.request.headers if socket.request else {}
        self.frames: list[dict[str, Any]] = []
        self._read: set[int] = set()

    async def request(
        self,
        request_id: str,
        body: dict[str, Any],
        *,
        token: str | None = None,
        deadline_ms: int = 5000,
    ) -> None:
        if token is None:
            token = signed_token("job.start", "job.sync")
        await self.socket.send(
            json.dumps({
                "type": "request",
                "id": request_id,
                "deadline_ms": deadline_ms,
                "workspace_authorization": token,
                "body": body,
            })
        )

    async def next_frame(self, frame_type: str) -> dict[str, Any]:
        """Return the next frame of ``frame_type`` that was not read yet."""

        def unread() -> list[int]:
            return [
                index
                for index, frame in enumerate(self.frames)
                if frame["type"] == frame_type and index not in self._read
            ]

        await until(unread)
        index = unread()[0]
        self._read.add(index)
        return self.frames[index]

    async def response(self) -> dict[str, Any]:
        return await self.next_frame("response")

    def count(self, frame_type: str) -> int:
        return sum(frame["type"] == frame_type for frame in self.frames)

    async def close(self, code: int, reason: str = "") -> None:
        await self.socket.close(code, reason)


class FakeStudio:
    def __init__(self, **welcome: Any) -> None:
        self.welcome: dict[str, Any] = {
            "type": "welcome",
            "session_id": "session-1",
            "heartbeat_s": 20,
            "max_frame_bytes": 8 * 1024 * 1024,
            "min_client_version": "1.0.0",
            "latest_client_version": "9.0.0",
        } | welcome
        self.connections: asyncio.Queue[FakeConnection] = asyncio.Queue()
        self.attempts = 0
        self.reject_status: int | None = None
        self.close_before_welcome: int | None = None

    async def __aenter__(self) -> Self:
        # A server logs the received credential at DEBUG. This one is not under test.
        quiet = logging.getLogger("fake_studio")
        quiet.setLevel(logging.WARNING)
        self._server = await serve(
            self._serve,
            "127.0.0.1",
            0,
            process_request=self._handshake,
            logger=quiet,
        )
        port = next(iter(self._server.sockets)).getsockname()[1]
        self.ws_url = f"ws://127.0.0.1:{port}/ws/controllers/"
        return self

    async def __aexit__(self, *_: object) -> None:
        self._server.close()
        await within(self._server.wait_closed())

    def _handshake(self, socket: ServerConnection, request: Any) -> Any:
        self.attempts += 1
        if self.reject_status is not None:
            return socket.respond(self.reject_status, "no\n")
        if request.headers.get("Authorization") != f"Bearer {CREDENTIAL}":
            return socket.respond(401, "bad credential\n")
        return None

    async def _serve(self, socket: ServerConnection) -> None:
        connection = None
        try:
            hello = json.loads(await socket.recv())
            if self.close_before_welcome is not None:
                await socket.close(self.close_before_welcome, "refused")
                return
            await socket.send(json.dumps(self.welcome))
            connection = FakeConnection(socket, hello)
            self.connections.put_nowait(connection)
            async for message in socket:
                connection.frames.append(json.loads(message))
        except ConnectionClosed:
            return

    async def connection(self) -> FakeConnection:
        return await within(self.connections.get())


class Running:
    """``async with`` a channel that runs; on exit it must stop cleanly."""

    def __init__(
        self, studio: FakeStudio, controller: Controller, **kwargs: Any
    ) -> None:
        kwargs.setdefault("delay", lambda attempt, code: 0.01)
        kwargs.setdefault("stop_grace_seconds", 1.0)
        self.channel = OutboundChannel(controller, ws_url=studio.ws_url, **kwargs)
        self.studio = studio

    async def __aenter__(self) -> Self:
        self.task = asyncio.create_task(self.channel.run())
        return self

    async def __aexit__(self, exc_type: object, *_: object) -> None:
        if not self.task.done():
            self.channel.stop()
        if exc_type is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            return
        await within(asyncio.gather(self.task, return_exceptions=True))

    async def connection(self) -> FakeConnection:
        """The next connection, or the error that ended ``run()``."""
        waiter = asyncio.ensure_future(self.studio.connections.get())
        done, _ = await asyncio.wait(
            {waiter, self.task}, timeout=TIMEOUT, return_when=asyncio.FIRST_COMPLETED
        )
        if waiter in done:
            return waiter.result()
        waiter.cancel()
        if self.task in done:
            raise AssertionError(f"run() ended: {self.task.result()!r}")
        raise AssertionError("The channel did not connect")
