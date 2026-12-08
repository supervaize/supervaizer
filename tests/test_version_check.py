# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Tests for the isolated package version check."""

import pytest
from pytest_mock import MockerFixture

from supervaizer.utils import version_check


@pytest.mark.asyncio
async def test_get_latest_version_uses_the_expected_local_client_contract(
    mocker: MockerFixture,
) -> None:
    response = mocker.Mock()
    response.json.return_value = {"info": {"version": "1.15.0"}}
    client = mocker.Mock()
    client.get = mocker.AsyncMock(return_value=response)
    client_context = mocker.MagicMock()
    client_context.__aenter__.return_value = client
    async_client = mocker.patch.object(
        version_check.httpx, "AsyncClient", return_value=client_context
    )

    latest = await version_check.get_latest_version()

    assert latest == "1.15.0"
    async_client.assert_called_once_with(timeout=10.0)
    client.get.assert_awaited_once_with("https://pypi.org/pypi/supervaizer/json")
    response.raise_for_status.assert_called_once_with()


@pytest.mark.asyncio
async def test_check_is_latest_version_preserves_an_unknown_fetch_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unknown_latest_version() -> str | None:
        return None

    monkeypatch.setattr(version_check, "get_latest_version", unknown_latest_version)

    assert await version_check.check_is_latest_version() == (True, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("current", "latest", "expected_is_latest"),
    [
        ("2.10.0", "2.10.0", True),
        ("2.9.0", "2.10.0", False),
    ],
)
async def test_check_is_latest_version_compares_semantic_versions(
    monkeypatch: pytest.MonkeyPatch,
    current: str,
    latest: str,
    expected_is_latest: bool,
) -> None:
    async def fetched_latest_version() -> str:
        return latest

    monkeypatch.setattr(version_check.__version__, "VERSION", current)
    monkeypatch.setattr(version_check, "get_latest_version", fetched_latest_version)

    assert await version_check.check_is_latest_version() == (expected_is_latest, latest)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("current", "latest", "expected_is_latest"),
    [
        ("2.10.0", "2.10.0", True),
        ("2.11.0", "2.10.0", True),
        ("2.09.0", "2.10.0", False),
    ],
)
async def test_check_is_latest_version_without_packaging(
    monkeypatch: pytest.MonkeyPatch,
    current: str,
    latest: str,
    expected_is_latest: bool,
) -> None:
    async def fetched_latest_version() -> str:
        return latest

    monkeypatch.setattr(version_check, "_version_module", None)
    monkeypatch.setattr(version_check.__version__, "VERSION", current)
    monkeypatch.setattr(version_check, "get_latest_version", fetched_latest_version)

    assert await version_check.check_is_latest_version() == (expected_is_latest, latest)
