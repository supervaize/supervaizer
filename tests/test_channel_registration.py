# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Registration of a real ``Agent``, and a host error in what it declares."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx

from supervaizer.account import Account
from supervaizer.agent import Agent
from supervaizer.channel import OutboundChannel
from supervaizer.controller_registry import Controller

from .fake_controller import (
    API_URL,
    CREDENTIAL,
    ISSUER,
    PUBLIC_KEY_PEM,
    SERVER_ID,
    STUDIO_AGENT_ID,
    STUDIO_SERVER_PK,
    HandlerLog,
    StubAgent,
    build_controller,
)
from .fake_studio import FakeStudio, Running, events_of, mock_events, until, within

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def studio_events(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


async def test_a_real_agent_registers_once(
    agent_fixture: Agent, studio_events: respx.Route
) -> None:
    handshake = {
        "workspace_authorization": {
            "audience": f"supervaizer-server:{STUDIO_SERVER_PK}",
            "agents": [{"id": STUDIO_AGENT_ID, "slug": agent_fixture.slug}],
        }
    }
    studio_events.mock(
        side_effect=None,
        return_value=httpx.Response(201, json={"supervaizer_handshake": handshake}),
    )
    controller = Controller(
        agents=[agent_fixture],
        account=Account(workspace_id="ws1", api_key=CREDENTIAL, api_url=API_URL),
        server_id=SERVER_ID,
        workspace_authorization={
            "enabled": True,
            "issuer": ISSUER,
            "public_key_pem": PUBLIC_KEY_PEM,
        },
    )
    async with FakeStudio() as studio, Running(studio, controller) as running:
        first = await running.connection()
        await until(lambda: agent_fixture.server_agent_id == STUDIO_AGENT_ID)
        await first.close(1012)
        second = await running.connection()
        await second.next_frame("heartbeat")

    # Studio's agent id does not count as a change.
    assert second.hello["registration_digest"] == first.hello["registration_digest"]
    [registration] = events_of(studio_events, "server.register")
    assert registration["details"]["agents"][0]["slug"] == agent_fixture.slug


async def test_a_wrong_registration_info_ends_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(agent: StubAgent) -> dict[str, Any]:
        raise ValueError("wrong registration_info")

    async with FakeStudio() as studio:
        channel = OutboundChannel(build_controller(HandlerLog()), ws_url=studio.ws_url)
        monkeypatch.setattr(StubAgent, "registration_info", property(broken))
        with pytest.raises(ValueError, match="wrong registration_info"):
            await within(channel.run())

    assert studio.attempts == 0
