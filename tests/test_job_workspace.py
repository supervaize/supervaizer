# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The workspace of a job or chat post: the account methods.

An outbound controller posts each job and chat event to the workspace of its
job (``workspace=``, a slug). An HTTP controller that omits it posts what it
posted before. Every other post stays on the workspace of the account.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx

from supervaizer import job_push
from supervaizer.account import Account
from supervaizer.contracts import ActionRequest, EventType
from supervaizer.event import Event
from supervaizer.job_push import StaleRevisionResult

API = "https://studio.example.test"
OWNER_URL = f"{API}/w/owner-ws/api/v1/ctrl-events/"
GUEST_URL = f"{API}/w/guest-ws/api/v1/ctrl-events/"
JOB = "job-1"
# A revision far ahead of the clock (about eleven days): only a stale answer
# can move the counter there.
AHEAD = 10**9

# The job and chat posts, with the fields that each one needs.
REPLY = {"reply_to": "u1", "message_id": "m"}
POSTS: dict[str, dict[str, Any]] = {
    "push_job_update": {"job": {"status": "in_progress"}},
    "push_job_update_sync": {"reason": "r"},
    "request_job_refresh": {"reason": "r"},
    "request_job_refresh_sync": {"input": {"a": 1}},
    "push_chat_delta": {**REPLY, "seq": 1, "text": "hi"},
    "push_chat_delta_sync": {**REPLY, "seq": 2, "text": "yo"},
    "push_chat_message": {**REPLY, "text": "hello"},
    "push_chat_message_sync": {**REPLY, "text": "hello"},
}
# What an HTTP account sent for each post at 115fba82, as Studio reads it.
BEFORE: dict[str, tuple[str, dict[str, Any]]] = {
    "push_job_update": ("job.updated", {"job": {"status": "in_progress"}}),
    "push_job_update_sync": ("job.updated", {"reason": "r"}),
    "request_job_refresh": ("job.refresh_requested", {"reason": "r"}),
    "request_job_refresh_sync": ("job.refresh_requested", {"input": {"a": 1}}),
    "push_chat_delta": ("chat.delta", {**REPLY, "seq": 1, "text": "hi"}),
    "push_chat_delta_sync": ("chat.delta", {**REPLY, "seq": 2, "text": "yo"}),
    "push_chat_message": ("chat.message", {**REPLY, "status": "done", "text": "hello"}),
    "push_chat_message_sync": (
        "chat.message",
        {**REPLY, "status": "done", "text": "hello"},
    ),
}


def http_account() -> Account:
    return Account(workspace_id="owner-ws", api_key="k", api_url=API)


def outbound_account() -> Account:
    account = http_account()
    account.require_job_revision()
    return account


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router.post(url__regex=r".*/ctrl-events/$").mock(
            return_value=httpx.Response(201, json={"id": "event-1"})
        )


async def post(account: Account, name: str, job_id: str = JOB, **extra: Any) -> Any:
    fields = POSTS[name] | extra
    if name.startswith("push_job_update") and account._job_revision_required:
        fields.setdefault("revision", 7)
    result = getattr(account, name)(job_id, **fields)
    return await result if inspect.isawaitable(result) else result


def sent(route: respx.Route, call: int = -1) -> tuple[str, httpx.Headers, Any]:
    request = route.calls[call].request
    return str(request.url), request.headers, json.loads(request.content)


@pytest.mark.asyncio
@pytest.mark.parametrize("make", [outbound_account, http_account])
@pytest.mark.parametrize("name", POSTS)
async def test_a_job_or_chat_post_names_the_job_workspace_three_times(
    studio: respx.Route, name: str, make: Any
) -> None:
    await post(make(), name, workspace="guest-ws")

    url, headers, body = sent(studio)
    assert url == GUEST_URL
    assert headers["workspace"] == "guest-ws"
    assert body["workspace"] == "guest-ws"
    assert headers["Authorization"] == "Api-Key k"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", POSTS)
async def test_an_outbound_post_without_workspace_is_refused_before_any_request(
    studio: respx.Route, name: str
) -> None:
    with pytest.raises(ValueError, match=rf"^{name}\(job_id='job-1'\).*workspace="):
        await post(outbound_account(), name)
    assert not studio.called


@pytest.mark.asyncio
@pytest.mark.parametrize("make", [outbound_account, http_account])
@pytest.mark.parametrize("name", POSTS)
@pytest.mark.parametrize("blank", ["", "  "])
async def test_a_blank_workspace_is_refused_before_any_request(
    studio: respx.Route, name: str, make: Any, blank: str
) -> None:
    with pytest.raises(ValueError, match=rf"^{name}\(job_id='job-1'\).*not blank"):
        await post(make(), name, workspace=blank)
    assert not studio.called


@pytest.mark.asyncio
@pytest.mark.parametrize("name", POSTS)
async def test_an_http_post_without_workspace_is_the_post_of_before(
    studio: respx.Route, name: str
) -> None:
    await post(http_account(), name)

    url, headers, body = sent(studio)
    event_type, details = BEFORE[name]
    assert url == OWNER_URL
    assert {key: headers[key] for key in ("authorization", "workspace")} == {
        "authorization": "Api-Key k",
        "workspace": "owner-ws",
    }
    assert body == {
        "details": details,
        "event_type": f"supervaizer.{event_type}",
        "object_type": "job",
        "source": {"job": JOB},
        "workspace": "owner-ws",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
@pytest.mark.parametrize(
    "event_type",
    [EventType.SERVER_REGISTER, EventType.AGENT_REGISTER, EventType.EFFECT],
)
async def test_send_event_refuses_a_job_workspace_for_other_events(
    studio: respx.Route, event_type: EventType, sync: bool
) -> None:
    account = outbound_account()
    event = Event(
        type=event_type, account=account, source={}, object_type="x", details={}
    )
    with pytest.raises(ValueError, match="job and chat events only"):
        if sync:
            account.send_event_sync(None, event, workspace="guest-ws")
        else:
            await account.send_event(None, event, workspace="guest-ws")
    assert not studio.called

    await account.send_event(None, event)
    assert sent(studio)[0] == OWNER_URL


@pytest.mark.parametrize(
    "method",
    [
        "register_server",
        "register_server_sync",
        "register_agent",
        "register_agent_sync",
        "get_agent_by",
        "send_telemetry",
        "report_consumption",
    ],
)
def test_the_account_posts_take_no_job_workspace(method: str) -> None:
    assert "workspace" not in inspect.signature(getattr(Account, method)).parameters


def test_a_context_read_refuses_a_job_workspace() -> None:
    context = outbound_account().context
    with pytest.raises(ValueError, match="does not match"):
        context.search(query="q", expected_workspace_id="guest-ws")
    with pytest.raises(ValueError, match="does not match"):
        context.open(ref="r", expected_workspace_id="guest-ws")


def test_workspace_headers_change_only_the_workspace() -> None:
    account = http_account()
    assert account.workspace_headers() == account.api_headers
    assert account.workspace_headers("guest-ws") == {
        **account.api_headers,
        "workspace": "guest-ws",
    }
    assert account.api_headers["workspace"] == "owner-ws"
    for blank in ("", "  "):
        with pytest.raises(ValueError, match="not blank"):
            account.workspace_headers(blank)


def request_of(slug: str | None) -> ActionRequest:
    return ActionRequest.model_validate({
        "request_id": "request-1",
        "actor": {"user_id": "user-1"},
        "workspace": {"id": "guest-id", "slug": slug},
        "mission_id": "mission-1",
        "agent_slug": "agent-1",
        "surface": "job.start",
        "action": "job.start",
        "job_id": JOB,
    })


def test_job_workspace_is_the_slug_of_the_request_for_an_outbound_account() -> None:
    assert outbound_account().job_workspace(request_of("guest-ws")) == "guest-ws"
    assert outbound_account().job_workspace(request_of(" guest-ws ")) == "guest-ws"
    assert http_account().job_workspace(request_of("guest-ws")) is None


@pytest.mark.parametrize("slug", [None, "", "  "])
def test_job_workspace_refuses_a_request_without_slug(slug: str | None) -> None:
    with pytest.raises(ValueError, match="job-1.*no workspace.slug"):
        outbound_account().job_workspace(request_of(slug))
    assert http_account().job_workspace(request_of(slug)) is None


@pytest.mark.asyncio
async def test_one_job_has_one_revision_counter(studio: respx.Route) -> None:
    account = outbound_account()
    job_id = f"job-{uuid4()}"
    first = account.next_job_revision(job_id)
    studio.return_value = httpx.Response(
        409, json={"code": "stale_revision", "current_revision": first + AHEAD}
    )

    result = await post(
        account, "push_job_update", job_id, revision=first, workspace="guest-ws"
    )

    assert isinstance(result, StaleRevisionResult)
    assert sent(studio)[0] == GUEST_URL
    # The stale answer of guest-ws moved the counter that the account reads.
    assert account.next_job_revision(job_id) == first + AHEAD + 1
    keys = [key for key in job_push._revisions if key[2] == job_id]
    assert keys == [(API, "owner-ws", job_id)]
