"""The connection: hello, registration, heartbeat, reconnect, close codes, stop."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
import respx

from supervaizer.__version__ import VERSION
from supervaizer.channel import (
    ChannelCredentialRejected,
    ChannelRegistrationError,
    ChannelStopReason,
    ChannelVersionRejected,
    OutboundChannel,
    reconnect_delay,
)
from supervaizer.contracts import CONTROLLER_CONTRACT_VERSION

from .fake_studio import (
    AGENT_SLUG,
    CREDENTIAL,
    SERVER_ID,
    STUDIO_SERVER_PK,
    FakeStudio,
    HandlerLog,
    Running,
    action_body,
    build_controller,
    events_of,
    handshake_response,
    mock_events,
    until,
    within,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


async def test_hello_welcome_registration_and_heartbeat(
    studio_events: respx.Route,
) -> None:
    controller = build_controller(HandlerLog())
    async with FakeStudio() as studio, Running(studio, controller) as running:
        connection = await running.connection()
        heartbeat = await connection.next_frame("heartbeat")
        await until(lambda: studio_events.calls)
        await until(lambda: controller.workspace_authorization.audience)
        assert running.channel.connected

    assert not running.channel.connected
    assert connection.headers["Authorization"] == f"Bearer {CREDENTIAL}"
    assert "Origin" not in connection.headers
    hello = connection.hello
    digest = hello.pop("registration_digest")
    assert len(digest) == 64
    assert hello == {
        "type": "hello",
        "protocol": 1,
        "client_name": "supervaizer",
        "client_version": VERSION,
        "sdk_version": VERSION,
        "contract_version": CONTROLLER_CONTRACT_VERSION,
        "agents": [AGENT_SLUG],
        "capabilities": [],
    }
    assert heartbeat == {"type": "heartbeat", "state": "ready"}
    [registration] = events_of(studio_events, "server.register")
    assert registration["workspace"] == "ws1"
    details = registration["details"]
    assert (details["url"], details["transport"]) == ("", "outbound_channel")
    assert details["server_id"] == SERVER_ID
    assert "api_key" not in details
    request = studio_events.calls.last.request
    assert request.headers["Authorization"] == f"Api-Key {CREDENTIAL}"
    assert controller.workspace_authorization.audience == (
        f"supervaizer-server:{STUDIO_SERVER_PK}"
    )


async def test_heartbeat_repeats_and_reports_the_state() -> None:
    async with (
        FakeStudio(heartbeat_s=0.05) as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        connection = await running.connection()
        await until(lambda: connection.count("heartbeat") >= 3)
        running.channel.set_state("degraded", "model quota is empty")
        await until(lambda: connection.frames[-1].get("state") == "degraded")

    assert connection.frames[-1]["reason"] == "model quota is empty"


@pytest.mark.parametrize(
    ("state", "reason"), [("degraded", None), ("ready", "x"), ("down", "x")]
)
async def test_invalid_state_is_refused(state: Any, reason: str | None) -> None:
    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        with pytest.raises(ValueError):
            channel.set_state(state, reason)


@pytest.mark.parametrize("code", [1012, 1001, 1011])
async def test_reconnects_after_a_routine_close(
    code: int, studio_events: respx.Route
) -> None:
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        first = await running.connection()
        await until(lambda: studio_events.calls)
        await first.close(code)
        second = await running.connection()
        await second.next_frame("heartbeat")

    assert second.hello["registration_digest"] == first.hello["registration_digest"]
    # Same digest: the controller does not register again.
    assert len(events_of(studio_events, "server.register")) == 1


async def test_registers_again_when_the_digest_changed(
    studio_events: respx.Route,
) -> None:
    controller = build_controller(HandlerLog())
    async with FakeStudio() as studio, Running(studio, controller) as running:
        first = await running.connection()
        await until(lambda: controller.agents[0].server_agent_id)
        controller.agents[0].version = "2.0.0"
        await first.close(1012)
        second = await running.connection()
        await until(lambda: len(events_of(studio_events, "server.register")) == 2)

    assert second.hello["registration_digest"] != first.hello["registration_digest"]


async def test_response_is_sent_after_a_reconnect() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler)) as running,
    ):
        first = await running.connection()
        await first.request("req-1", action_body())
        await until(lambda: handler.calls)
        await first.close(1012)
        await until(lambda: not running.channel.connected)
        handler.release.set()
        second = await running.connection()
        response = await second.response()

    assert first.count("response") == 0
    assert response["id"] == "req-1"
    assert handler.calls == ["job.start"]


async def test_response_is_dropped_when_the_caller_stopped_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("supervaizer.channel.calls._LATE_SECONDS", 0.0)
    handler = HandlerLog()
    handler.release.clear()
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(handler), delay=lambda a, c: 0.6) as running,
    ):
        first = await running.connection()
        await first.request("req-1", action_body(), deadline_ms=300)
        await until(lambda: handler.calls)
        await first.close(1012)
        second = await running.connection()
        await second.next_frame("heartbeat")
        await asyncio.sleep(0.05)

    assert second.count("response") == 0


async def test_close_4401_stops_and_raises() -> None:
    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.close(4401)
        with pytest.raises(ChannelCredentialRejected):
            await within(task)

    assert studio.attempts == 1


async def test_close_4409_stops_without_a_new_connection() -> None:
    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.close(4409)
        assert await within(task) is ChannelStopReason.REPLACED

    assert studio.attempts == 1


async def test_close_4426_raises_with_the_versions_of_welcome() -> None:
    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.close(4426, "update required")
        with pytest.raises(ChannelVersionRejected) as error:
            await within(task)

    assert error.value.min_client_version == "1.0.0"
    assert error.value.latest_client_version == "9.0.0"
    assert "update required" in str(error.value)


@pytest.mark.parametrize(
    ("code", "expected"),
    [(4426, ChannelVersionRejected), (4401, ChannelCredentialRejected)],
)
async def test_final_close_before_welcome(code: int, expected: type[Exception]) -> None:
    async with FakeStudio() as studio:
        studio.close_before_welcome = code
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        with pytest.raises(expected) as error:
            await within(channel.run())

    assert getattr(error.value, "min_client_version", None) is None
    assert studio.attempts == 1


@pytest.mark.parametrize("status", [401, 403])
async def test_refused_handshake_is_final(status: int) -> None:
    async with FakeStudio() as studio:
        studio.reject_status = status
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        with pytest.raises(ChannelCredentialRejected):
            await within(channel.run())

    assert studio.attempts == 1


async def test_server_error_on_handshake_is_retried_with_backoff() -> None:
    attempts: list[int] = []

    def delay(attempt: int, code: int | None) -> float:
        attempts.append(attempt)
        return 0.001

    async with FakeStudio() as studio:
        studio.reject_status = 503
        controller = build_controller(HandlerLog())
        async with Running(studio, controller, delay=delay) as running:
            await until(lambda: len(attempts) >= 3)
            studio.reject_status = None
            await running.connection()

    assert attempts[:3] == [0, 1, 2]


@pytest.mark.parametrize("status", [400, 403])
async def test_refused_registration_stops_and_raises(
    status: int, studio_events: respx.Route
) -> None:
    studio_events.mock(side_effect=None, return_value=respx.MockResponse(status))
    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        with pytest.raises(ChannelRegistrationError, match=str(status)):
            await within(channel.run())


async def test_failed_registration_is_retried(studio_events: respx.Route) -> None:
    answers = [respx.MockResponse(503)]
    studio_events.mock(
        side_effect=lambda request: (
            answers.pop() if answers else handshake_response(request)
        )
    )
    controller = build_controller(HandlerLog())
    async with FakeStudio() as studio, Running(studio, controller) as running:
        await running.connection()
        await running.connection()
        await until(lambda: controller.agents[0].server_agent_id)


async def test_backoff_stays_between_1_and_30_seconds() -> None:
    delays = [reconnect_delay(n, None) for n in range(40) for _ in range(50)]
    assert min(delays) >= 1.0
    assert max(delays) <= 30.0
    assert max(reconnect_delay(0, None) for _ in range(50)) <= 2.0
    assert min(reconnect_delay(30, None) for _ in range(50)) >= 15.0
    assert len(set(delays)) > 100  # jitter


async def test_backoff_after_1012_is_immediate_with_jitter() -> None:
    delays = [reconnect_delay(9, 1012) for _ in range(100)]
    assert 0.0 <= min(delays) < max(delays) <= 1.0


async def test_stop_lets_the_running_call_answer_and_leaves_no_task() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with FakeStudio() as studio:
        before = asyncio.all_tasks()
        channel = OutboundChannel(
            build_controller(handler), ws_url=studio.ws_url, stop_grace_seconds=2.0
        )
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.request("req-1", action_body())
        await until(lambda: handler.calls)
        channel.stop()
        await asyncio.sleep(0.05)
        await connection.request("req-2", action_body("job.sync"))
        refused = await connection.response()
        handler.release.set()
        answered = await connection.response()
        assert await within(task) is ChannelStopReason.STOPPED
        await until(lambda: connection.socket.state.name == "CLOSED")
        await until(lambda: not (asyncio.all_tasks() - before))

    assert refused["body"]["error"]["data"] == {"code": "controller_stopping"}
    assert answered["id"] == "req-1"
    assert connection.socket.close_code == 1000


async def test_stop_cancels_a_call_that_does_not_end() -> None:
    handler = HandlerLog()
    handler.release.clear()
    async with FakeStudio() as studio:
        before = asyncio.all_tasks()
        channel = OutboundChannel(
            build_controller(handler), ws_url=studio.ws_url, stop_grace_seconds=0.05
        )
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.request("req-1", action_body())
        await until(lambda: handler.calls)
        channel.stop()
        await within(task)
        await until(lambda: not (asyncio.all_tasks() - before))


async def test_stop_during_the_backoff_wait() -> None:
    async with FakeStudio() as studio:
        studio.reject_status = 503
        channel = OutboundChannel(
            build_controller(HandlerLog()),
            ws_url=studio.ws_url,
            delay=lambda attempt, code: 30.0,
        )
        task = asyncio.create_task(channel.run())
        await until(lambda: studio.attempts)
        channel.stop()
        assert await within(task) is ChannelStopReason.STOPPED


async def test_cancelling_run_leaves_no_task() -> None:
    async with FakeStudio() as studio:
        before = asyncio.all_tasks()
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        task = asyncio.create_task(channel.run())
        connection = await studio.connection()
        await connection.next_frame("heartbeat")
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await within(task)
        await until(lambda: not (asyncio.all_tasks() - before))
        assert not channel.connected
