# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Tests for _extract_client_ip and TRUSTED_PROXIES handling."""

import ipaddress

import pytest

from supervaizer.access.client_ip import _extract_client_ip


def _make_scope(peer_ip: str, xff: str = "") -> dict:
    """Build a minimal ASGI scope dict."""
    headers = []
    if xff:
        headers.append((b"x-forwarded-for", xff.encode()))
    return {
        "type": "http",
        "client": (peer_ip, 12345),
        "headers": headers,
    }


@pytest.mark.parametrize(
    ("trusted", "peer", "xff", "expected"),
    [
        pytest.param([], "1.2.3.4", "", "1.2.3.4", id="peer"),
        pytest.param([], "1.2.3.4", "9.9.9.9, 8.8.8.8", "1.2.3.4", id="xff-ignored"),
        pytest.param([], "", "", "", id="empty-peer"),
        pytest.param([], "not-an-ip", "", "", id="malformed-peer"),
        pytest.param(
            ["10.0.0.0/8"],
            "10.0.0.1",
            "203.0.113.5, 10.0.0.1",
            "203.0.113.5",
            id="trusted-peer-uses-leftmost-xff",
        ),
        pytest.param(
            ["10.0.0.0/8"], "1.2.3.4", "9.9.9.9", "1.2.3.4", id="untrusted-peer"
        ),
        pytest.param(["10.0.0.0/8"], "10.0.0.2", "", "10.0.0.2", id="no-xff"),
        pytest.param(
            ["10.0.0.0/8"],
            "10.0.0.1",
            "not-an-ip, 10.0.0.1",
            "10.0.0.1",
            id="malformed-xff",
        ),
        pytest.param(["10.0.0.0/8"], "10.0.0.5", "  ", "10.0.0.5", id="blank-xff"),
    ],
)
def test_client_ip_uses_xff_only_from_a_trusted_peer(
    monkeypatch: pytest.MonkeyPatch,
    trusted: list[str],
    peer: str,
    xff: str,
    expected: str,
) -> None:
    monkeypatch.setattr(
        "supervaizer.access.client_ip.TRUSTED_PROXIES",
        [ipaddress.ip_network(network) for network in trusted],
    )
    assert _extract_client_ip(_make_scope(peer, xff=xff)) == expected


def test_missing_client_returns_empty() -> None:
    scope = {"type": "http", "client": None, "headers": []}
    assert _extract_client_ip(scope) == ""
