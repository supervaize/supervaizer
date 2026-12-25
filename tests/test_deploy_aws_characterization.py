# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Characterize AWS App Runner deployment behavior at provider boundaries."""

import subprocess

import pytest
from pytest_mock import MockerFixture

from supervaizer.deploy.drivers import aws_app_runner
from supervaizer.deploy.drivers.aws_app_runner import (
    AWSAppRunnerDriver,
    ClientError,
    NoCredentialsError,
)
from supervaizer.deploy.drivers.base import ActionType, ResourceType


def _client_error(code: str, operation: str) -> ClientError:
    return ClientError({"Error": {"Code": code}}, operation)


@pytest.fixture
def driver(mocker: MockerFixture) -> AWSAppRunnerDriver:
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=mocker.Mock())
    driver = AWSAppRunnerDriver("us-east-1", "account")
    mocker.patch.object(driver, "_get_account_id", return_value="123456789012")
    return driver


def test_aws_account_id_uses_current_sts_identity(mocker: MockerFixture) -> None:
    sts = mocker.Mock()
    sts.get_caller_identity.return_value = {"Account": "123456789012"}
    client = mocker.patch.object(aws_app_runner.boto3, "client", return_value=sts)
    driver = AWSAppRunnerDriver.__new__(AWSAppRunnerDriver)

    assert driver._get_account_id() == "123456789012"
    client.assert_called_once_with("sts")
    sts.get_caller_identity.assert_called_once_with()


def test_aws_account_id_does_not_fall_back_when_sts_fails(
    mocker: MockerFixture,
) -> None:
    sts = mocker.Mock()
    sts.get_caller_identity.side_effect = RuntimeError("STS unavailable")
    mocker.patch.object(aws_app_runner.boto3, "client", return_value=sts)
    driver = AWSAppRunnerDriver.__new__(AWSAppRunnerDriver)

    with pytest.raises(RuntimeError, match="STS unavailable"):
        driver._get_account_id()


def test_deploy_reports_unhealthy_service(
    driver: AWSAppRunnerDriver, mocker: MockerFixture
) -> None:
    mocker.patch.object(driver, "_create_or_update_secrets", return_value={})
    mocker.patch.object(driver, "_create_or_update_service", return_value="arn:service")
    mocker.patch.object(
        driver, "_wait_for_service_ready", return_value="https://app.aws"
    )
    mocker.patch.object(driver, "_set_public_url")
    mocker.patch.object(driver, "verify_health", return_value=False)

    result = driver.deploy_service("agent", "prod", "image:next")

    assert result.success is True
    assert result.health_status == "unhealthy"


class TestAWSAppRunnerCharacterization:
    """Describe the current public AWS driver contract without AWS access."""

    def test_plan_checks_each_secret_and_describes_its_action(
        self, driver: AWSAppRunnerDriver
    ) -> None:
        driver.apprunner_client.describe_service.return_value = {
            "Service": {"ServiceUrl": "https://app.aws", "Status": "RUNNING"}
        }
        driver.secrets_client.describe_secret.side_effect = [
            {},
            _client_error("ResourceNotFoundException", "DescribeSecret"),
        ]

        plan = driver.plan_deployment(
            "agent",
            "dev",
            "agent:next",
            secrets={"SUPERVAIZER_API_KEY": "key", "SUPERVAIZER_PRIVATE_KEY": "pem"},
        )

        assert [
            call.kwargs for call in driver.secrets_client.describe_secret.call_args_list
        ] == [
            {"SecretId": "agent-dev-api-key"},
            {"SecretId": "agent-dev-rsa-key"},
        ]
        assert [
            (action.action_type, action.description) for action in plan.actions[-2:]
        ] == [
            (ActionType.UPDATE, "Update secret agent-dev-api-key"),
            (ActionType.CREATE, "Create secret agent-dev-rsa-key"),
        ]

    def test_plan_reports_existing_service_registry_and_secret_updates(
        self, driver: AWSAppRunnerDriver
    ) -> None:
        driver.apprunner_client.describe_service.return_value = {
            "Service": {"ServiceUrl": "https://app.aws", "Status": "RUNNING"}
        }

        plan = driver.plan_deployment(
            "agent",
            "prod",
            "registry/agent:next",
            port=9000,
            env_vars={"MODE": "prod"},
            secrets={"SUPERVAIZER_API_KEY": "secret"},
        )

        assert plan.current_image == "https://app.aws"
        assert plan.current_url == "https://app.aws"
        assert plan.current_status == "RUNNING"
        assert plan.target_port == 9000
        assert plan.target_env_vars == {"MODE": "prod"}
        assert [
            (action.resource_type, action.action_type) for action in plan.actions
        ] == [
            (ResourceType.SERVICE, ActionType.UPDATE),
            (ResourceType.REGISTRY, ActionType.NOOP),
            (ResourceType.SECRET, ActionType.UPDATE),
        ]

    def test_plan_creates_missing_resources_and_scopes_secret_names(
        self, driver: AWSAppRunnerDriver
    ) -> None:
        driver.apprunner_client.describe_service.side_effect = _client_error(
            "ResourceNotFoundException", "DescribeService"
        )
        driver.ecr_client.describe_repositories.side_effect = _client_error(
            "RepositoryNotFoundException", "DescribeRepositories"
        )
        driver.secrets_client.describe_secret.side_effect = _client_error(
            "ResourceNotFoundException", "DescribeSecret"
        )

        plan = driver.plan_deployment(
            "agent", "dev", "agent:next", secrets={"SUPERVAIZER_PRIVATE_KEY": "pem"}
        )

        assert [
            (action.resource_type, action.action_type) for action in plan.actions
        ] == [
            (ResourceType.SERVICE, ActionType.CREATE),
            (ResourceType.REGISTRY, ActionType.CREATE),
            (ResourceType.SECRET, ActionType.CREATE),
        ]
        assert plan.actions[-1].resource_name == "agent-dev-rsa-key"

    def test_deploy_returns_running_result_after_ready_service(
        self, driver: AWSAppRunnerDriver, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            driver,
            "_create_or_update_secrets",
            return_value={"SUPERVAIZER_API_KEY": "arn:key"},
        )
        mocker.patch.object(
            driver, "_create_or_update_service", return_value="arn:service"
        )
        mocker.patch.object(
            driver, "_wait_for_service_ready", return_value="https://app.aws"
        )
        set_public_url = mocker.patch.object(driver, "_set_public_url")
        mocker.patch.object(driver, "verify_health", return_value=True)
        mocker.patch.object(aws_app_runner.time, "time", side_effect=[10.0, 13.5])

        result = driver.deploy_service(
            "agent", "prod", "image:next", env_vars={"MODE": "prod"}, timeout=42
        )

        assert (result.success, result.service_url, result.service_id) == (
            True,
            "https://app.aws",
            "arn:service",
        )
        assert (result.status, result.health_status, result.deployment_time) == (
            "running",
            "healthy",
            3.5,
        )
        set_public_url.assert_called_once_with("arn:service", "https://app.aws")

    def test_deploy_returns_provider_error_details(
        self, driver: AWSAppRunnerDriver, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            driver, "_create_or_update_secrets", side_effect=ValueError("bad secret")
        )
        create_service = mocker.patch.object(
            driver,
            "_create_or_update_service",
            side_effect=AssertionError(
                "Service creation must not follow a secret error"
            ),
        )

        result = driver.deploy_service("agent", "prod", "image:next")

        assert result.success is False
        assert result.error_message == "bad secret"
        assert result.error_details == {"exception_type": "ValueError"}
        create_service.assert_not_called()

    @pytest.mark.parametrize("keep_secrets", [False, True])
    def test_destroy_removes_service_repository_and_optional_secrets(
        self,
        driver: AWSAppRunnerDriver,
        mocker: MockerFixture,
        keep_secrets: bool,
    ) -> None:
        delete_secrets = mocker.patch.object(driver, "_delete_secrets")

        result = driver.destroy_service("agent", "prod", keep_secrets=keep_secrets)

        assert result.success is True
        assert result.status == "deleted"
        assert driver.ecr_client.delete_repository.call_args.kwargs == {
            "repositoryName": "agent-prod",
            "force": True,
        }
        if keep_secrets:
            delete_secrets.assert_not_called()
        else:
            delete_secrets.assert_called_once_with("agent-prod")

    def test_destroy_missing_service_is_successful_noop(
        self, driver: AWSAppRunnerDriver
    ) -> None:
        driver.apprunner_client.delete_service.side_effect = _client_error(
            "ResourceNotFoundException", "DeleteService"
        )

        result = driver.destroy_service("agent", "prod")

        assert (result.success, result.status) == (True, "not_found")

    @pytest.mark.parametrize(
        ("service_url", "health", "expected_health"),
        [("https://app.aws", True, "healthy"), (None, False, "unknown")],
    )
    def test_status_maps_provider_service_and_health(
        self,
        driver: AWSAppRunnerDriver,
        mocker: MockerFixture,
        service_url: str | None,
        health: bool,
        expected_health: str,
    ) -> None:
        driver.apprunner_client.describe_service.return_value = {
            "Service": {"ServiceUrl": service_url, "Status": "RUNNING"}
        }
        verify_health = mocker.patch.object(
            driver, "verify_health", return_value=health
        )

        result = driver.get_service_status("agent", "prod")

        assert (
            result.success,
            result.service_url,
            result.status,
            result.health_status,
        ) == (
            True,
            service_url,
            "RUNNING",
            expected_health,
        )
        if service_url:
            verify_health.assert_called_once_with(service_url)
        else:
            verify_health.assert_not_called()

    def test_status_missing_service_has_not_found_result(
        self, driver: AWSAppRunnerDriver
    ) -> None:
        driver.apprunner_client.describe_service.side_effect = _client_error(
            "ResourceNotFoundException", "DescribeService"
        )

        result = driver.get_service_status("agent", "prod")

        assert (result.success, result.status, result.error_message) == (
            False,
            "not_found",
            "Service not found",
        )

    def test_prerequisites_report_cli_credentials_and_identity_failures(
        self, driver: AWSAppRunnerDriver, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            aws_app_runner.subprocess,
            "run",
            side_effect=subprocess.CalledProcessError(1, ["aws", "--version"]),
        )
        sts_client = mocker.Mock()
        sts_client.get_caller_identity.side_effect = NoCredentialsError()
        mocker.patch.object(aws_app_runner.boto3, "client", return_value=sts_client)
        mocker.patch.object(
            driver, "_get_account_id", side_effect=RuntimeError("denied")
        )

        assert driver.check_prerequisites() == [
            "AWS CLI not found or not working",
            "AWS credentials not found",
            "Failed to get AWS account ID: denied",
        ]

    def test_delete_secrets_uses_all_scoped_names_and_continues_after_errors(
        self, driver: AWSAppRunnerDriver
    ) -> None:
        def delete_secret(**kwargs: str) -> None:
            secret_id = kwargs["SecretId"]
            if secret_id.endswith("api-key"):
                raise _client_error("ResourceNotFoundException", "DeleteSecret")
            if secret_id.endswith("rsa-key"):
                raise _client_error("AccessDeniedException", "DeleteSecret")

        driver.secrets_client.delete_secret.side_effect = delete_secret

        driver._delete_secrets("agent-prod")

        assert [
            call.kwargs["SecretId"]
            for call in driver.secrets_client.delete_secret.call_args_list
        ] == [
            "agent-prod-api-key",
            "agent-prod-rsa-key",
            "agent-prod-studio-api-key",
        ]
        assert all(
            call.kwargs["ForceDeleteWithoutRecovery"] is True
            for call in driver.secrets_client.delete_secret.call_args_list
        )

    @pytest.mark.parametrize("failure_at", ["service", "registry", "secret"])
    def test_plan_reraises_unexpected_provider_errors(
        self, driver: AWSAppRunnerDriver, failure_at: str
    ) -> None:
        unexpected_error = _client_error("AccessDeniedException", "ProviderCall")
        if failure_at == "service":
            driver.apprunner_client.describe_service.side_effect = unexpected_error
        else:
            driver.apprunner_client.describe_service.return_value = {
                "Service": {"ServiceUrl": "https://app.aws", "Status": "RUNNING"}
            }
        if failure_at == "registry":
            driver.ecr_client.describe_repositories.side_effect = unexpected_error
        if failure_at == "secret":
            driver.secrets_client.describe_secret.side_effect = unexpected_error

        with pytest.raises(ClientError):
            driver.plan_deployment(
                "agent",
                "prod",
                "image:next",
                secrets={"SUPERVAIZER_API_KEY": "secret"},
            )

    @pytest.mark.parametrize(
        ("status", "expected_url"),
        [("RUNNING", "https://app.aws"), ("OPERATION_IN_PROGRESS", None)],
    )
    def test_wait_polls_until_ready_or_times_out_while_pending(
        self,
        driver: AWSAppRunnerDriver,
        mocker: MockerFixture,
        status: str,
        expected_url: str | None,
    ) -> None:
        driver.apprunner_client.describe_service.return_value = {
            "Service": {"Status": status, "ServiceUrl": "https://app.aws"}
        }
        mocker.patch.object(aws_app_runner.time, "sleep")
        if expected_url:
            mocker.patch.object(aws_app_runner.time, "time", side_effect=[0.0, 0.0])
            assert driver._wait_for_service_ready("arn:service", 1) == expected_url
        else:
            mocker.patch.object(
                aws_app_runner.time, "time", side_effect=[0.0, 0.0, 1.0]
            )
            with pytest.raises(TimeoutError, match="did not become ready"):
                driver._wait_for_service_ready("arn:service", 1)


def test_deploy_polls_pending_service_after_ten_seconds(
    driver: AWSAppRunnerDriver, mocker: MockerFixture
) -> None:
    mocker.patch.object(driver, "_create_or_update_secrets", return_value={})
    mocker.patch.object(driver, "_create_or_update_service", return_value="arn:service")
    mocker.patch.object(driver, "_set_public_url")
    mocker.patch.object(driver, "verify_health", return_value=True)
    mocker.patch.object(aws_app_runner.time, "time", side_effect=[0, 0, 0, 10, 10])
    sleep = mocker.patch.object(aws_app_runner.time, "sleep")
    driver.apprunner_client.describe_service.side_effect = [
        {"Service": {"Status": "OPERATION_IN_PROGRESS", "ServiceUrl": ""}},
        {"Service": {"Status": "RUNNING", "ServiceUrl": "https://app.aws"}},
    ]

    result = driver.deploy_service("agent", "prod", "image:next", timeout=30)

    assert result.success is True
    assert result.service_url == "https://app.aws"
    sleep.assert_called_once_with(10)
    assert driver.apprunner_client.describe_service.call_count == 2


def test_deploy_passes_secret_references_to_app_runner(
    driver: AWSAppRunnerDriver, mocker: MockerFixture
) -> None:
    create_secrets = mocker.patch.object(
        driver,
        "_create_or_update_secrets",
        return_value={"SUPERVAIZER_API_KEY": "arn:key"},
    )
    create_service = mocker.patch.object(
        driver, "_create_or_update_service", return_value="arn:service"
    )
    mocker.patch.object(
        driver, "_wait_for_service_ready", return_value="https://app.aws"
    )
    mocker.patch.object(driver, "_set_public_url")
    mocker.patch.object(driver, "verify_health", return_value=True)

    result = driver.deploy_service(
        "agent",
        "prod",
        "image:next",
        env_vars={"MODE": "prod"},
        secrets={"SUPERVAIZER_API_KEY": "test-api-key"},
    )

    assert result.success is True
    create_secrets.assert_called_once_with(
        "agent-prod", {"SUPERVAIZER_API_KEY": "test-api-key"}
    )
    create_service.assert_called_once_with(
        "agent-prod",
        "image:next",
        8000,
        {"MODE": "prod"},
        {"SUPERVAIZER_API_KEY": "arn:key"},
    )


def test_prepare_registry_creates_scanned_repository(
    driver: AWSAppRunnerDriver,
) -> None:
    driver.ecr_client.describe_repositories.side_effect = _client_error(
        "RepositoryNotFoundException", "DescribeRepositories"
    )

    image = driver.prepare_registry("agent-prod:v2")

    assert image == "123456789012.dkr.ecr.us-east-1.amazonaws.com/agent-prod:v2"
    driver.ecr_client.create_repository.assert_called_once_with(
        repositoryName="agent-prod",
        imageTagMutability="MUTABLE",
        imageScanningConfiguration={"scanOnPush": True},
    )


def test_prepare_registry_propagates_ecr_access_denial(
    driver: AWSAppRunnerDriver,
) -> None:
    driver.ecr_client.describe_repositories.side_effect = _client_error(
        "AccessDeniedException", "DescribeRepositories"
    )

    with pytest.raises(ClientError):
        driver.prepare_registry("agent-prod:v2")

    driver.ecr_client.create_repository.assert_not_called()


def test_status_returns_identity_and_unhealthy_result(
    driver: AWSAppRunnerDriver, mocker: MockerFixture
) -> None:
    mocker.patch.object(driver, "verify_health", return_value=False)
    driver.apprunner_client.describe_service.return_value = {
        "Service": {"ServiceUrl": "https://app.aws", "Status": "RUNNING"}
    }

    result = driver.get_service_status("agent", "prod")

    service_arn = "arn:aws:apprunner:us-east-1:123456789012:service/agent-prod"
    driver.apprunner_client.describe_service.assert_called_once_with(
        ServiceArn=service_arn
    )
    assert result.service_id == service_arn
    assert result.health_status == "unhealthy"


def test_status_reports_access_denial(driver: AWSAppRunnerDriver) -> None:
    error = _client_error("AccessDeniedException", "DescribeService")
    driver.apprunner_client.describe_service.side_effect = error

    result = driver.get_service_status("agent", "prod")

    assert result.success is False
    assert result.error_message == str(error)


def test_plan_preserves_target_settings_and_scoped_resource_names(
    driver: AWSAppRunnerDriver,
) -> None:
    driver.apprunner_client.describe_service.return_value = {
        "Service": {"ServiceUrl": "https://app.aws", "Status": "RUNNING"}
    }

    plan = driver.plan_deployment(
        "agent", "prod", "image:next", secrets={"SUPERVAIZER_API_KEY": "test-key"}
    )

    driver.apprunner_client.describe_service.assert_called_once_with(
        ServiceArn="arn:aws:apprunner:us-east-1:123456789012:service/agent-prod"
    )
    assert plan.target_port == 8000
    assert plan.project_id == "account"
    assert plan.target_secrets == {"SUPERVAIZER_API_KEY": "test-key"}
    assert plan.actions[0].resource_name == "agent-prod"
    assert (
        plan.actions[0].description == "Update App Runner service with image image:next"
    )
    assert plan.actions[1].resource_name == "agent-prod"


def test_prepare_registry_checks_only_the_requested_repository(
    driver: AWSAppRunnerDriver,
) -> None:
    image = driver.prepare_registry("agent-prod:v2")

    assert image == "123456789012.dkr.ecr.us-east-1.amazonaws.com/agent-prod:v2"
    driver.ecr_client.describe_repositories.assert_called_once_with(
        repositoryNames=["agent-prod"]
    )
    driver.ecr_client.create_repository.assert_not_called()


def test_deploy_creates_missing_secret_and_passes_its_arn(
    driver: AWSAppRunnerDriver,
    mocker: MockerFixture,
) -> None:
    driver.secrets_client.update_secret.side_effect = _client_error(
        "ResourceNotFoundException", "UpdateSecret"
    )
    driver.secrets_client.create_secret.return_value = {"ARN": "arn:created-key"}
    create_service = mocker.patch.object(
        driver, "_create_or_update_service", return_value="arn:service"
    )
    mocker.patch.object(
        driver, "_wait_for_service_ready", return_value="https://app.aws"
    )
    mocker.patch.object(driver, "_set_public_url")
    mocker.patch.object(driver, "verify_health", return_value=True)

    result = driver.deploy_service(
        "agent", "prod", "image:next", secrets={"SUPERVAIZER_API_KEY": "test-key"}
    )

    assert result.success is True
    driver.secrets_client.update_secret.assert_called_once_with(
        SecretId="agent-prod-api-key", SecretString="test-key"
    )
    driver.secrets_client.create_secret.assert_called_once_with(
        Name="agent-prod-api-key",
        SecretString="test-key",
        Description="Secret for Supervaizer deployment",
    )
    assert create_service.call_args.args[4] == {
        "SUPERVAIZER_API_KEY": "arn:created-key"
    }


def test_deploy_stops_when_secret_update_is_denied(
    driver: AWSAppRunnerDriver, mocker: MockerFixture
) -> None:
    error = _client_error("AccessDeniedException", "UpdateSecret")
    driver.secrets_client.update_secret.side_effect = error
    create_service = mocker.patch.object(driver, "_create_or_update_service")

    result = driver.deploy_service(
        "agent", "prod", "image:next", secrets={"SUPERVAIZER_API_KEY": "test-key"}
    )

    assert result.success is False
    assert result.error_message == str(error)
    driver.secrets_client.create_secret.assert_not_called()
    create_service.assert_not_called()


def test_deploy_checks_the_created_service_and_its_health_url(
    driver: AWSAppRunnerDriver,
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(driver, "_create_or_update_secrets", return_value={})
    mocker.patch.object(driver, "_create_or_update_service", return_value="arn:service")
    mocker.patch.object(driver, "_set_public_url")
    mocker.patch.object(
        driver, "verify_health", side_effect=lambda url: url == "https://app.aws"
    )
    driver.apprunner_client.describe_service.return_value = {
        "Service": {"Status": "RUNNING", "ServiceUrl": "https://app.aws"}
    }

    result = driver.deploy_service("agent", "prod", "image:next", timeout=42)

    assert result.success is True
    assert result.health_status == "healthy"
    driver.apprunner_client.describe_service.assert_called_once_with(
        ServiceArn="arn:service"
    )


def test_update_uses_account_scoped_service_arn(driver: AWSAppRunnerDriver) -> None:
    arn = driver._create_or_update_service(
        "agent-prod", "image:v2", 9000, {"MODE": "prod"}, {"KEY": "arn:secret"}
    )

    expected_arn = "arn:aws:apprunner:us-east-1:123456789012:service/agent-prod"
    assert arn == expected_arn
    request = driver.apprunner_client.update_service.call_args.kwargs
    assert request["ServiceArn"] == expected_arn
    assert request["SourceConfiguration"] == {
        "ImageRepository": {
            "ImageIdentifier": "image:v2",
            "ImageConfiguration": {
                "Port": "9000",
                "RuntimeEnvironmentVariables": {"MODE": "prod"},
                "RuntimeEnvironmentSecrets": {"KEY": "arn:secret"},
            },
            "ImageRepositoryType": "ECR",
        },
        "AutoDeploymentsEnabled": False,
    }


def test_create_service_uses_provider_arn_and_deployment_configuration(
    driver: AWSAppRunnerDriver,
) -> None:
    driver.apprunner_client.update_service.side_effect = _client_error(
        "ResourceNotFoundException", "UpdateService"
    )
    driver.apprunner_client.create_service.return_value = {
        "Service": {"ServiceArn": "arn:aws:apprunner:created-service"}
    }

    arn = driver._create_or_update_service(
        "agent-prod", "image:v2", 9000, {"MODE": "prod"}, {"KEY": "arn:secret"}
    )

    assert arn == "arn:aws:apprunner:created-service"
    driver.apprunner_client.create_service.assert_called_once_with(
        ServiceName="agent-prod",
        SourceConfiguration={
            "ImageRepository": {
                "ImageIdentifier": "image:v2",
                "ImageConfiguration": {
                    "Port": "9000",
                    "RuntimeEnvironmentVariables": {"MODE": "prod"},
                    "RuntimeEnvironmentSecrets": {"KEY": "arn:secret"},
                },
                "ImageRepositoryType": "ECR",
            },
            "AutoDeploymentsEnabled": False,
        },
        InstanceConfiguration={"Cpu": "0.25 vCPU", "Memory": "0.5 GB"},
        HealthCheckConfiguration={
            "Protocol": "HTTP",
            "Path": "/.well-known/health",
            "Interval": 10,
            "Timeout": 5,
            "HealthyThreshold": 1,
            "UnhealthyThreshold": 5,
        },
    )
