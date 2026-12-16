# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Host side: pairing, event sink, missing settings, secrets in logs."""

from __future__ import annotations

import logging
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from supervaizer.account import Account
from supervaizer.channel import (
    OutboundChannel,
    PairingError,
    PairingResult,
    StudioEventSink,
    pair,
)
from supervaizer.common import log
from supervaizer.controller_registry import Controller

from .fake_controller import (
    API_URL,
    CREDENTIAL,
    ISSUER,
    HandlerLog,
    StubAgent,
    action_body,
    build_controller,
)
from .fake_studio import (
    FakeStudio,
    Running,
    events_of,
    mock_events,
    until,
)

pytestmark = pytest.mark.asyncio

PAIR_URL = f"{API_URL}/api/v1/controllers/pair/"
CODE = "PAIR-CODE-1234"
ANSWER = {
    "token": CREDENTIAL,
    "server_id": "remote-server-1",
    "workspace": "ws1",
    "api_url": API_URL,
    "ws_url": "wss://studio.example.test/ws/controllers/",
    "jwt_issuer": ISSUER,
    "jwks_url": f"{API_URL}/.well-known/jwks.json",
}


@pytest.fixture(autouse=True)
def router(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as mock:
        yield mock


@pytest.fixture
def all_logs(caplog: pytest.LogCaptureFixture) -> Any:
    """Every stdlib and loguru record, at DEBUG."""
    records: list[str] = []
    sink = log.add(lambda message: records.append(str(message)), level="TRACE")
    caplog.set_level(logging.DEBUG)
    for name in ("httpx", "httpcore", "websockets", "supervaizer.channel"):
        caplog.set_level(logging.DEBUG, logger=name)
    yield lambda: "\n".join([*records, *(r.getMessage() for r in caplog.records)])
    log.remove(sink)


async def pair_now(api_url: str = API_URL) -> PairingResult:
    return await pair(api_url, CODE, client_name="host", client_version="1.2.3")


async def test_pairing_exchanges_the_code(
    router: respx.MockRouter, all_logs: Any
) -> None:
    route = router.post(PAIR_URL).respond(201, json=ANSWER)
    result = await pair(
        API_URL, CODE, client_name="host", client_version="1.2.3", label="laptop"
    )

    assert b'"label":"laptop"' in route.calls.last.request.content.replace(b" ", b"")
    assert result.token == SecretStr(CREDENTIAL)
    assert CREDENTIAL not in repr(result) + str(result.model_dump())
    account = result.account()
    assert account.api_headers["Authorization"] == f"Api-Key {CREDENTIAL}"
    assert account.url_event == f"{API_URL}/w/ws1/api/v1/ctrl-events/"
    settings = result.workspace_authorization()
    assert (settings.enabled, settings.issuer) == (True, ISSUER)
    assert settings.jwks_url == ANSWER["jwks_url"]
    assert CREDENTIAL not in all_logs()
    assert CODE not in all_logs()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"detail": f"code {CODE} expired"}),
        httpx.Response(429, text="slow down"),
        httpx.Response(201, text="not json"),
        httpx.Response(201, json={"token": CREDENTIAL}),
        httpx.Response(201, json=ANSWER | {"server_id": 7}),
    ],
)
async def test_pairing_failures_hold_no_secret(
    response: httpx.Response, router: respx.MockRouter, all_logs: Any
) -> None:
    router.post(PAIR_URL).mock(return_value=response)
    with pytest.raises(PairingError) as error:
        await pair_now()

    assert error.value.status_code == response.status_code
    text = str(error.value) + repr(error.value.__cause__) + all_logs()
    assert CODE not in text
    assert CREDENTIAL not in text
    assert error.value.__suppress_context__ or response.status_code >= 400


@pytest.mark.parametrize(
    ("field", "url"),
    [
        ("api_url", "http://studio.example.test"),
        ("jwks_url", "http://studio.example.test/jwks/"),
        ("ws_url", "ws://studio.example.test/ws/controllers/"),
    ],
)
async def test_pairing_refuses_a_plain_url_from_studio(
    field: str, url: str, router: respx.MockRouter
) -> None:
    router.post(PAIR_URL).respond(201, json=ANSWER | {field: url})
    with pytest.raises(PairingError, match=field):
        await pair_now()


async def test_pairing_accepts_plain_urls_on_localhost(
    router: respx.MockRouter,
) -> None:
    local = {
        "api_url": "http://localhost:8000",
        "jwks_url": "http://127.0.0.1:8000/jwks/",
        "ws_url": "ws://localhost:8000/ws/controllers/",
    }
    router.post(PAIR_URL).respond(201, json=ANSWER | local)
    assert (await pair_now()).api_url == local["api_url"]


async def test_the_credential_never_goes_to_a_plain_api_url() -> None:
    account = Account(
        workspace_id="ws1",
        api_key=CREDENTIAL,
        api_url="http://studio.example.test",
    )
    with pytest.raises(ValueError, match="api_url"):
        StudioEventSink(account)
    with pytest.raises(ValueError, match="api_url"):
        OutboundChannel(
            controller_without(account=account),
            ws_url="wss://studio.example.test/ws/controllers/",
        )


async def test_pairing_error_holds_no_part_of_a_cut_code(
    router: respx.MockRouter,
) -> None:
    # The code starts before the 500-character cut and ends after it.
    router.post(PAIR_URL).respond(400, text="x" * 494 + CODE)
    with pytest.raises(PairingError) as error:
        await pair_now()
    assert CODE[:6] not in str(error.value)


async def test_pairing_without_an_answer(router: respx.MockRouter) -> None:
    router.post(PAIR_URL).mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(PairingError) as error:
        await pair_now()
    assert error.value.status_code is None


async def test_pairing_refuses_plain_http() -> None:
    with pytest.raises(ValueError, match="https"):
        await pair_now("http://studio.example.test")


async def test_a_channel_session_logs_no_credential(
    router: respx.MockRouter, all_logs: Any
) -> None:
    events = mock_events(router)
    handler = HandlerLog()
    async with FakeStudio() as studio:
        controller = build_controller(handler)
        controller.event_sink = StudioEventSink(controller.account)
        async with Running(studio, controller) as running:
            connection = await running.connection()
            await connection.request("req-1", action_body())
            await connection.response()
            await until(lambda: events_of(events, "supervaizer.effect"))
            await connection.close(1012)
            await running.connection()

    assert "session_id" in all_logs()
    assert CREDENTIAL not in all_logs()


async def test_event_sink_posts_effects_in_order(router: respx.MockRouter) -> None:
    events = mock_events(router)
    account = build_controller(HandlerLog()).account
    sink = StudioEventSink(account)
    for number in range(3):
        sink.publish("supervaizer.effect", {"agent_slug": "a", "request_id": number})
    await sink.aclose()

    sent = events_of(events, "supervaizer.effect")
    assert [event["details"]["request_id"] for event in sent] == [0, 1, 2]
    assert sent[0]["source"] == {"agent": "a"}
    assert sent[0]["workspace"] == "ws1"
    headers = events.calls.last.request.headers
    assert headers["Authorization"] == f"Api-Key {CREDENTIAL}"
    assert sink.failed_event_count == 0


async def test_event_sink_counts_failed_and_dropped_events(
    router: respx.MockRouter,
) -> None:
    router.post(f"{API_URL}/w/ws1/api/v1/ctrl-events/").respond(500)
    sink = StudioEventSink(build_controller(HandlerLog()).account, max_pending=1)
    sink.publish("supervaizer.effect", {})
    sink.publish("supervaizer.effect", {})  # over max_pending: dropped
    await sink.aclose()

    assert sink.failed_event_count == 2


async def test_stop_sends_the_events_that_wait(router: respx.MockRouter) -> None:
    events = mock_events(router)
    async with FakeStudio() as studio:
        controller = build_controller(HandlerLog())
        controller.event_sink = sink = StudioEventSink(controller.account)
        async with Running(studio, controller) as running:
            connection = await running.connection()
            await connection.request("req-1", action_body())
            await connection.response()

    assert len(events_of(events, "supervaizer.effect")) == 1
    assert not sink._pending


def controller_without(**overrides: Any) -> Controller:
    settings: dict[str, Any] = {
        "agents": [StubAgent()],
        "account": build_controller(HandlerLog()).account,
        "server_id": "remote-server-1",
        "workspace_authorization": {
            "enabled": True,
            "issuer": ISSUER,
            "jwks_url": ANSWER["jwks_url"],
        },
    }
    return Controller(**settings | overrides)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"account": None}, "account"),
        ({"server_id": None}, "server_id"),
        ({"workspace_authorization": None}, "workspace_authorization"),
        ({"agents": []}, "agent"),
        ({"agents": [object()]}, "registration_info"),
    ],
)
async def test_a_missing_setting_is_an_error(
    overrides: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        OutboundChannel(controller_without(**overrides))


async def test_ws_url_defaults_to_the_api_host() -> None:
    channel = OutboundChannel(controller_without())
    assert channel.ws_url == "wss://studio.example.test/ws/controllers/"


async def test_plain_ws_to_another_host_is_refused() -> None:
    with pytest.raises(ValueError, match="wss"):
        OutboundChannel(controller_without(), ws_url="ws://studio.example.test/ws/")
