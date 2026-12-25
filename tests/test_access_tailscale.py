# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Tests for require_tailscale dependency."""

import ipaddress
from unittest.mock import patch

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from supervaizer.access import tailscale as ts_module
from supervaizer.access.tailscale import require_tailscale


def _make_app(peer_ip: str) -> FastAPI:
    """Build a minimal FastAPI app with require_tailscale on a single route."""
    app = FastAPI()

    @app.get("/protected", dependencies=[Depends(require_tailscale)])
    def protected_route() -> dict:
        return {"ok": True}

    return app


class TestRequireTailscale:
    """HTTP surface tests for require_tailscale."""

    def test_tailscale_ip_passes_when_patched(self: "TestRequireTailscale") -> None:
        """Explicitly mock _extract_client_ip to return a Tailscale IP — should return 200."""
        app = _make_app("100.64.0.5")

        with patch.object(ts_module, "_extract_client_ip", return_value="100.64.0.5"):
            client = TestClient(app)
            response = client.get("/protected")

        assert response.status_code == 200
        assert response.json() == {"ok": True}

    def test_non_tailscale_ip_denied(self: "TestRequireTailscale") -> None:
        """IP outside Tailscale range should get 403."""
        app = _make_app("1.2.3.4")

        with patch.object(ts_module, "_extract_client_ip", return_value="1.2.3.4"):
            client = TestClient(app)
            response = client.get("/protected")

        assert response.status_code == 403
        assert "Tailscale" in response.json()["detail"]

    @pytest.mark.parametrize(
        ("ip", "status"),
        [
            ("", 403),  # extraction failure
            ("100.127.255.255", 200),  # last address in 100.64.0.0/10
            ("100.128.0.0", 403),  # just outside 100.64.0.0/10
        ],
    )
    def test_tailscale_range_boundary(
        self: "TestRequireTailscale", ip: str, status: int
    ) -> None:
        app = _make_app(ip)

        with patch.object(ts_module, "_extract_client_ip", return_value=ip):
            client = TestClient(app)
            response = client.get("/protected")

        assert response.status_code == status

    def test_denial_logs_reason(self: "TestRequireTailscale") -> None:
        """Denied request should log with reason 'not in tailscale range'."""
        app = _make_app("5.5.5.5")

        with (
            patch.object(ts_module, "_extract_client_ip", return_value="5.5.5.5"),
            patch(
                "supervaizer.access.tailscale.log_access_denied_tailscale"
            ) as mock_log,
        ):
            client = TestClient(app)
            client.get("/protected")

        mock_log.assert_called_once()
        args = mock_log.call_args[0]
        assert args[0] == "5.5.5.5"
        assert args[1] == "/protected"
        assert args[2] == "not in tailscale range"

    def test_loopback_allowed_in_local_mode(self: "TestRequireTailscale") -> None:
        """127.0.0.1 should pass when SUPERVAIZER_LOCAL_MODE=true."""
        app = _make_app("127.0.0.1")

        with (
            patch.object(ts_module, "_extract_client_ip", return_value="127.0.0.1"),
            patch.dict("os.environ", {"SUPERVAIZER_LOCAL_MODE": "true"}),
        ):
            client = TestClient(app)
            response = client.get("/protected")

        assert response.status_code == 200

    def test_loopback_denied_without_local_mode(self: "TestRequireTailscale") -> None:
        """127.0.0.1 should be denied when SUPERVAIZER_LOCAL_MODE is not set."""
        app = _make_app("127.0.0.1")

        with (
            patch.object(ts_module, "_extract_client_ip", return_value="127.0.0.1"),
            patch.dict("os.environ", {}, clear=True),
        ):
            client = TestClient(app)
            response = client.get("/protected")

        assert response.status_code == 403


@pytest.mark.parametrize(
    ("peer", "forwarded", "expected_status"),
    [
        ("10.0.0.1", "100.64.0.1", 200),
        ("10.0.0.1", "198.51.100.1", 403),
        ("10.0.0.1", "", 403),
        ("198.51.100.1", "100.64.0.1", 403),
        ("100.64.0.1", "198.51.100.1", 200),
    ],
)
def test_tailscale_access_uses_forwarded_ip_only_from_trusted_proxy(
    monkeypatch: pytest.MonkeyPatch, peer: str, forwarded: str, expected_status: int
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "false")
    monkeypatch.setattr(
        "supervaizer.access.client_ip.TRUSTED_PROXIES",
        [ipaddress.ip_network("10.0.0.0/8")],
    )
    client = TestClient(_make_app(peer), client=(peer, 12345))
    response = client.get("/protected", headers={"X-Forwarded-For": forwarded})

    assert response.status_code == expected_status
