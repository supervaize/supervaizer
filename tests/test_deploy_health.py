# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from io import StringIO
from unittest.mock import AsyncMock, MagicMock, call

import httpx
import pytest
from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.health import (
    HealthCheckConfig,
    HealthCheckResult,
    HealthStatus,
    HealthVerifier,
    display_health_results,
    verify_service_health,
)


def mock_sync_health_client(
    mocker: MockerFixture,
    *responses: httpx.Response | Exception,
) -> tuple[MagicMock, MagicMock]:
    client_context = mocker.MagicMock()
    client = mocker.MagicMock()
    client.get.side_effect = responses
    client_context.__enter__.return_value = client

    client_class = mocker.patch(
        "supervaizer.deploy.health.httpx.Client",
        return_value=client_context,
    )
    return client_class, client


def mock_async_health_client(
    mocker: MockerFixture,
    *responses: httpx.Response | Exception,
) -> tuple[MagicMock, AsyncMock]:
    client_context = mocker.MagicMock()
    client = mocker.AsyncMock()
    client.get.side_effect = responses
    client_context.__aenter__ = mocker.AsyncMock(return_value=client)
    client_context.__aexit__ = mocker.AsyncMock(return_value=None)

    client_class = mocker.patch(
        "supervaizer.deploy.health.httpx.AsyncClient",
        return_value=client_context,
    )
    return client_class, client


def test_multiple_health_checks_keep_credentials_and_retry_settings(
    mocker: MockerFixture,
) -> None:
    client_class, client = mock_sync_health_client(
        mocker,
        httpx.Response(503),
        httpx.Response(200),
        httpx.Response(200),
        httpx.Response(200),
        httpx.Response(503),
        httpx.Response(503),
    )
    sleep = mocker.patch("supervaizer.deploy.health.time.sleep")
    verifier = HealthVerifier(HealthCheckConfig(max_retries=1))
    config = HealthCheckConfig(
        timeout=7,
        max_retries=3,
        base_delay=0.1,
        max_delay=0.25,
        backoff_multiplier=3.0,
        success_threshold=2,
    )

    results = verifier.verify_multiple_endpoints(
        "https://service.test/", ["/health", "/ready"], "test-key", config
    )

    assert results["/health"].status == HealthStatus.HEALTHY
    assert results["/ready"].status == HealthStatus.UNHEALTHY
    assert results["/ready"].error_message == "Endpoint /ready returned 503"
    assert client_class.call_args_list == [call(timeout=7)] * 6
    assert client.get.call_args_list == [
        call("https://service.test" + endpoint, headers={"X-API-Key": "test-key"})
        for endpoint in ["/health"] * 3 + ["/ready"] * 3
    ]
    assert sleep.call_args_list == [call(0.1), call(0.25)] * 2


def test_health_summary_counts_unequal_results_and_averages_healthy_times(
    mocker: MockerFixture,
) -> None:
    results = {
        "/health": HealthCheckResult(status=HealthStatus.HEALTHY, response_time=0.2),
        "/ready": HealthCheckResult(status=HealthStatus.HEALTHY, response_time=0.6),
        "/metrics": HealthCheckResult(status=HealthStatus.TIMEOUT, response_time=99.0),
    }

    clock = mocker.patch("supervaizer.deploy.health.time")
    clock.time.return_value = 1234.5

    summary = HealthVerifier().get_health_summary(results)

    assert summary["overall_status"] == HealthStatus.UNHEALTHY
    assert summary["total_endpoints"] == 3
    assert summary["healthy_endpoints"] == 2
    assert summary["unhealthy_endpoints"] == 1
    assert summary["success_rate"] == pytest.approx(2 / 3)
    assert summary["average_response_time"] == pytest.approx(0.4)
    assert summary["timestamp"] == 1234.5
    assert summary["details"] == results


def test_health_summary_reports_one_healthy_endpoint_as_fully_successful() -> None:
    summary = HealthVerifier().get_health_summary({
        "/health": HealthCheckResult(status=HealthStatus.HEALTHY, response_time=0.2)
    })

    assert summary["overall_status"] == HealthStatus.HEALTHY
    assert summary["success_rate"] == 1.0


class TestHealthCheckConfig:
    def test_default_endpoint_is_created(self) -> None:
        config = HealthCheckConfig()

        assert config.endpoints == ["/.well-known/health"]

    def test_result_timestamp_is_initialized(self) -> None:
        result = HealthCheckResult(status=HealthStatus.UNKNOWN, response_time=0.0)

        assert result.timestamp > 0


class TestHealthVerifier:
    def test_verify_health_success(self, mocker: MockerFixture) -> None:
        client_class, client = mock_sync_health_client(mocker, httpx.Response(200))
        clock = mocker.patch("supervaizer.deploy.health.time")
        clock.time.side_effect = [100.0, 102.5, 102.5]

        result = HealthVerifier().verify_health("https://service.test/", "api-key")

        assert result.status == HealthStatus.HEALTHY
        assert result.response_time == 2.5
        assert result.status_code == 200
        assert result.endpoint == "/.well-known/health"
        client_class.assert_called_once_with(timeout=60)
        client.get.assert_called_once_with(
            "https://service.test/.well-known/health",
            headers={"X-API-Key": "api-key"},
        )

    def test_verify_health_retries_until_success(self, mocker: MockerFixture) -> None:
        mocker.patch("supervaizer.deploy.health.time.sleep")
        _, client = mock_sync_health_client(
            mocker,
            httpx.Response(503),
            httpx.Response(200),
        )
        config = HealthCheckConfig(max_retries=2, base_delay=0)

        result = HealthVerifier(config).verify_health("https://service.test")

        assert result.status == HealthStatus.HEALTHY
        assert client.get.call_count == 2

    def test_verify_health_returns_unhealthy_for_bad_status(
        self,
        mocker: MockerFixture,
    ) -> None:
        mocker.patch("supervaizer.deploy.health.time.sleep")
        mock_sync_health_client(mocker, httpx.Response(500))
        config = HealthCheckConfig(max_retries=1)

        result = HealthVerifier(config).verify_health("https://service.test")

        assert result.status == HealthStatus.UNHEALTHY
        assert result.error_message == "Endpoint /.well-known/health returned 500"

    def test_verify_health_handles_no_endpoints(self, mocker: MockerFixture) -> None:
        mocker.patch("supervaizer.deploy.health.time.sleep")
        config = HealthCheckConfig(max_retries=1, endpoints=[])

        result = HealthVerifier(config).verify_health("https://service.test")

        assert result.status == HealthStatus.UNHEALTHY
        assert result.error_message == "No endpoints configured"
        assert result.endpoint is None

    def test_verify_health_handles_request_errors(
        self,
        mocker: MockerFixture,
    ) -> None:
        mocker.patch("supervaizer.deploy.health.time.sleep")
        mock_sync_health_client(mocker, httpx.RequestError("connection failed"))
        config = HealthCheckConfig(max_retries=1)

        result = HealthVerifier(config).verify_health("https://service.test")

        assert result.status == HealthStatus.UNHEALTHY
        assert result.error_message == "Request error: connection failed"

    def test_verify_health_handles_timeouts(self, mocker: MockerFixture) -> None:
        mocker.patch("supervaizer.deploy.health.time.sleep")
        mock_sync_health_client(mocker, httpx.TimeoutException("timeout"))
        config = HealthCheckConfig(timeout=3, max_retries=1)

        result = HealthVerifier(config).verify_health("https://service.test")

        assert result.status == HealthStatus.UNHEALTHY
        assert result.error_message == "Request timeout after 3s"

    def test_verify_multiple_endpoints_returns_each_endpoint_result(
        self,
        mocker: MockerFixture,
    ) -> None:
        mock_sync_health_client(mocker, httpx.Response(200), httpx.Response(500))
        config = HealthCheckConfig(max_retries=1)

        results = HealthVerifier(config).verify_multiple_endpoints(
            "https://service.test",
            ["/health", "/ready"],
        )

        assert results["/health"].status == HealthStatus.HEALTHY
        assert results["/ready"].status == HealthStatus.UNHEALTHY

    def test_get_health_summary_counts_endpoint_statuses(self) -> None:
        results = {
            "/health": HealthCheckResult(
                status=HealthStatus.HEALTHY,
                response_time=0.2,
            ),
            "/ready": HealthCheckResult(
                status=HealthStatus.UNHEALTHY,
                response_time=0.0,
            ),
        }

        summary = HealthVerifier().get_health_summary(results)

        assert summary["overall_status"] == HealthStatus.UNHEALTHY
        assert summary["total_endpoints"] == 2
        assert summary["healthy_endpoints"] == 1
        assert summary["unhealthy_endpoints"] == 1
        assert summary["success_rate"] == 0.5
        assert summary["average_response_time"] == 0.2

    def test_get_health_summary_handles_empty_results(self) -> None:
        summary = HealthVerifier().get_health_summary({})

        assert summary["overall_status"] == HealthStatus.HEALTHY
        assert summary["success_rate"] == 0.0
        assert summary["average_response_time"] == 0.0

    @pytest.mark.asyncio
    async def test_verify_health_async_success(self, mocker: MockerFixture) -> None:
        client_class, client = mock_async_health_client(mocker, httpx.Response(200))
        config = HealthCheckConfig(timeout=7)

        result = await HealthVerifier(config)._verify_health_async(
            "https://service.test",
            "api-key",
        )

        assert result.status == HealthStatus.HEALTHY
        client_class.assert_called_once_with(timeout=7)
        client.get.assert_awaited_once_with(
            "https://service.test/.well-known/health",
            headers={"X-API-Key": "api-key"},
        )

    @pytest.mark.asyncio
    async def test_verify_health_async_retries_after_failure(
        self,
        mocker: MockerFixture,
    ) -> None:
        sleep = mocker.patch("supervaizer.deploy.health.asyncio.sleep")
        _, client = mock_async_health_client(
            mocker,
            httpx.Response(503),
            httpx.Response(200),
        )
        config = HealthCheckConfig(max_retries=2, base_delay=0)

        result = await HealthVerifier(config)._verify_health_async(
            "https://service.test"
        )

        assert result.status == HealthStatus.HEALTHY
        assert client.get.await_count == 2
        sleep.assert_awaited_once_with(0)


def test_verify_service_health_returns_boolean(mocker: MockerFixture) -> None:
    mock_sync_health_client(mocker, httpx.Response(200))

    assert verify_service_health("https://service.test") is True


def test_display_health_results_prints_table(mocker: MockerFixture) -> None:
    output = StringIO()
    console = Console(file=output, color_system=None, width=120)
    mocker.patch("supervaizer.deploy.health.console", console)
    results = {
        "/health": HealthCheckResult(
            status=HealthStatus.HEALTHY,
            response_time=0.125,
            status_code=200,
        ),
        "/ready": HealthCheckResult(
            status=HealthStatus.UNHEALTHY,
            response_time=0.0,
            status_code=None,
            error_message="synthetic readiness failure",
        ),
    }

    display_health_results(results)

    rows = [
        [
            field.strip()
            for field in line.strip().strip("│").replace("│", " ").split(maxsplit=4)
        ]
        for line in output.getvalue().splitlines()
        if line.strip().strip("│").lstrip().startswith("/")
    ]
    assert rows == [
        ["/health", "healthy", "0.125s", "200", "None"],
        ["/ready", "unhealthy", "N/A", "N/A", "synthetic readiness failure"],
    ]


def test_health_check_keeps_service_base_path(mocker: MockerFixture) -> None:
    _, client = mock_sync_health_client(mocker, httpx.Response(200))
    config = HealthCheckConfig(endpoints=["/health"])

    result = HealthVerifier(config).verify_health(
        "https://service.test/TeamX/", "api-key"
    )

    assert result.status == HealthStatus.HEALTHY
    client.get.assert_called_once_with(
        "https://service.test/TeamX/health", headers={"X-API-Key": "api-key"}
    )


@pytest.mark.asyncio
async def test_async_health_check_keeps_service_base_path(
    mocker: MockerFixture,
) -> None:
    _, client = mock_async_health_client(mocker, httpx.Response(200))
    config = HealthCheckConfig(endpoints=["/health"])

    result = await HealthVerifier(config)._verify_health_async(
        "https://service.test/TeamX/", "api-key"
    )

    assert result.status == HealthStatus.HEALTHY
    client.get.assert_awaited_once_with(
        "https://service.test/TeamX/health", headers={"X-API-Key": "api-key"}
    )


def test_health_check_does_not_sleep_after_last_attempt(mocker: MockerFixture) -> None:
    sleep = mocker.patch("supervaizer.deploy.health.time.sleep")
    _, client = mock_sync_health_client(
        mocker, httpx.Response(503), httpx.Response(503)
    )
    config = HealthCheckConfig(max_retries=2, base_delay=2)

    result = HealthVerifier(config).verify_health("https://service.test")

    assert result.status == HealthStatus.UNHEALTHY
    assert client.get.call_count == 2
    sleep.assert_called_once_with(2)


@pytest.mark.asyncio
async def test_async_health_check_does_not_sleep_after_last_attempt(
    mocker: MockerFixture,
) -> None:
    sleep = mocker.patch("supervaizer.deploy.health.asyncio.sleep")
    _, client = mock_async_health_client(
        mocker, httpx.Response(503), httpx.Response(503)
    )
    config = HealthCheckConfig(max_retries=2, base_delay=2)

    result = await HealthVerifier(config)._verify_health_async(
        "https://service.test", None
    )

    assert result.status == HealthStatus.UNHEALTHY
    assert client.get.await_count == 2
    sleep.assert_awaited_once_with(2)


@pytest.mark.asyncio
async def test_async_zero_retries_returns_no_error(mocker: MockerFixture) -> None:
    _, client = mock_async_health_client(mocker)
    config = HealthCheckConfig(max_retries=0, endpoints=["/health"])

    result = await HealthVerifier(config)._verify_health_async("https://service.test")

    assert result.status is HealthStatus.UNHEALTHY
    assert result.error_message is None
    client.get.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "expected"),
    [(HealthStatus.HEALTHY, True), (HealthStatus.UNHEALTHY, False)],
)
def test_simple_health_check_forwards_configuration_and_returns_status(
    mocker: MockerFixture, status: HealthStatus, expected: bool
) -> None:
    verifier_class = mocker.patch(
        "supervaizer.deploy.health.HealthVerifier", autospec=True
    )
    verifier = verifier_class.return_value
    verifier.verify_health.return_value = HealthCheckResult(
        status=status, response_time=0
    )

    result = verify_service_health(
        "https://service.test", "api-key", timeout=3, max_retries=2
    )

    config = verifier_class.call_args.args[0]
    assert config.timeout == 3
    assert config.max_retries == 2
    verifier.verify_health.assert_called_once_with("https://service.test", "api-key")
    assert result is expected


def test_health_verifier_preserves_explicit_configuration() -> None:
    config = HealthCheckConfig(timeout=3, max_retries=2)

    assert HealthVerifier(config).config is config


def test_simple_health_check_uses_default_timeout_and_retries(
    mocker: MockerFixture,
) -> None:
    verifier_class = mocker.patch(
        "supervaizer.deploy.health.HealthVerifier", autospec=True
    )
    verifier_class.return_value.verify_health.return_value = HealthCheckResult(
        status=HealthStatus.HEALTHY, response_time=0
    )

    assert verify_service_health("https://service.test") is True

    config = verifier_class.call_args.args[0]
    assert config.timeout == 60
    assert config.max_retries == 5


def test_public_async_health_wrapper_uses_override_and_key(
    mocker: MockerFixture,
) -> None:
    client_class, client = mock_async_health_client(mocker, httpx.Response(200))
    config = HealthCheckConfig(timeout=7, endpoints=["/ready"])

    result = HealthVerifier().verify_health_async(
        "https://service.test", "api-key", config
    )

    assert result.status == HealthStatus.HEALTHY
    client_class.assert_called_once_with(timeout=7)
    client.get.assert_awaited_once_with(
        "https://service.test/ready", headers={"X-API-Key": "api-key"}
    )
