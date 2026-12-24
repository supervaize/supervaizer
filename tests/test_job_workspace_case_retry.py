# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A refused ``Case.start`` leaves no case behind, so a retry works."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx

from supervaizer import Case, JobWorkspaceError

from .test_job_workspace import GUEST_URL, OWNER_URL, http_account, outbound_account


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.Route]:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    with respx.mock(assert_all_called=False) as router:
        yield router.post(url__regex=r".*/ctrl-events/$").mock(
            return_value=httpx.Response(201, json={"id": "event-1"})
        )


async def start(sync: bool, **fields: Any) -> Case:
    fields = {"name": "c", "description": "d", **fields}
    if sync:
        return Case.start_sync(**fields)
    return await Case.start(**fields)


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
@pytest.mark.parametrize(
    "refused", [{}, {"workspace": ""}, {"workspace": "  "}, {"workspace": "a/b"}]
)
async def test_a_refused_start_leaves_no_case_and_a_retry_works(
    studio: respx.Route, sync: bool, refused: dict[str, str]
) -> None:
    account = outbound_account()
    job_id, case_id = f"job-{uuid4()}", f"case-{uuid4()}"
    method = "send_start_case_sync" if sync else "send_start_case"

    with pytest.raises(JobWorkspaceError, match=rf"^{method}\(job_id='{job_id}'\)"):
        await start(sync, job_id=job_id, case_id=case_id, account=account, **refused)
    assert not studio.called

    case = await start(
        sync, job_id=job_id, case_id=case_id, account=account, workspace="guest-ws"
    )

    assert case.id == case_id
    assert case.workspace == "guest-ws"
    assert studio.call_count == 1
    assert str(studio.calls[0].request.url) == GUEST_URL


@pytest.mark.asyncio
@pytest.mark.parametrize("sync", [False, True])
async def test_an_http_start_posts_as_before(studio: respx.Route, sync: bool) -> None:
    job_id, case_id = f"job-{uuid4()}", f"case-{uuid4()}"
    case = await start(sync, job_id=job_id, case_id=case_id, account=http_account())

    assert case.workspace is None
    assert studio.call_count == 1
    request = studio.calls[0].request
    body = json.loads(request.content)
    assert str(request.url) == OWNER_URL
    assert request.headers["workspace"] == "owner-ws"
    assert body["workspace"] == "owner-ws"
    assert body["source"] == {"job": job_id}
    assert [sent["id"] for sent in body["details"]["cases"]] == [case_id]
    assert "workspace" not in body["details"]["cases"][0]
