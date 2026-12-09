# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Characterize DigitalOcean App Platform behavior at the doctl boundary."""

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import do_app_platform
from supervaizer.deploy.drivers.base import ActionType, ResourceType
from supervaizer.deploy.drivers.do_app_platform import DOAppPlatformDriver


def _completed(stdout: str) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout, stderr="")


class TestDOAppPlatformCharacterization:
    """Describe the current public DO driver contract without doctl access."""

    @pytest.fixture
    def driver(self) -> DOAppPlatformDriver:
        return DOAppPlatformDriver("nyc3", "project")

    def test_plan_reports_existing_app_and_account_registry(
        self, driver: DOAppPlatformDriver, mocker: MockerFixture
    ) -> None:
        app_data = {
            "spec": {"ingress": {"default_route": "https://agent.ondigitalocean.app"}},
            "last_deployment_active_at": "2026-11-03T12:00:00Z",
        }
        mocker.patch.object(
            do_app_platform.subprocess,
            "run",
            return_value=_completed(json.dumps(app_data)),
        )
        mocker.patch.object(driver, "_get_registry_name", return_value="acme")

        plan = driver.plan_deployment(
            "agent",
            "prod",
            "registry.digitalocean.com/acme/agent:next",
            port=9000,
            env_vars={"MODE": "production"},
        )

        assert (plan.current_url, plan.current_status, plan.target_port) == (
            "https://agent.ondigitalocean.app",
            "2026-11-03T12:00:00Z",
            9000,
        )
        assert [
            (action.resource_type, action.action_type) for action in plan.actions
        ] == [
            (ResourceType.SERVICE, ActionType.UPDATE),
            (ResourceType.REGISTRY, ActionType.NOOP),
        ]
        assert plan.actions[-1].resource_name == "acme"
        assert plan.project_id == "project"
        assert plan.target_env_vars == {"MODE": "production"}

    def test_plan_creates_missing_app_and_registry(
        self, driver: DOAppPlatformDriver, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            do_app_platform.subprocess,
            "run",
            side_effect=subprocess.CalledProcessError(1, ["doctl", "apps", "get"]),
        )
        mocker.patch.object(
            driver, "_get_registry_name", side_effect=RuntimeError("registry absent")
        )

        plan = driver.plan_deployment("agent", "dev", "agent:next")

        assert [
            (action.resource_type, action.action_type) for action in plan.actions
        ] == [
            (ResourceType.SERVICE, ActionType.CREATE),
            (ResourceType.REGISTRY, ActionType.CREATE),
        ]
        assert plan.actions[-1].description == "registry absent"

    def test_deploy_returns_running_result_after_app_is_ready(
        self, driver: DOAppPlatformDriver, mocker: MockerFixture, tmp_path: Path
    ) -> None:
        spec_path = tmp_path / "app.yaml"
        mocker.patch.object(driver, "_create_app_spec", return_value=spec_path)
        mocker.patch.object(
            driver, "_deploy_app", return_value="https://agent.ondigitalocean.app"
        )
        set_public_url = mocker.patch.object(driver, "_set_public_url")
        mocker.patch.object(driver, "verify_health", return_value=False)
        mocker.patch.object(do_app_platform.time, "time", side_effect=[2.0, 5.0])

        result = driver.deploy_service(
            "agent", "prod", "registry/acme/agent:next", timeout=42
        )

        assert (
            result.success,
            result.service_id,
            result.status,
            result.health_status,
        ) == (
            True,
            "agent-prod",
            "running",
            "unhealthy",
        )
        assert result.deployment_time == 3.0
        set_public_url.assert_called_once_with(
            "agent-prod", "https://agent.ondigitalocean.app", spec_path
        )

    def test_deploy_returns_failure_details_when_spec_creation_fails(
        self, driver: DOAppPlatformDriver, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            driver, "_create_app_spec", side_effect=RuntimeError("invalid image")
        )

        result = driver.deploy_service("agent", "prod", "invalid")

        assert (result.success, result.error_message, result.error_details) == (
            False,
            "invalid image",
            {"exception_type": "RuntimeError"},
        )

    def test_app_spec_preserves_normal_service_sizing_and_image_metadata(
        self,
        driver: DOAppPlatformDriver,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.chdir(tmp_path)

        spec_path = driver._create_app_spec(
            "agent-prod",
            "registry.digitalocean.com/acme/agent:next",
            9000,
            {},
            {},
        )

        app_spec = yaml.safe_load(spec_path.read_text())
        service = app_spec["services"][0]
        assert app_spec["name"] == "agent-prod"
        assert app_spec["region"] == "nyc3"
        assert service["image"] == {
            "registry_type": "DOCR",
            "repository": "agent",
            "tag": "next",
        }
        assert service["http_port"] == 9000
        assert service["instance_count"] == 1
        assert service["instance_size_slug"] == "basic-xxs"

    def test_set_public_url_replaces_existing_value_and_preserves_other_envs(
        self,
        driver: DOAppPlatformDriver,
        mocker: MockerFixture,
        tmp_path: Path,
    ) -> None:
        spec_path = tmp_path / "app.yaml"
        spec_path.write_text(
            """services:
- envs:
  - key: MODE
    value: prod
  - key: SUPERVAIZER_PUBLIC_URL
    value: https://old.example
  - key: SUPERVAIZER_API_KEY
    value: secret
    scope: RUN_TIME
    type: SECRET
"""
        )
        run = mocker.patch.object(do_app_platform.subprocess, "run")

        driver._set_public_url("agent-prod", "https://new.example", spec_path)

        envs = yaml.safe_load(spec_path.read_text())["services"][0]["envs"]
        assert envs == [
            {"key": "MODE", "value": "prod"},
            {
                "key": "SUPERVAIZER_API_KEY",
                "value": "secret",
                "scope": "RUN_TIME",
                "type": "SECRET",
            },
            {"key": "SUPERVAIZER_PUBLIC_URL", "value": "https://new.example"},
        ]
        assert run.call_args.args[0] == [
            "doctl",
            "apps",
            "update",
            "agent-prod",
            "--spec",
            str(spec_path),
        ]

    @pytest.mark.parametrize("failure", [False, True])
    def test_destroy_maps_doctl_result(
        self, driver: DOAppPlatformDriver, mocker: MockerFixture, failure: bool
    ) -> None:
        if failure:
            mocker.patch.object(
                do_app_platform.subprocess,
                "run",
                side_effect=subprocess.CalledProcessError(
                    1, ["doctl", "apps", "delete"]
                ),
            )
        else:
            run = mocker.patch.object(do_app_platform.subprocess, "run")

        result = driver.destroy_service("agent", "prod", keep_secrets=True)

        assert result.success is (not failure)
        assert result.status == ("deleted" if not failure else "unknown")
        if not failure:
            assert run.call_args.args[0] == [
                "doctl",
                "apps",
                "delete",
                "agent-prod",
                "--force",
            ]

    @pytest.mark.parametrize(
        ("app_data", "health", "expected_url", "expected_status", "expected_health"),
        [
            (
                {
                    "spec": {"ingress": {"default_route": "https://agent.do"}},
                    "last_deployment_active_at": "2026-12-08T12:00:00Z",
                },
                True,
                "https://agent.do",
                "2026-12-08T12:00:00Z",
                "healthy",
            ),
            ({}, False, None, "unknown", "unknown"),
        ],
    )
    def test_status_maps_doctl_json_and_health(
        self,
        driver: DOAppPlatformDriver,
        mocker: MockerFixture,
        app_data: dict[str, object],
        health: bool,
        expected_url: str | None,
        expected_status: str,
        expected_health: str,
    ) -> None:
        mocker.patch.object(
            do_app_platform.subprocess,
            "run",
            return_value=_completed(json.dumps(app_data)),
        )
        verify_health = mocker.patch.object(
            driver, "verify_health", return_value=health
        )

        result = driver.get_service_status("agent", "prod")

        assert (
            result.success,
            result.service_id,
            result.service_url,
            result.status,
            result.health_status,
        ) == (
            True,
            "agent-prod",
            expected_url,
            expected_status,
            expected_health,
        )
        if result.service_url:
            verify_health.assert_called_once_with(result.service_url)
        else:
            verify_health.assert_not_called()

    def test_status_missing_app_is_not_found(
        self, driver: DOAppPlatformDriver, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            do_app_platform.subprocess,
            "run",
            side_effect=subprocess.CalledProcessError(1, ["doctl", "apps", "get"]),
        )

        result = driver.get_service_status("agent", "prod")

        assert (result.success, result.status, result.error_message) == (
            False,
            "not_found",
            "App not found",
        )

    @pytest.mark.parametrize(
        ("version_result", "account_result", "expected"),
        [
            (
                subprocess.CalledProcessError(1, ["doctl", "version"]),
                _completed("{}"),
                [
                    "doctl CLI not found or not working",
                    "doctl authentication not configured",
                ],
            ),
            (
                _completed("doctl 1.0"),
                _completed("not json"),
                ["doctl authentication check failed"],
            ),
        ],
    )
    def test_prerequisites_report_cli_and_auth_errors(
        self,
        driver: DOAppPlatformDriver,
        mocker: MockerFixture,
        version_result: subprocess.CompletedProcess[str]
        | subprocess.CalledProcessError,
        account_result: subprocess.CompletedProcess[str],
        expected: list[str],
    ) -> None:
        mocker.patch.object(
            do_app_platform.subprocess,
            "run",
            side_effect=[version_result, account_result],
        )

        assert driver.check_prerequisites() == expected

    @pytest.mark.parametrize("existing", [False, True])
    def test_deploy_app_creates_or_updates_then_waits(
        self,
        driver: DOAppPlatformDriver,
        mocker: MockerFixture,
        existing: bool,
        tmp_path: Path,
    ) -> None:
        if existing:
            run = mocker.patch.object(do_app_platform.subprocess, "run")
        else:
            run = mocker.patch.object(
                do_app_platform.subprocess,
                "run",
                side_effect=[
                    subprocess.CalledProcessError(1, ["doctl", "apps", "get"]),
                    None,
                ],
            )
        mocker.patch.object(
            driver, "_wait_for_deployment", return_value="https://agent.do"
        )

        assert (
            driver._deploy_app("agent-prod", tmp_path / "app.yaml", 30)
            == "https://agent.do"
        )
        assert run.call_args_list[0].args[0] == ["doctl", "apps", "get", "agent-prod"]
        assert run.call_args_list[1].args[0][2] == ("update" if existing else "create")

    @pytest.mark.parametrize(
        ("app_data", "expected_url"),
        [
            (
                {
                    "last_deployment_active_at": "2026-11-03T12:00:00Z",
                    "spec": {"ingress": {"default_route": "https://agent.do"}},
                },
                "https://agent.do",
            ),
            ({"last_deployment_created_at": "2026-11-03T12:00:00Z"}, None),
        ],
    )
    def test_wait_returns_active_url_or_times_out_after_failed_deployment(
        self,
        driver: DOAppPlatformDriver,
        mocker: MockerFixture,
        app_data: dict[str, object],
        expected_url: str | None,
    ) -> None:
        mocker.patch.object(
            do_app_platform.subprocess,
            "run",
            return_value=_completed(json.dumps(app_data)),
        )
        mocker.patch.object(do_app_platform.time, "sleep")
        if expected_url:
            mocker.patch.object(do_app_platform.time, "time", side_effect=[0.0, 0.0])
            assert driver._wait_for_deployment("agent-prod", 1) == expected_url
        else:
            mocker.patch.object(
                do_app_platform.time, "time", side_effect=[0.0, 0.0, 1.0]
            )
            with pytest.raises(TimeoutError, match="did not complete"):
                driver._wait_for_deployment("agent-prod", 1)


def test_app_spec_keeps_environment_and_health_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    driver = DOAppPlatformDriver("nyc3", "project")

    spec_path = driver._create_app_spec(
        "agent-prod",
        "registry.digitalocean.com/acme/agent:next",
        9000,
        {"MODE": "production"},
        {"API_KEY": "secret"},
    )

    service = yaml.safe_load(spec_path.read_text())["services"][0]
    assert service["envs"] == [
        {"key": "MODE", "value": "production"},
        {"key": "API_KEY", "value": "secret", "scope": "RUN_TIME", "type": "SECRET"},
    ]
    assert service["health_check"]["http_path"] == "/.well-known/health"


def test_app_spec_sets_health_check_timing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    driver = DOAppPlatformDriver("nyc3", "project")

    spec_path = driver._create_app_spec(
        "agent-prod", "registry.digitalocean.com/acme/agent:next", 9000, {}, {}
    )

    health_check = yaml.safe_load(spec_path.read_text())["services"][0]["health_check"]
    assert (
        health_check["initial_delay_seconds"],
        health_check["period_seconds"],
        health_check["timeout_seconds"],
    ) == (10, 10, 5)


def test_app_spec_routes_requests_to_web_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    driver = DOAppPlatformDriver("nyc3", "project")

    spec_path = driver._create_app_spec(
        "agent-prod", "registry.digitalocean.com/acme/agent:next", 9000, {}, {}
    )

    service = yaml.safe_load(spec_path.read_text())["services"][0]
    assert service["name"] == "web"
    assert service["routes"] == [{"path": "/"}]


def test_prerequisites_check_doctl_version_and_account(
    mocker: MockerFixture,
) -> None:
    run = mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        side_effect=[
            _completed("doctl 1.0"),
            _completed('{"email": "user@example.com"}'),
        ],
    )

    assert DOAppPlatformDriver("nyc3", "project").check_prerequisites() == []
    assert run.call_args_list == [
        mocker.call(["doctl", "version"], capture_output=True, text=True, check=True),
        mocker.call(
            ["doctl", "account", "get", "--output", "json"],
            capture_output=True,
            text=True,
            check=True,
        ),
    ]


def test_registry_auth_requests_short_lived_write_credentials(
    mocker: MockerFixture,
) -> None:
    run = mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        return_value=_completed(
            json.dumps({
                "auths": {
                    "registry.digitalocean.com": {
                        "auth": "dXNlcjpwYXNzOndpdGgtY29sb24="
                    }
                }
            })
        ),
    )

    assert DOAppPlatformDriver("nyc3", "project").registry_auth() == {
        "username": "user",
        "password": "pass:with-colon",
    }
    run.assert_called_once_with(
        [
            "doctl",
            "registry",
            "docker-config",
            "--read-write",
            "--expiry-seconds",
            "3600",
        ],
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.mark.parametrize("existing", [False, True])
def test_deploy_app_sends_complete_doctl_commands(
    mocker: MockerFixture, tmp_path: Path, existing: bool
) -> None:
    driver = DOAppPlatformDriver("nyc3", "project")
    spec_path = tmp_path / "app.yaml"
    responses = (
        [None, None]
        if existing
        else [
            subprocess.CalledProcessError(1, ["doctl", "apps", "get"]),
            None,
        ]
    )
    run = mocker.patch.object(do_app_platform.subprocess, "run", side_effect=responses)
    mocker.patch.object(driver, "_wait_for_deployment", return_value="https://agent.do")

    driver._deploy_app("agent-prod", spec_path, 30)

    expected_command = (
        ["doctl", "apps", "update", "agent-prod", "--spec", str(spec_path)]
        if existing
        else ["doctl", "apps", "create", "--spec", str(spec_path)]
    )
    assert run.call_args_list == [
        mocker.call(
            ["doctl", "apps", "get", "agent-prod"], capture_output=True, check=True
        ),
        mocker.call(expected_command, capture_output=True, text=True, check=True),
    ]


def test_status_requests_json_and_checks_doctl_failure(mocker: MockerFixture) -> None:
    run = mocker.patch.object(
        do_app_platform.subprocess, "run", return_value=_completed("{}")
    )

    DOAppPlatformDriver("nyc3", "project").get_service_status("agent", "prod")

    run.assert_called_once_with(
        ["doctl", "apps", "get", "agent-prod", "--format", "json"],
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.mark.parametrize("app_data", [{}, {"spec": {}}])
def test_plan_allows_existing_app_without_ingress(
    mocker: MockerFixture, app_data: dict[str, object]
) -> None:
    mocker.patch.object(
        do_app_platform.subprocess, "run", return_value=_completed(json.dumps(app_data))
    )
    mocker.patch.object(DOAppPlatformDriver, "_get_registry_name", return_value="acme")

    plan = DOAppPlatformDriver("nyc3", "project").plan_deployment(
        "agent", "prod", "agent:next"
    )

    assert plan.current_url is None
    assert plan.actions[0].action_type is ActionType.UPDATE


def test_plan_preserves_secret_values_and_update_resource_name(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        return_value=_completed('{"spec": {"ingress": {}}}'),
    )
    mocker.patch.object(DOAppPlatformDriver, "_get_registry_name", return_value="acme")

    plan = DOAppPlatformDriver("nyc3", "project").plan_deployment(
        "agent", "prod", "agent:next", secrets={"API_KEY": "secret"}
    )

    assert plan.target_secrets == {"API_KEY": "secret"}
    assert plan.actions[0].resource_name == "agent-prod"


def test_registry_lookup_requests_plain_account_name(mocker: MockerFixture) -> None:
    run = mocker.patch.object(
        do_app_platform.subprocess, "run", return_value=_completed("acme\n")
    )

    image = DOAppPlatformDriver("nyc3", "project").prepare_registry("agent:next")

    assert image == "registry.digitalocean.com/acme/agent:next"
    run.assert_called_once_with(
        ["doctl", "registry", "get", "--format", "Name", "--no-header"],
        capture_output=True,
        text=True,
        check=True,
    )


def test_deploy_service_sends_configuration_to_app_platform(
    mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    run = mocker.patch.object(do_app_platform.subprocess, "run")
    mocker.patch.object(
        DOAppPlatformDriver, "_wait_for_deployment", return_value="https://agent.do"
    )
    mocker.patch.object(DOAppPlatformDriver, "verify_health", return_value=True)

    result = DOAppPlatformDriver("nyc3", "project").deploy_service(
        "agent",
        "prod",
        "registry.digitalocean.com/acme/worker:next",
        port=9000,
        env_vars={"MODE": "production"},
        secrets={"API_KEY": "secret"},
    )

    assert result.success is True
    assert result.health_status == "healthy"
    spec = yaml.safe_load((tmp_path / ".deployment/do-app-spec.yaml").read_text())
    assert spec["name"] == "agent-prod"
    service = spec["services"][0]
    assert service["image"]["repository"] == "worker"
    assert service["image"]["tag"] == "next"
    assert service["http_port"] == 9000
    assert service["envs"] == [
        {"key": "MODE", "value": "production"},
        {"key": "API_KEY", "value": "secret", "scope": "RUN_TIME", "type": "SECRET"},
        {"key": "SUPERVAIZER_PUBLIC_URL", "value": "https://agent.do"},
    ]
    assert run.call_args_list[1].args[0] == [
        "doctl",
        "apps",
        "update",
        "agent-prod",
        "--spec",
        ".deployment/do-app-spec.yaml",
    ]


def test_wait_requests_app_state_as_checked_json(mocker: MockerFixture) -> None:
    run = mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        return_value=_completed(
            json.dumps({
                "last_deployment_active_at": "2026-12-08T12:00:00Z",
                "spec": {"ingress": {"default_route": "https://agent.do"}},
            })
        ),
    )

    result = DOAppPlatformDriver("nyc3", "project")._wait_for_deployment(
        "agent-prod", 30
    )

    assert result == "https://agent.do"
    run.assert_called_once_with(
        ["doctl", "apps", "get", "agent-prod", "--format", "json"],
        capture_output=True,
        text=True,
        check=True,
    )


def test_wait_polls_again_after_ten_seconds(mocker: MockerFixture) -> None:
    mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        side_effect=[
            _completed("{}"),
            _completed(
                json.dumps({
                    "last_deployment_active_at": "2026-12-08T12:00:00Z",
                    "spec": {"ingress": {"default_route": "https://agent.do"}},
                })
            ),
        ],
    )
    sleep = mocker.patch.object(do_app_platform.time, "sleep")

    result = DOAppPlatformDriver("nyc3", "project")._wait_for_deployment(
        "agent-prod", 30
    )

    assert result == "https://agent.do"
    sleep.assert_called_once_with(10)


def test_app_spec_sets_health_check_thresholds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    driver = DOAppPlatformDriver("nyc3", "project")

    spec_path = driver._create_app_spec(
        "agent-prod", "registry.digitalocean.com/acme/agent:next", 9000, {}, {}
    )

    health_check = yaml.safe_load(spec_path.read_text())["services"][0]["health_check"]
    assert health_check["success_threshold"] == 1
    assert health_check["failure_threshold"] == 3


def test_deploy_app_forwards_timeout_to_deployment_wait(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    driver = DOAppPlatformDriver("nyc3", "project")
    mocker.patch.object(do_app_platform.subprocess, "run")
    wait = mocker.patch.object(
        driver, "_wait_for_deployment", return_value="https://agent.do"
    )

    assert (
        driver._deploy_app("agent-prod", tmp_path / "app.yaml", 42)
        == "https://agent.do"
    )
    wait.assert_called_once_with("agent-prod", 42)


def test_destroy_checks_doctl_exit_status(mocker: MockerFixture) -> None:
    run = mocker.patch.object(do_app_platform.subprocess, "run")

    result = DOAppPlatformDriver("nyc3", "project").destroy_service("agent", "prod")

    assert result.success is True
    run.assert_called_once_with(
        ["doctl", "apps", "delete", "agent-prod", "--force"], check=True
    )


def test_destroy_reports_doctl_failure(mocker: MockerFixture) -> None:
    failure = subprocess.CalledProcessError(1, ["doctl", "apps", "delete"])
    mocker.patch.object(do_app_platform.subprocess, "run", side_effect=failure)

    result = DOAppPlatformDriver("nyc3", "project").destroy_service("agent", "prod")

    assert result.success is False
    assert result.error_message == str(failure)


def test_public_url_update_adds_missing_environment_list(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    spec_path = tmp_path / "app.yaml"
    spec_path.write_text("services:\n- name: web\n")
    run = mocker.patch.object(do_app_platform.subprocess, "run")

    DOAppPlatformDriver("nyc3", "project")._set_public_url(
        "agent-prod", "https://agent.do", spec_path
    )

    assert yaml.safe_load(spec_path.read_text())["services"][0]["envs"] == [
        {"key": "SUPERVAIZER_PUBLIC_URL", "value": "https://agent.do"}
    ]
    run.assert_called_once_with(
        ["doctl", "apps", "update", "agent-prod", "--spec", str(spec_path)],
        check=True,
    )


def test_plan_queries_the_requested_app_and_reports_new_resources(
    mocker: MockerFixture,
) -> None:
    run = mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        side_effect=subprocess.CalledProcessError(1, ["doctl"]),
    )
    driver = DOAppPlatformDriver("nyc3", "project")
    mocker.patch.object(
        driver, "_get_registry_name", side_effect=RuntimeError("absent")
    )

    plan = driver.plan_deployment("agent", "prod", "agent:next")

    run.assert_called_once_with(
        ["doctl", "apps", "get", "agent-prod", "--format", "json"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert plan.actions[0].resource_name == "agent-prod"
    assert plan.actions[1].resource_name == "container-registry"
    assert plan.current_image is None


def test_deploy_returns_url_and_checks_health_with_deployment_timeout(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    driver = DOAppPlatformDriver("nyc3", "project")
    spec_path = tmp_path / "app.yaml"
    mocker.patch.object(driver, "_create_app_spec", return_value=spec_path)
    deploy = mocker.patch.object(driver, "_deploy_app", return_value="https://agent.do")
    mocker.patch.object(driver, "_set_public_url")
    health = mocker.patch.object(driver, "verify_health", return_value=True)

    result = driver.deploy_service("agent", "prod", "image:next", timeout=42)

    assert result.service_url == "https://agent.do"
    assert result.health_status == "healthy"
    deploy.assert_called_once_with("agent-prod", spec_path, 42)
    health.assert_called_once_with("https://agent.do")


def test_app_spec_can_be_written_again_for_a_later_deployment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    driver = DOAppPlatformDriver("nyc3", "project")
    image = "registry.digitalocean.com/acme/agent:next"

    driver._create_app_spec("agent-prod", image, 8000, {}, {})
    spec_path = driver._create_app_spec("agent-prod", image, 9000, {}, {})

    assert yaml.safe_load(spec_path.read_text())["services"][0]["http_port"] == 9000


def test_plan_missing_app_reports_defaults_and_no_current_state(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        side_effect=subprocess.CalledProcessError(1, ["doctl"]),
    )
    mocker.patch.object(DOAppPlatformDriver, "_get_registry_name", return_value="acme")

    plan = DOAppPlatformDriver("nyc3", "project").plan_deployment(
        "agent", "prod", "agent:next"
    )

    assert plan.target_port == 8000
    assert plan.current_url is None
    assert plan.current_status is None
    assert (
        plan.actions[0].description
        == "Create new App Platform app with image agent:next"
    )
    assert plan.actions[1].description == "Container registry exists"


def test_app_spec_preserves_nested_repository_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    driver = DOAppPlatformDriver("nyc3", "project")

    spec_path = driver._create_app_spec(
        "agent-prod", "registry.digitalocean.com/acme/team/agent:next", 8000, {}, {}
    )

    image = yaml.safe_load(spec_path.read_text())["services"][0]["image"]
    assert image["repository"] == "team/agent"
    assert image["tag"] == "next"


def test_status_reports_unhealthy_when_health_check_fails(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        return_value=_completed(
            json.dumps({"spec": {"ingress": {"default_route": "https://agent.do"}}})
        ),
    )
    health = mocker.patch.object(
        DOAppPlatformDriver, "verify_health", return_value=False
    )

    result = DOAppPlatformDriver("nyc3", "project").get_service_status("agent", "prod")

    assert result.success is True
    assert result.health_status == "unhealthy"
    health.assert_called_once_with("https://agent.do")


def test_plan_describes_existing_app_update(mocker: MockerFixture) -> None:
    mocker.patch.object(
        do_app_platform.subprocess, "run", return_value=_completed("{}")
    )
    mocker.patch.object(DOAppPlatformDriver, "_get_registry_name", return_value="acme")

    plan = DOAppPlatformDriver("nyc3", "project").plan_deployment(
        "agent", "prod", "agent:next"
    )

    assert (
        plan.actions[0].description == "Update App Platform app with image agent:next"
    )


def test_registry_lookup_explains_how_to_create_missing_registry(
    mocker: MockerFixture,
) -> None:
    failure = subprocess.CalledProcessError(1, ["doctl", "registry", "get"])
    mocker.patch.object(do_app_platform.subprocess, "run", side_effect=failure)

    with pytest.raises(RuntimeError) as error:
        DOAppPlatformDriver("nyc3", "project").prepare_registry("agent:next")

    assert str(error.value) == (
        "No DigitalOcean container registry found. "
        "Create one with `doctl registry create <name>`."
    )
    assert error.value.__cause__ is failure


def test_deploy_reports_doctl_update_failure(mocker: MockerFixture) -> None:
    failure = subprocess.CalledProcessError(1, ["doctl", "apps", "update"])
    mocker.patch.object(
        do_app_platform.subprocess,
        "run",
        side_effect=[_completed(""), failure, failure],
    )
    mocker.patch.object(
        DOAppPlatformDriver, "_create_app_spec", return_value=Path("app.yaml")
    )

    result = DOAppPlatformDriver("nyc3", "project").deploy_service(
        "agent", "prod", "image:next"
    )

    assert result.success is False
    assert result.error_message == f"App deployment failed: {failure}"
    assert result.error_details == {"exception_type": "RuntimeError"}


def test_deployment_spec_keeps_secrets_private(
    mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(
        DOAppPlatformDriver, "_deploy_app", return_value="https://agent.do"
    )
    mocker.patch.object(DOAppPlatformDriver, "_set_public_url")
    mocker.patch.object(DOAppPlatformDriver, "verify_health", return_value=True)

    result = DOAppPlatformDriver("nyc3", "project").deploy_service(
        "agent",
        "prod",
        "registry.digitalocean.com/acme/agent:next",
        secrets={"API_KEY": "secret"},
    )

    assert result.success is True
    spec_path = tmp_path / ".deployment/do-app-spec.yaml"
    assert spec_path.stat().st_mode & 0o777 == 0o600
    assert yaml.safe_load(spec_path.read_text())["services"][0]["envs"] == [
        {"key": "API_KEY", "value": "secret", "scope": "RUN_TIME", "type": "SECRET"}
    ]


def test_deploy_service_uses_default_port_and_timeout(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    driver = DOAppPlatformDriver("nyc3", "project")
    spec_path = tmp_path / "app.yaml"
    create_spec = mocker.patch.object(
        driver, "_create_app_spec", return_value=spec_path
    )
    deploy = mocker.patch.object(driver, "_deploy_app", return_value="https://agent.do")
    mocker.patch.object(driver, "_set_public_url")
    mocker.patch.object(driver, "verify_health", return_value=True)

    result = driver.deploy_service("agent", "prod", "agent:next")

    assert result.success is True
    create_spec.assert_called_once_with("agent-prod", "agent:next", 8000, {}, {})
    deploy.assert_called_once_with("agent-prod", spec_path, 300)


def test_public_url_update_reports_doctl_failure(
    mocker: MockerFixture, tmp_path: Path
) -> None:
    spec_path = tmp_path / "app.yaml"
    spec_path.write_text("services:\n- name: web\n")
    failure = subprocess.CalledProcessError(1, ["doctl", "apps", "update"])
    mocker.patch.object(do_app_platform.subprocess, "run", side_effect=failure)
    error = mocker.patch.object(do_app_platform.log, "error")

    DOAppPlatformDriver("nyc3", "project")._set_public_url(
        "agent-prod", "https://agent.do", spec_path
    )

    error.assert_called_once_with(f"Failed to set SUPERVAIZER_PUBLIC_URL: {failure}")
