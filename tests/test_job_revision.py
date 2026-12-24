# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""``revision`` on job pushes: who must pass it, and what Studio receives."""

from __future__ import annotations

from typing import Any

import pytest
import respx
from pydantic import SecretStr

from supervaizer.account import Account
from supervaizer.channel import OutboundChannel, PairingResult

from .fake_controller import API_URL, CREDENTIAL, HandlerLog, build_controller
from .fake_studio import events_of, mock_events

JOB_ID = "studio-job-1"


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield mock_events(router)


def paired_account() -> Account:
    return PairingResult(
        token=SecretStr(CREDENTIAL),
        server_id="remote-server-1",
        workspace="ws1",
        api_url=API_URL,
        ws_url="wss://studio.example.test/ws/controllers/",
        jwt_issuer=API_URL,
        jwks_url=f"{API_URL}/jwks/",
    ).account()


def account_of_a_channel() -> Account:
    controller = build_controller(HandlerLog())
    OutboundChannel(controller)
    assert controller.account is not None
    return controller.account


@pytest.mark.asyncio
async def test_the_revision_reaches_studio(studio: respx.Route) -> None:
    account = paired_account()
    await account.push_job_update(
        JOB_ID, job={"status": "in_progress"}, revision=0, workspace="ws1"
    )
    account.push_job_update_sync(
        JOB_ID, reason="next phase", revision=1, workspace="ws1"
    )

    sent = events_of(studio, "supervaizer.job.updated")
    assert [event["details"] for event in sent] == [
        {"job": {"status": "in_progress"}, "revision": 0},
        {"reason": "next phase", "revision": 1},
    ]


@pytest.mark.parametrize("make", [paired_account, account_of_a_channel])
@pytest.mark.asyncio
async def test_an_outbound_account_refuses_a_push_without_revision(
    make: Any, studio: respx.Route
) -> None:
    account = make()
    with pytest.raises(ValueError, match="revision"):
        await account.push_job_update(JOB_ID, job={"status": "completed"})
    with pytest.raises(ValueError, match="revision"):
        account.push_job_update_sync(JOB_ID, job={"status": "completed"})

    assert not studio.called


def test_an_account_of_an_http_controller_needs_no_revision(
    studio: respx.Route,
) -> None:
    account = build_controller(HandlerLog()).account
    assert account is not None
    account.push_job_update_sync(JOB_ID, job={"status": "completed"})

    [event] = events_of(studio, "supervaizer.job.updated")
    assert event["details"] == {"job": {"status": "completed"}}


@pytest.mark.parametrize("revision", [-1, True, 1.5, "2"])
def test_a_wrong_revision_is_refused(revision: Any, studio: respx.Route) -> None:
    with pytest.raises(ValueError, match="revision"):
        paired_account().push_job_update_sync(JOB_ID, revision=revision)

    assert not studio.called
