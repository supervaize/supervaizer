# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Studio closes a socket on a frame above 64 KiB that is not a response."""

from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from supervaizer.channel import OutboundChannel
from supervaizer.channel.frames import encode_frame

from .fake_controller import HandlerLog, build_controller
from .fake_studio import FakeStudio, Running, until

pytestmark = pytest.mark.asyncio


async def _sent_reason(reason: str | BaseException) -> str:
    """The ``reason`` of the heartbeat that Studio receives."""
    async with (
        FakeStudio() as studio,
        Running(studio, build_controller(HandlerLog())) as running,
    ):
        connection = await running.connection()
        await connection.next_frame("heartbeat")
        running.channel.set_state("degraded", reason)
        await until(lambda: connection.frames[-1].get("state") == "degraded")
        return connection.frames[-1]["reason"]


def _validation_error() -> ValidationError:
    class Inner(BaseModel):
        count: int

    class Quota(BaseModel):
        left: int
        inner: Inner

    try:
        Quota.model_validate({"left": "payload-value", "inner": {"count": "x"}})
    except ValidationError as error:
        return error
    raise AssertionError("not raised")


@pytest.mark.parametrize(
    ("reason", "sent"),
    [
        ("model quota is empty", "model quota is empty"),
        ("x" * 500, "x" * 500),
        ("x" * 100_000, "x" * 500),
        ("😀" * 600, "😀" * 500),
        ("bad \ud800 text", "bad ? text"),
        (RuntimeError("quota is empty"), "RuntimeError: quota is empty"),
        (RuntimeError(), "RuntimeError"),
        (RuntimeError("y" * 100_000), "RuntimeError: " + "y" * 486),
    ],
    ids=["short", "limit", "long", "emoji", "surrogate", "exc", "empty", "long-exc"],
)
async def test_degraded_reason_is_bounded(
    reason: str | BaseException, sent: str
) -> None:
    assert await _sent_reason(reason) == sent


async def test_validation_error_reason_holds_no_input_value() -> None:
    sent = await _sent_reason(_validation_error())

    assert sent == "ValidationError: int_parsing at left; int_parsing at inner.count"


@pytest.mark.parametrize(
    "settings",
    [
        {"capabilities": ["c" * 1000] * 70},
        {"client_name": "n" * 70_000},
        {"client_version": "v" * 70_000},
    ],
    ids=["capabilities", "client_name", "client_version"],
)
async def test_hello_above_the_frame_limit_is_refused(
    settings: dict[str, Any],
) -> None:
    async with FakeStudio() as studio:
        with pytest.raises(ValueError, match="65536 bytes"):
            OutboundChannel(
                build_controller(HandlerLog()), ws_url=studio.ws_url, **settings
            )


async def test_hello_at_the_frame_limit_is_accepted() -> None:
    async with FakeStudio() as studio:

        def channel(name: str) -> OutboundChannel:
            return OutboundChannel(
                build_controller(HandlerLog()),
                ws_url=studio.ws_url,
                client_name=name,
            )

        hello = channel("n")._session._hello("0" * 64)
        longest = 1 + 65536 - len(encode_frame(hello).encode())

        channel("n" * longest)
        with pytest.raises(ValueError, match="65536 bytes"):
            channel("n" * (longest + 1))


async def test_environment_above_the_studio_column_is_refused() -> None:
    async with FakeStudio() as studio:
        controller = build_controller(HandlerLog())
        OutboundChannel(controller, ws_url=studio.ws_url, environment="e" * 255)
        with pytest.raises(ValueError, match="255 characters"):
            OutboundChannel(controller, ws_url=studio.ws_url, environment="e" * 256)
