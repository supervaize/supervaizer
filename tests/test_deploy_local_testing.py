# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""
Tests for Local Docker Testing

This module tests the local Docker testing functionality.
"""

import re
import subprocess
from io import StringIO
from pathlib import Path
from unittest.mock import call

import httpx
import pytest
from pytest_mock import MockerFixture
from rich.console import Console

from supervaizer.deploy.commands.local import (
    _check_docker_available,
    _cleanup_test_resources,
    _display_health_results,
    _display_service_info,
    _generate_test_secrets,
    _run_health_checks,
    _show_service_logs,
    _start_docker_compose,
    _wait_for_service,
    local_docker,
)


def test_cleanup_reports_failure_without_masking_error(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch("subprocess.run", side_effect=OSError("Docker unavailable"))

    _cleanup_test_resources("service")

    assert "Failed to cleanup resources: Docker unavailable" in output.getvalue()


def test_display_service_info_masks_nine_character_api_key(
    mocker: MockerFixture,
) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )

    _display_service_info(
        "service",
        "http://localhost:8000",
        8000,
        {
            "SUPERVAIZER_API_KEY": "123456789",
        },
    )

    rendered = output.getvalue()
    assert "12345678..." in rendered
    assert "123456789" not in rendered


def test_service_info_defaults_environment_to_dev(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )

    _display_service_info(
        "service", "http://localhost:8000", 8000, {"SUPERVAIZER_API_KEY": "key"}
    )

    assert re.search(r"Environment\s+│\s+dev\s+│", output.getvalue())


def test_show_service_logs_reports_docker_error(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch("subprocess.run", side_effect=OSError("Docker unavailable"))

    _show_service_logs("service")

    assert "Failed to get logs: Docker unavailable" in output.getvalue()


def test_start_compose_captures_text_output(mocker: MockerFixture) -> None:
    mocker.patch("pathlib.Path.exists", return_value=True)
    run = mocker.patch("subprocess.run")
    run.return_value.returncode = 0

    _start_docker_compose()

    run.assert_called_once_with(
        ["docker", "compose", "-f", ".deployment/docker-compose.yml", "up", "-d"],
        capture_output=True,
        text=True,
        check=False,
    )


def test_service_info_displays_connection_details(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )

    _display_service_info(
        "service-dev", "http://localhost:8123", 8123, {"SUPERVAIZER_API_KEY": "key"}
    )

    rendered = output.getvalue()
    assert re.search(r"URL\s+│\s+http://localhost:8123\s+│", rendered)
    assert re.search(r"Port\s+│\s+8123\s+│", rendered)


def test_service_info_displays_service_name(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )

    _display_service_info(
        "service-staging", "http://localhost:8123", 8123, {"SUPERVAIZER_API_KEY": "key"}
    )

    assert re.search(r"Service Name\s+│\s+service-staging\s+│", output.getvalue())


@pytest.mark.parametrize("environment", ["dev", "staging", "prod"])
def test_local_docker_displays_selected_environment(
    mocker: MockerFixture, environment: str
) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets",
        return_value={"SUPERVAIZER_API_KEY": "key"},
    )
    mocker.patch("supervaizer.deploy.commands.local._start_docker_compose")
    mocker.patch(
        "supervaizer.deploy.commands.local._wait_for_service", return_value=True
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._run_health_checks", return_value={}
    )

    local_docker("service", environment, 8123, False, False, 30, False)

    assert re.search(rf"Environment\s+│\s+{environment}\s+│", output.getvalue())


def test_health_results_show_default_values(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )

    _display_health_results({
        "api_docs": {"success": True, "status": 200},
        "health_endpoint": {"success": False, "status": 503},
    })

    rendered = output.getvalue()
    assert re.search(r"Api Docs\s+│\s+200\s+│\s+0\.000s\s+│\s+✓ OK", rendered)
    assert re.search(r"Health Endpoint\s+│\s+503\s+│\s+N/A\s+│\s+Failed", rendered)


def test_health_results_show_error_for_missing_status(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )

    _display_health_results({"api_docs": {"success": False}})

    assert re.search(r"Api Docs\s+│\s+ERROR\s+│\s+N/A\s+│\s+Failed", output.getvalue())


def test_local_docker_defaults_build_and_use_default_controller(
    mocker: MockerFixture,
) -> None:
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    manager = mocker.patch(
        "supervaizer.deploy.commands.local.DockerManager"
    ).return_value
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._start_docker_compose")
    mocker.patch(
        "supervaizer.deploy.commands.local._wait_for_service", return_value=True
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._run_health_checks", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._display_health_results")
    mocker.patch("supervaizer.deploy.commands.local._display_service_info")

    local_docker("service", "dev", 8000, False, False, 30, False)

    manager.generate_dockerfile.assert_called_once_with(
        controller_file="supervaizer_control.py", app_port=8000
    )
    manager.build_image.assert_called_once_with("service-dev:local-test", verbose=False)


@pytest.mark.parametrize("stderr", ["image build failed", ""])
def test_start_compose_reports_failure_details(
    mocker: MockerFixture, stderr: str
) -> None:
    mocker.patch("pathlib.Path.exists", return_value=True)
    run = mocker.patch("subprocess.run")
    run.return_value.returncode = 1
    run.return_value.stderr = stderr

    with pytest.raises(RuntimeError) as error:
        _start_docker_compose()

    detail = stderr if stderr else "Unknown error"
    assert str(error.value) == f"Failed to start Docker Compose: {detail}"


def test_wait_for_service_requests_health_endpoint(mocker: MockerFixture) -> None:
    """Use the health endpoint and a bounded request timeout."""
    get = mocker.patch("supervaizer.deploy.commands.local.httpx.get")
    get.return_value.status_code = 200

    assert _wait_for_service("http://localhost:8123", 10) is True
    get.assert_called_once_with("http://localhost:8123/.well-known/health", timeout=5)


def test_wait_for_service_stops_at_timeout(mocker: MockerFixture) -> None:
    clock = mocker.patch("supervaizer.deploy.commands.local.time")
    clock.time.side_effect = [100, 105]
    get = mocker.patch("supervaizer.deploy.commands.local.httpx.get")

    assert _wait_for_service("http://localhost:8123", 5) is False
    get.assert_not_called()


@pytest.mark.parametrize("failure", [503, httpx.RequestError("Connection failed")])
def test_wait_for_service_retries_after_two_seconds(
    mocker: MockerFixture, failure: int | httpx.RequestError
) -> None:
    clock = mocker.patch("supervaizer.deploy.commands.local.time")
    clock.time.side_effect = [100, 100, 102]
    get = mocker.patch("supervaizer.deploy.commands.local.httpx.get")
    failed_response = mocker.Mock(status_code=failure)
    ready_response = mocker.Mock(status_code=200)
    get.side_effect = [
        failure if isinstance(failure, httpx.RequestError) else failed_response,
        ready_response,
    ]

    assert _wait_for_service("http://localhost:8123", 5) is True
    clock.sleep.assert_called_once_with(2)
    assert get.call_count == 2


@pytest.mark.parametrize("failed_endpoint", ["health_endpoint", "api_docs"])
def test_health_checks_report_request_errors_and_continue(
    mocker: MockerFixture, failed_endpoint: str
) -> None:
    get = mocker.patch("supervaizer.deploy.commands.local.httpx.get")
    response = mocker.Mock(status_code=200)
    response.elapsed.total_seconds.return_value = 0.1
    failure = httpx.RequestError("Connection failed")
    get.side_effect = (
        [failure, response]
        if failed_endpoint == "health_endpoint"
        else [response, failure]
    )

    results = _run_health_checks("http://localhost:8000")

    assert results[failed_endpoint] == {
        "status": None,
        "success": False,
        "error": "Connection failed",
    }
    other_endpoint = (
        "api_docs" if failed_endpoint == "health_endpoint" else "health_endpoint"
    )
    assert results[other_endpoint]["success"] is True
    assert get.call_count == 2


class TestLocalTesting:
    """Test local Docker testing functionality."""

    def test_check_docker_available_success(self, mocker: MockerFixture):
        """Test successful Docker availability check."""
        mock_run = mocker.patch("subprocess.run")
        mock_run.return_value.returncode = 0

        result = _check_docker_available()

        assert result is True
        mock_run.assert_called_once_with(
            ["docker", "version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    def test_check_docker_available_failure(self, mocker: MockerFixture):
        """Test Docker availability check failure."""
        mock_run = mocker.patch("subprocess.run")
        mock_run.return_value.returncode = 1

        result = _check_docker_available()

        assert result is False

    def test_check_docker_available_timeout(self, mocker: MockerFixture):
        """Test Docker availability check timeout."""
        mock_run = mocker.patch("subprocess.run")
        mock_run.side_effect = subprocess.TimeoutExpired("docker", 10)

        result = _check_docker_available()

        assert result is False

    def test_generate_test_secrets_with_api_key(self, mocker: MockerFixture) -> None:
        """Test secret generation with API key."""
        mock_token = mocker.patch("secrets.token_urlsafe")
        mock_token.return_value = "test-api-key-123"

        secrets = _generate_test_secrets(generate_api_key=True, generate_rsa=False)

        assert secrets == {"SUPERVAIZER_API_KEY": "test-api-key-123"}
        mock_token.assert_called_once_with(32)

    def test_generate_test_secrets_with_rsa(self, mocker: MockerFixture) -> None:
        """Test secret generation with RSA key."""
        mock_rsa = mocker.patch(
            "cryptography.hazmat.primitives.asymmetric.rsa.generate_private_key"
        )
        mock_private_key = mocker.Mock()
        mock_rsa.return_value = mock_private_key

        mock_private_key.private_bytes.return_value = b"test-rsa-key"

        secrets = _generate_test_secrets(generate_api_key=False, generate_rsa=True)

        assert secrets["SUPERVAIZER_API_KEY"] == "test-api-key-local"
        assert secrets["SUPERVAIZER_PRIVATE_KEY"] == "test-rsa-key"
        mock_rsa.assert_called_once_with(public_exponent=65537, key_size=2048)

    def test_generate_test_secrets_default(self):
        """Test default secret generation."""
        secrets = _generate_test_secrets(generate_api_key=False, generate_rsa=False)

        assert secrets == {"SUPERVAIZER_API_KEY": "test-api-key-local"}

    def test_start_docker_compose_success(self, mocker: MockerFixture):
        """Test successful Docker Compose start."""
        mock_path = mocker.patch("pathlib.Path.exists")
        mock_path.return_value = True

        mock_run = mocker.patch("subprocess.run")
        mock_run.return_value.returncode = 0

        _start_docker_compose()

        mock_run.assert_called_once()
        call_args = mock_run.call_args
        assert call_args[0][0] == [
            "docker",
            "compose",
            "-f",
            ".deployment/docker-compose.yml",
            "up",
            "-d",
        ]

    def test_start_docker_compose_failure(self, mocker: MockerFixture):
        """Test Docker Compose start failure."""
        mock_path = mocker.patch("pathlib.Path.exists")
        mock_path.return_value = True

        mock_run = mocker.patch("subprocess.run")
        mock_run.return_value.returncode = 1
        mock_run.return_value.stderr = "Docker Compose error"

        with pytest.raises(RuntimeError, match="Failed to start Docker Compose"):
            _start_docker_compose()

    def test_start_docker_compose_missing_file(self, mocker: MockerFixture):
        """Test Docker Compose start with missing file."""
        mock_path = mocker.patch("pathlib.Path.exists")
        mock_path.return_value = False

        with pytest.raises(RuntimeError, match="Docker Compose file not found"):
            _start_docker_compose()

    def test_wait_for_service_success(self, mocker: MockerFixture):
        """Test successful service wait."""
        mock_httpx = mocker.patch("supervaizer.deploy.commands.local.httpx.get")
        mock_response = mocker.Mock()
        mock_response.status_code = 200
        mock_httpx.return_value = mock_response

        result = _wait_for_service("http://localhost:8000", 10)

        assert result is True

    def test_wait_for_service_timeout(self, mocker: MockerFixture):
        """Test service wait timeout."""
        mock_httpx = mocker.patch("supervaizer.deploy.commands.local.httpx.get")
        mock_httpx.side_effect = httpx.RequestError("Connection failed")

        result = _wait_for_service("http://localhost:8000", 1)

        assert result is False

    def test_run_health_checks_success(self, mocker: MockerFixture) -> None:
        """Test successful health checks."""
        mock_httpx = mocker.patch("supervaizer.deploy.commands.local.httpx.get")

        # Mock health endpoint response
        health_response = mocker.Mock()
        health_response.status_code = 200
        health_response.elapsed.total_seconds.return_value = 0.1

        # Mock API docs response
        docs_response = mocker.Mock()
        docs_response.status_code = 200

        # Mock the httpx.get calls - first call for health, second for docs
        mock_httpx.side_effect = [health_response, docs_response]

        results = _run_health_checks("http://localhost:8000")

        assert results == {
            "health_endpoint": {
                "status": 200,
                "success": True,
                "response_time": 0.1,
            },
            "api_docs": {"status": 200, "success": True},
        }
        assert mock_httpx.call_args_list == [
            call("http://localhost:8000/.well-known/health", timeout=10),
            call("http://localhost:8000/docs", timeout=10),
        ]

    def test_display_health_results(self, mocker: MockerFixture) -> None:
        """Test health results display."""
        output = StringIO()
        mocker.patch(
            "supervaizer.deploy.commands.local.console",
            Console(file=output, color_system=None, width=120),
        )

        results = {
            "health_endpoint": {"success": True, "status": 200, "response_time": 0.1},
            "api_docs": {"success": False, "status": 404, "error": "Not found"},
        }

        _display_health_results(results)

        rendered = output.getvalue()
        assert re.search(
            r"Health Endpoint\s+│\s+200\s+│\s+0\.100s\s+│\s+✓ OK", rendered
        )
        assert re.search(r"Api Docs\s+│\s+404\s+│\s+N/A\s+│\s+Not found", rendered)

    @pytest.mark.parametrize(
        ("api_key", "displayed_key"),
        [("12345678", "12345678"), ("123456789secret", "12345678...")],
    )
    def test_display_service_info(
        self, mocker: MockerFixture, api_key: str, displayed_key: str
    ) -> None:
        """Show the service details without exposing a long API key."""
        output = StringIO()
        mocker.patch(
            "supervaizer.deploy.commands.local.console",
            Console(file=output, color_system=None, width=120),
        )

        _display_service_info(
            "test-service",
            "http://localhost:8000",
            8000,
            {"SUPERVAIZER_API_KEY": api_key},
        )

        rendered = output.getvalue()
        assert re.search(rf"API Key\s+│\s+{re.escape(displayed_key)}\s+│", rendered)
        if len(api_key) > 8:
            assert api_key not in rendered

    def test_show_service_logs(self, mocker: MockerFixture) -> None:
        """Test service logs display."""
        mock_run = mocker.patch("subprocess.run")
        output = StringIO()
        mocker.patch(
            "supervaizer.deploy.commands.local.console",
            Console(file=output, color_system=None, width=120),
        )
        mock_run.side_effect = [
            mocker.Mock(stdout="Compose logs", stderr="Compose warning"),
            mocker.Mock(stdout="Compose status", stderr=""),
            mocker.Mock(stdout="", stderr=""),
            mocker.Mock(stdout="Direct Docker logs", stderr="Docker warning"),
            mocker.Mock(stdout="Fallback status", stderr=""),
        ]

        _show_service_logs("test-service")
        _show_service_logs("test-service")

        compose = ["docker", "compose", "-f", ".deployment/docker-compose.yml"]
        run_options = {"capture_output": True, "text": True, "check": False}
        compose_logs = call(
            [*compose, "logs", "--tail=100", "test-service"], **run_options
        )
        status = call([*compose, "ps", "-a"], **run_options)
        assert mock_run.call_args_list == [
            compose_logs,
            status,
            compose_logs,
            call(
                ["docker", "logs", "deployment-test-service-1", "--tail=100"],
                **run_options,
            ),
            status,
        ]

        rendered = output.getvalue()
        for text in (
            "Compose logs",
            "Compose warning",
            "Compose status",
            "Trying direct docker logs:",
            "Direct Docker logs",
            "Docker warning",
            "Fallback status",
        ):
            assert text in rendered

    def test_cleanup_test_resources(self, mocker: MockerFixture):
        """Test test resources cleanup."""
        mock_run = mocker.patch("subprocess.run")
        mock_run.return_value.returncode = 0

        _cleanup_test_resources("test-service")

        mock_run.assert_called_once_with(
            ["docker", "compose", "-f", ".deployment/docker-compose.yml", "down"],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_cleanup_test_resources_failure(self, mocker: MockerFixture):
        """Test test resources cleanup failure."""
        mock_run = mocker.patch("subprocess.run")
        mock_run.side_effect = Exception("Cleanup failed")

        # Should not raise exception
        _cleanup_test_resources("test-service")

    def test_test_local_success(
        self,
        mocker: MockerFixture,
    ) -> None:
        """Test successful local testing."""
        # Setup mocks
        mock_check_docker = mocker.patch(
            "supervaizer.deploy.commands.local._check_docker_available"
        )
        mock_docker_manager = mocker.patch(
            "supervaizer.deploy.commands.local.DockerManager"
        )
        mock_generate_secrets = mocker.patch(
            "supervaizer.deploy.commands.local._generate_test_secrets"
        )
        mock_start_docker_compose = mocker.patch(
            "supervaizer.deploy.commands.local._start_docker_compose"
        )
        mock_wait_service = mocker.patch(
            "supervaizer.deploy.commands.local._wait_for_service"
        )
        mock_run_health = mocker.patch(
            "supervaizer.deploy.commands.local._run_health_checks"
        )
        mock_display_health = mocker.patch(
            "supervaizer.deploy.commands.local._display_health_results"
        )
        mock_display_info = mocker.patch(
            "supervaizer.deploy.commands.local._display_service_info"
        )

        mock_check_docker.return_value = True
        mock_docker_instance = mocker.Mock()
        mock_docker_manager.return_value = mock_docker_instance
        mock_generate_secrets.return_value = {"SUPERVAIZER_API_KEY": "test-key"}
        mock_wait_service.return_value = True
        mock_run_health.return_value = {"health_endpoint": {"success": True}}

        # Run test
        local_docker(
            name="test-service",
            env="dev",
            port=8123,
            generate_api_key=True,
            generate_rsa=False,
            timeout=30,
            verbose=True,
            docker_files_only=False,
            source_dir="src",
            controller_file="supervaizer_control.py",
        )

        # Verify calls
        mock_check_docker.assert_called_once()
        mock_docker_instance.generate_dockerfile.assert_called_once_with(
            controller_file="supervaizer_control.py",
            app_port=8123,
        )
        mock_docker_instance.generate_dockerignore.assert_called_once()
        compose_kwargs = mock_docker_instance.generate_docker_compose.call_args.kwargs
        assert compose_kwargs["port"] == 8123
        assert compose_kwargs["service_name"] == "test-service-dev"
        assert compose_kwargs["env_vars"]["SUPERVAIZER_API_KEY"] == "test-key"
        mock_docker_instance.build_image.assert_called_once_with(
            "test-service-dev:local-test", verbose=True
        )
        mock_generate_secrets.assert_called_once_with(True, False)
        mock_start_docker_compose.assert_called_once_with(verbose=True)
        mock_wait_service.assert_called_once_with("http://localhost:8123", 30)
        mock_run_health.assert_called_once_with("http://localhost:8123")
        mock_display_health.assert_called_once_with({
            "health_endpoint": {"success": True}
        })
        mock_display_info.assert_called_once_with(
            "test-service-dev",
            "http://localhost:8123",
            8123,
            {"SUPERVAIZER_API_KEY": "test-key"},
            env="dev",
        )

    def test_test_local_docker_unavailable(self, mocker: MockerFixture):
        """Test local testing with Docker unavailable."""
        mock_check_docker = mocker.patch(
            "supervaizer.deploy.commands.local._check_docker_available"
        )
        mock_check_docker.return_value = False

        with pytest.raises(RuntimeError, match="Docker not available"):
            local_docker(
                "test-service",
                "dev",
                8000,
                True,
                False,
                30,
                False,
                False,
                "src",
                "supervaizer_control.py",
            )

    def test_test_local_service_timeout(
        self,
        mocker: MockerFixture,
    ):
        """Test local testing with service timeout."""
        # Setup mocks
        mock_check_docker = mocker.patch(
            "supervaizer.deploy.commands.local._check_docker_available"
        )
        mock_docker_manager = mocker.patch(
            "supervaizer.deploy.commands.local.DockerManager"
        )
        mock_generate_secrets = mocker.patch(
            "supervaizer.deploy.commands.local._generate_test_secrets"
        )
        mocker.patch("supervaizer.deploy.commands.local._start_docker_compose")
        mock_wait_service = mocker.patch(
            "supervaizer.deploy.commands.local._wait_for_service"
        )
        mock_cleanup = mocker.patch(
            "supervaizer.deploy.commands.local._cleanup_test_resources"
        )

        mock_check_docker.return_value = True
        mock_docker_instance = mocker.Mock()
        mock_docker_manager.return_value = mock_docker_instance
        mock_generate_secrets.return_value = {"SUPERVAIZER_API_KEY": "test-key"}
        mock_wait_service.return_value = False

        with pytest.raises(RuntimeError, match="Service startup timeout"):
            local_docker(
                "test-service",
                "dev",
                8000,
                True,
                False,
                30,
                False,
                False,
                "src",
                "supervaizer_control.py",
            )

        mock_cleanup.assert_called_once()

    def test_local_docker_docker_files_only(
        self,
        mocker: MockerFixture,
    ):
        """Test local docker with docker_files_only=True."""
        # Setup mocks
        mock_check_docker = mocker.patch(
            "supervaizer.deploy.commands.local._check_docker_available"
        )
        mock_docker_manager = mocker.patch(
            "supervaizer.deploy.commands.local.DockerManager"
        )
        mock_generate_secrets = mocker.patch(
            "supervaizer.deploy.commands.local._generate_test_secrets"
        )

        mock_check_docker.return_value = True
        mock_docker_instance = mocker.Mock()
        mock_docker_manager.return_value = mock_docker_instance
        mock_generate_secrets.return_value = {"SUPERVAIZER_API_KEY": "test-key"}

        # Run test with docker_files_only=True
        local_docker(
            "test-service",
            "dev",
            8000,
            True,
            False,
            30,
            False,
            True,
            "src",
            "supervaizer_control.py",
        )

        # Verify calls
        mock_check_docker.assert_called_once()
        mock_docker_instance.generate_dockerfile.assert_called_once_with(
            controller_file="supervaizer_control.py",
            app_port=8000,
        )
        mock_docker_instance.generate_dockerignore.assert_called_once()
        compose_kwargs = mock_docker_instance.generate_docker_compose.call_args.kwargs
        assert compose_kwargs["port"] == 8000
        assert compose_kwargs["service_name"] == "test-service-dev"
        assert compose_kwargs["env_vars"]["SUPERVAIZER_API_KEY"] == "test-key"
        mock_generate_secrets.assert_called_once_with(True, False)

        # Verify that build_image and other runtime operations are NOT called
        mock_docker_instance.build_image.assert_not_called()


def test_local_docker_derives_service_name_from_source_directory(
    mocker: MockerFixture,
) -> None:
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    manager = mocker.patch(
        "supervaizer.deploy.commands.local.DockerManager"
    ).return_value
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )

    local_docker(
        None,  # type: ignore[arg-type]
        "dev",
        8000,
        False,
        False,
        30,
        False,
        docker_files_only=True,
        source_dir="/projects/My_Agent",
    )

    assert manager.generate_docker_compose.call_args.kwargs["service_name"] == (
        "my-agent-dev"
    )


def test_local_docker_defaults_source_directory_to_current_directory(
    mocker: MockerFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "My_Agent"
    project.mkdir()
    monkeypatch.chdir(project)
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    manager = mocker.patch(
        "supervaizer.deploy.commands.local.DockerManager"
    ).return_value
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )

    local_docker(None, "dev", 8000, False, False, 30, False, True)  # type: ignore[arg-type]

    assert manager.generate_docker_compose.call_args.kwargs["service_name"] == (
        "my-agent-dev"
    )


def test_start_compose_shows_verbose_output(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch("pathlib.Path.exists", return_value=True)
    run = mocker.patch("subprocess.run")
    run.return_value.returncode = 0
    run.return_value.stdout = "Container started"
    run.return_value.stderr = "Compose warning"

    _start_docker_compose(verbose=True)

    assert "Container started" in output.getvalue()
    assert "Stderr: Compose warning" in output.getvalue()


def test_local_docker_generates_files_without_rechecking_docker(
    mocker: MockerFixture,
) -> None:
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    manager = mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )

    local_docker("service", "dev", 8000, False, False, 30, False, True)

    manager.assert_called_once_with(require_docker=False)


def test_local_docker_passes_environment_to_container_configuration(
    mocker: MockerFixture,
) -> None:
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    manager = mocker.patch(
        "supervaizer.deploy.commands.local.DockerManager"
    ).return_value
    container_env = mocker.patch(
        "supervaizer.deploy.commands.local.get_container_env",
        return_value={"MODE": "staging", "SUPERVAIZER_API_KEY": "old-key"},
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets",
        return_value={"SUPERVAIZER_API_KEY": "new-key"},
    )

    local_docker("service", "staging", 8123, True, False, 30, False, True)

    container_env.assert_called_once_with("staging", 8123)
    assert manager.generate_docker_compose.call_args.kwargs["env_vars"] == {
        "MODE": "staging",
        "SUPERVAIZER_API_KEY": "new-key",
    }


def test_local_docker_files_only_prints_generated_files_and_start_command(
    mocker: MockerFixture,
) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )

    local_docker("service", "dev", 8000, False, False, 30, False, True)

    lines = output.getvalue().splitlines()
    assert "  • .deployment/Dockerfile" in lines
    assert "  • .deployment/.dockerignore" in lines
    assert "  • .deployment/docker-compose.yml" in lines
    assert "docker compose -f .deployment/docker-compose.yml up" in lines


def test_local_docker_requires_docker_for_image_build(mocker: MockerFixture) -> None:
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    manager = mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._start_docker_compose")
    mocker.patch(
        "supervaizer.deploy.commands.local._wait_for_service", return_value=True
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._run_health_checks", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._display_health_results")
    mocker.patch("supervaizer.deploy.commands.local._display_service_info")

    local_docker("service", "dev", 8000, False, False, 30, False)

    assert manager.call_args_list == [
        call(require_docker=False),
        call(require_docker=True),
    ]


def test_local_docker_shows_logs_for_timed_out_service(mocker: MockerFixture) -> None:
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._start_docker_compose")
    mocker.patch(
        "supervaizer.deploy.commands.local._wait_for_service", return_value=False
    )
    logs = mocker.patch("supervaizer.deploy.commands.local._show_service_logs")
    cleanup = mocker.patch("supervaizer.deploy.commands.local._cleanup_test_resources")

    with pytest.raises(RuntimeError, match="^Service startup timeout$"):
        local_docker("service", "staging", 8000, False, False, 30, False)

    logs.assert_called_once_with("service-staging")
    cleanup.assert_called_once_with("service-staging")


def test_files_only_explains_environment_snapshot_and_debug_command(
    mocker: MockerFixture,
) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=160),
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )
    mocker.patch(
        "supervaizer.deploy.commands.local.PASSTHROUGH_ENV_VARS", ["CUSTOM_SETTING"]
    )

    local_docker("service", "staging", 8123, False, False, 30, False, True)

    rendered = output.getvalue()
    debug_command = (
        "docker compose -f .deployment/docker-compose.yml run --rm "
        "service-staging python debug_env.py"
    )
    assert rendered.count(debug_command) == 2
    assert (
        "docker-compose.yml holds the values of these host variables at generation time. Re-run after changing them:"
        in rendered
    )
    assert "  • CUSTOM_SETTING" in rendered.splitlines()
    assert "docker compose -f .deployment/docker-compose.yml down" in rendered
    assert "supervaizer deploy clean" in rendered


def test_start_compose_checks_the_generated_file_path(
    mocker: MockerFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    deployment = tmp_path / ".deployment"
    deployment.mkdir()
    (deployment / "docker-compose.yml").write_text("services: {}\n")
    run = mocker.patch("subprocess.run")
    run.return_value.returncode = 0

    _start_docker_compose()

    run.assert_called_once()


def test_local_docker_shows_documentation_urls(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._start_docker_compose")
    mocker.patch(
        "supervaizer.deploy.commands.local._wait_for_service", return_value=True
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._run_health_checks", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._display_health_results")
    mocker.patch("supervaizer.deploy.commands.local._display_service_info")

    local_docker("service", "dev", 8123, False, False, 30, False)

    lines = output.getvalue().splitlines()
    assert "API Documentation: http://localhost:8123/docs" in lines
    assert "ReDoc: http://localhost:8123/redoc" in lines


def test_local_docker_prints_service_url_after_startup(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets",
        return_value={"SUPERVAIZER_API_KEY": "test-key"},
    )
    mocker.patch("supervaizer.deploy.commands.local._start_docker_compose")
    mocker.patch(
        "supervaizer.deploy.commands.local._wait_for_service", return_value=True
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._run_health_checks", return_value={}
    )

    local_docker("service", "dev", 8123, False, False, 30, False)

    assert "Service URL: http://localhost:8123" in output.getvalue().splitlines()


def test_local_docker_reports_unavailable_docker_and_stops(
    mocker: MockerFixture,
) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=False
    )
    manager = mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    cleanup = mocker.patch("supervaizer.deploy.commands.local._cleanup_test_resources")

    with pytest.raises(RuntimeError, match="^Docker not available$"):
        local_docker("service", "staging", 8123, False, False, 30, False)

    assert "Error during local testing: Docker not available" in output.getvalue()
    manager.assert_not_called()
    cleanup.assert_called_once_with("service-staging")


def test_start_compose_is_quiet_by_default(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=120),
    )
    mocker.patch("pathlib.Path.exists", return_value=True)
    run = mocker.patch("subprocess.run")
    run.return_value.returncode = 0
    run.return_value.stdout = "Container started"
    run.return_value.stderr = "Compose warning"

    _start_docker_compose()

    assert "Container started" not in output.getvalue()
    assert "Compose warning" not in output.getvalue()


def test_start_compose_checks_case_sensitive_file_path(mocker: MockerFixture) -> None:
    compose_path = mocker.patch("supervaizer.deploy.commands.local.Path")
    compose_path.return_value.exists.return_value = True
    run = mocker.patch("subprocess.run")
    run.return_value.returncode = 0

    _start_docker_compose()

    compose_path.assert_called_once_with(".deployment/docker-compose.yml")


def test_local_docker_shows_commands_after_success(mocker: MockerFixture) -> None:
    output = StringIO()
    mocker.patch(
        "supervaizer.deploy.commands.local.console",
        Console(file=output, color_system=None, width=160),
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._check_docker_available", return_value=True
    )
    mocker.patch("supervaizer.deploy.commands.local.DockerManager")
    mocker.patch(
        "supervaizer.deploy.commands.local._generate_test_secrets", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._start_docker_compose")
    mocker.patch(
        "supervaizer.deploy.commands.local._wait_for_service", return_value=True
    )
    mocker.patch(
        "supervaizer.deploy.commands.local._run_health_checks", return_value={}
    )
    mocker.patch("supervaizer.deploy.commands.local._display_health_results")
    mocker.patch("supervaizer.deploy.commands.local._display_service_info")

    local_docker("service", "staging", 8123, False, False, 30, False)

    lines = output.getvalue().splitlines()
    assert "docker compose -f .deployment/docker-compose.yml down" in lines
    assert (
        "docker compose -f .deployment/docker-compose.yml run --rm "
        "service-staging python debug_env.py"
    ) in lines
    assert "supervaizer deploy clean" in lines
