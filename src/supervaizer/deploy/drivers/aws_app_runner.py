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
AWS App Runner Driver

This module implements deployment to AWS App Runner.
"""

import base64
import subprocess
import time
from typing import TYPE_CHECKING, Any

from rich.console import Console

from supervaizer.common import log
from supervaizer.deploy.drivers.base import (
    SECRET_ENV_VARS,
    ActionType,
    BaseDriver,
    DeploymentPlan,
    DeploymentResult,
    ResourceAction,
    ResourceType,
    split_image_tag,
)

console = Console()

# Conditional imports for AWS libraries
if TYPE_CHECKING:
    import boto3
    from botocore.exceptions import ClientError, NoCredentialsError

    AWS_AVAILABLE = True
else:
    try:
        import boto3
        from botocore.exceptions import ClientError, NoCredentialsError

        AWS_AVAILABLE = True
    except ImportError:
        AWS_AVAILABLE = False

        # Create dummy classes for type hints when not available
        class ClientError(Exception):
            pass

        class NoCredentialsError(Exception):
            pass

        class boto3:
            @staticmethod
            def client(*args: Any, **kwargs: Any) -> Any:
                pass


class AWSAppRunnerDriver(BaseDriver):
    """Driver for deploying to AWS App Runner."""

    def __init__(self, region: str, project_id: str | None = None) -> None:
        """Initialize AWS App Runner driver."""
        if not AWS_AVAILABLE:
            raise ImportError(
                "AWS libraries not available. Install with: pip install boto3"
            )

        super().__init__(region, project_id)

        # Initialize AWS clients
        try:
            self.apprunner_client = boto3.client("apprunner", region_name=region)
            self.ecr_client = boto3.client("ecr", region_name=region)
            self.secrets_client = boto3.client("secretsmanager", region_name=region)
            self.iam_client = boto3.client("iam", region_name=region)
        except NoCredentialsError:
            raise RuntimeError("AWS credentials not found")

    def plan_deployment(
        self,
        service_name: str,
        environment: str,
        image_tag: str,
        port: int = 8000,
        env_vars: dict[str, str] | None = None,
        secrets: dict[str, str] | None = None,
    ) -> DeploymentPlan:
        """Plan deployment changes without applying them."""
        full_service_name = self.get_service_key(service_name, environment)
        current_image, current_url, current_status, service_action = self._plan_service(
            full_service_name, image_tag
        )
        registry_action = self._plan_registry(service_name, environment)
        secret_actions = self._plan_secrets(full_service_name, secrets or {})
        actions = [service_action, registry_action, *secret_actions]

        return DeploymentPlan(
            platform="aws-app-runner",
            service_name=service_name,
            environment=environment,
            region=self.region,
            project_id=self.project_id,
            actions=actions,
            current_image=current_image,
            current_url=current_url,
            current_status=current_status,
            target_image=image_tag,
            target_port=port,
            target_env_vars=env_vars or {},
            target_secrets=secrets or {},
        )

    def _plan_service(
        self, service_name: str, image_tag: str
    ) -> tuple[str | None, str | None, str | None, ResourceAction]:
        """Return current App Runner state and the required service action."""
        try:
            response = self.apprunner_client.describe_service(
                ServiceArn=f"arn:aws:apprunner:{self.region}:{self._get_account_id()}:service/{service_name}"
            )
            service = response["Service"]
            service_url = service["ServiceUrl"]
            return (
                service_url,
                service_url,
                service["Status"],
                ResourceAction(
                    resource_type=ResourceType.SERVICE,
                    action_type=ActionType.UPDATE,
                    resource_name=service_name,
                    description=f"Update App Runner service with image {image_tag}",
                ),
            )
        except ClientError as error:
            if error.response["Error"]["Code"] != "ResourceNotFoundException":
                raise
            return (
                None,
                None,
                None,
                ResourceAction(
                    resource_type=ResourceType.SERVICE,
                    action_type=ActionType.CREATE,
                    resource_name=service_name,
                    description=f"Create new App Runner service with image {image_tag}",
                ),
            )

    def _plan_registry(self, service_name: str, environment: str) -> ResourceAction:
        """Return the required ECR repository action."""
        repository_name = f"{service_name}-{environment}"
        try:
            self.ecr_client.describe_repositories(repositoryNames=[repository_name])
            return ResourceAction(
                resource_type=ResourceType.REGISTRY,
                action_type=ActionType.NOOP,
                resource_name=repository_name,
                description="ECR repository exists",
            )
        except ClientError as error:
            if error.response["Error"]["Code"] != "RepositoryNotFoundException":
                raise
            return ResourceAction(
                resource_type=ResourceType.REGISTRY,
                action_type=ActionType.CREATE,
                resource_name=repository_name,
                description=f"Create ECR repository {repository_name}",
            )

    def _plan_secrets(
        self, service_name: str, secrets: dict[str, str]
    ) -> list[ResourceAction]:
        """Return the required secret actions for the service."""
        actions: list[ResourceAction] = []
        for env_var in secrets:
            secret_name = self.get_secret_name(service_name, env_var)
            try:
                self.secrets_client.describe_secret(SecretId=secret_name)
                action_type = ActionType.UPDATE
                description = f"Update secret {secret_name}"
            except ClientError as error:
                if error.response["Error"]["Code"] != "ResourceNotFoundException":
                    raise
                action_type = ActionType.CREATE
                description = f"Create secret {secret_name}"
            actions.append(
                ResourceAction(
                    resource_type=ResourceType.SECRET,
                    action_type=action_type,
                    resource_name=secret_name,
                    description=description,
                )
            )
        return actions

    def deploy_service(
        self,
        service_name: str,
        environment: str,
        image_tag: str,
        port: int = 8000,
        env_vars: dict[str, str] | None = None,
        secrets: dict[str, str] | None = None,
        timeout: int = 300,
    ) -> DeploymentResult:
        """Deploy or update the service."""
        start_time = time.time()
        full_service_name = self.get_service_key(service_name, environment)

        try:
            secret_arns = self._create_or_update_secrets(
                full_service_name, secrets or {}
            )

            # image_tag is the ECR reference returned by prepare_registry
            service_arn = self._create_or_update_service(
                full_service_name,
                image_tag,
                port,
                env_vars or {},
                secret_arns,
            )

            # Wait for service to be ready
            service_url = self._wait_for_service_ready(service_arn, timeout)

            # Set SUPERVAIZER_PUBLIC_URL
            if service_url:
                self._set_public_url(service_arn, service_url)

            # Verify health
            health_status = (
                "healthy"
                if service_url and self.verify_health(service_url)
                else "unhealthy"
            )

            deployment_time = time.time() - start_time

            return DeploymentResult(
                success=True,
                service_url=service_url,
                service_id=service_arn,
                status="running",
                health_status=health_status,
                deployment_time=deployment_time,
            )

        except Exception as e:
            log.error(f"Deployment failed: {e}")
            return DeploymentResult(
                success=False,
                error_message=str(e),
                error_details={"exception_type": type(e).__name__},
            )

    def destroy_service(
        self,
        service_name: str,
        environment: str,
        keep_secrets: bool = False,
    ) -> DeploymentResult:
        """Destroy the service and cleanup resources."""
        full_service_name = self.get_service_key(service_name, environment)
        service_arn = f"arn:aws:apprunner:{self.region}:{self._get_account_id()}:service/{full_service_name}"

        try:
            # Delete service
            self.apprunner_client.delete_service(ServiceArn=service_arn)
            log.info(f"Deleted App Runner service: {full_service_name}")

            # Delete ECR repository
            repo_name = f"{service_name}-{environment}"
            try:
                self.ecr_client.delete_repository(
                    repositoryName=repo_name,
                    force=True,  # Delete even if images exist
                )
                log.info(f"Deleted ECR repository: {repo_name}")
            except ClientError as e:
                if e.response["Error"]["Code"] != "RepositoryNotFoundException":
                    log.warning(f"Failed to delete ECR repository: {e}")

            # Delete secrets if requested
            if not keep_secrets:
                self._delete_secrets(full_service_name)

            return DeploymentResult(
                success=True,
                status="deleted",
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ResourceNotFoundException":
                log.warning(f"Service {full_service_name} not found")
                return DeploymentResult(
                    success=True,
                    status="not_found",
                )
            else:
                log.error(f"Failed to destroy service: {e}")
                return DeploymentResult(
                    success=False,
                    error_message=str(e),
                )

    def get_service_status(
        self,
        service_name: str,
        environment: str,
    ) -> DeploymentResult:
        """Get current service status and health."""
        full_service_name = self.get_service_key(service_name, environment)
        service_arn = f"arn:aws:apprunner:{self.region}:{self._get_account_id()}:service/{full_service_name}"

        try:
            response = self.apprunner_client.describe_service(ServiceArn=service_arn)
            service = response["Service"]

            # Check health
            health_status = "unknown"
            if service["ServiceUrl"]:
                health_status = (
                    "healthy"
                    if self.verify_health(service["ServiceUrl"])
                    else "unhealthy"
                )

            return DeploymentResult(
                success=True,
                service_url=service["ServiceUrl"],
                service_id=service_arn,
                status=service["Status"],
                health_status=health_status,
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ResourceNotFoundException":
                return DeploymentResult(
                    success=False,
                    status="not_found",
                    error_message="Service not found",
                )
            else:
                return DeploymentResult(
                    success=False,
                    error_message=str(e),
                )

    def verify_health(self, service_url: str, timeout: int = 60) -> bool:
        """Verify service health by checking the health endpoint."""
        return self.verify_health_enhanced(service_url, timeout=timeout)

    def check_prerequisites(self) -> list[str]:
        """Check prerequisites and return list of missing requirements."""
        errors = []

        # Check AWS CLI
        try:
            result = subprocess.run(
                ["aws", "--version"], capture_output=True, text=True, check=True
            )
            log.debug(f"AWS CLI version: {result.stdout}")
        except (subprocess.CalledProcessError, FileNotFoundError):
            errors.append("AWS CLI not found or not working")

        # Check AWS credentials
        try:
            sts_client = boto3.client("sts")
            sts_client.get_caller_identity()
        except NoCredentialsError:
            errors.append("AWS credentials not found")
        except Exception as e:
            errors.append(f"AWS credentials check failed: {e}")

        # This is a simplified check - in practice you'd want to test actual permissions
        try:
            self._get_account_id()
        except Exception as e:
            errors.append(f"Failed to get AWS account ID: {e}")

        return errors

    def _get_account_id(self) -> str:
        """Get AWS account ID."""
        sts_client = boto3.client("sts")
        response = sts_client.get_caller_identity()
        return response["Account"]

    def _ensure_ecr_repository(self, repo_name: str) -> None:
        """Ensure ECR repository exists."""
        try:
            self.ecr_client.describe_repositories(repositoryNames=[repo_name])
            log.info(f"ECR repository {repo_name} exists")
        except ClientError as e:
            if e.response["Error"]["Code"] == "RepositoryNotFoundException":
                # Create repository
                self.ecr_client.create_repository(
                    repositoryName=repo_name,
                    imageTagMutability="MUTABLE",
                    imageScanningConfiguration={"scanOnPush": True},
                )
                log.info(f"Created ECR repository: {repo_name}")
            else:
                raise

    def _create_or_update_secrets(
        self, service_key: str, secrets: dict[str, str]
    ) -> dict[str, str]:
        """Create or update secrets and return their ARNs by variable name."""
        arns = {}
        for env_var, secret_value in secrets.items():
            secret_name = self.get_secret_name(service_key, env_var)
            try:
                response = self.secrets_client.update_secret(
                    SecretId=secret_name, SecretString=secret_value
                )
                log.info(f"Updated secret {secret_name}")
            except ClientError as e:
                if e.response["Error"]["Code"] != "ResourceNotFoundException":
                    raise
                response = self.secrets_client.create_secret(
                    Name=secret_name,
                    SecretString=secret_value,
                    Description="Secret for Supervaizer deployment",
                )
                log.info(f"Created secret {secret_name}")
            arns[env_var] = response["ARN"]
        return arns

    def _create_or_update_service(
        self,
        service_name: str,
        image_tag: str,
        port: int,
        env_vars: dict[str, str],
        secret_arns: dict[str, str],
    ) -> str:
        """Create or update App Runner service."""
        account_id = self._get_account_id()
        service_arn = (
            f"arn:aws:apprunner:{self.region}:{account_id}:service/{service_name}"
        )

        # Service configuration
        service_config = {
            "ServiceName": service_name,
            "SourceConfiguration": {
                "ImageRepository": {
                    "ImageIdentifier": image_tag,
                    "ImageConfiguration": {
                        "Port": str(port),
                        "RuntimeEnvironmentVariables": env_vars,
                        "RuntimeEnvironmentSecrets": secret_arns,
                    },
                    "ImageRepositoryType": "ECR",
                },
                "AutoDeploymentsEnabled": False,
            },
            "InstanceConfiguration": {
                "Cpu": "0.25 vCPU",
                "Memory": "0.5 GB",
            },
            "HealthCheckConfiguration": {
                "Protocol": "HTTP",
                "Path": "/.well-known/health",
                "Interval": 10,
                "Timeout": 5,
                "HealthyThreshold": 1,
                "UnhealthyThreshold": 5,
            },
        }

        try:
            # Try to update existing service
            response = self.apprunner_client.update_service(
                ServiceArn=service_arn,
                SourceConfiguration=service_config["SourceConfiguration"],
                InstanceConfiguration=service_config["InstanceConfiguration"],
                HealthCheckConfiguration=service_config["HealthCheckConfiguration"],
            )
            log.info(f"Updated App Runner service: {service_name}")
            return service_arn

        except ClientError as e:
            if e.response["Error"]["Code"] == "ResourceNotFoundException":
                # Create new service
                response = self.apprunner_client.create_service(**service_config)
                log.info(f"Created App Runner service: {service_name}")
                return response["Service"]["ServiceArn"]
            else:
                raise

    def prepare_registry(self, image_tag: str) -> str:
        """Ensure the ECR repository exists and return the image reference."""
        repository, tag = split_image_tag(image_tag)
        self._ensure_ecr_repository(repository)
        host = f"{self._get_account_id()}.dkr.ecr.{self.region}.amazonaws.com"
        return f"{host}/{repository}:{tag}"

    def registry_auth(self) -> dict[str, str]:
        """Short-lived ECR push credentials."""
        response = self.ecr_client.get_authorization_token()
        token = response["authorizationData"][0]["authorizationToken"]
        username, _, password = base64.b64decode(token).decode().partition(":")
        return {"username": username, "password": password}

    def _wait_for_service_ready(self, service_arn: str, timeout: int) -> str | None:
        """Wait for service to be ready and return URL."""
        start_time = time.time()

        while time.time() - start_time < timeout:
            try:
                response = self.apprunner_client.describe_service(
                    ServiceArn=service_arn
                )
                service = response["Service"]
            except Exception as e:
                log.debug(f"Waiting for service to be ready: {e}")
            else:
                if service["Status"] == "RUNNING" and service["ServiceUrl"]:
                    log.info(f"Service ready at: {service['ServiceUrl']}")
                    return service["ServiceUrl"]
                elif service["Status"] in [
                    "CREATE_FAILED",
                    "UPDATE_FAILED",
                    "DELETE_FAILED",
                ]:
                    raise RuntimeError(
                        f"Service failed with status: {service['Status']}"
                    )

            time.sleep(10)

        raise TimeoutError(f"Service did not become ready within {timeout} seconds")

    def _set_public_url(self, service_arn: str, public_url: str) -> None:
        """Set SUPERVAIZER_PUBLIC_URL environment variable."""
        try:
            # Get current service configuration
            response = self.apprunner_client.describe_service(ServiceArn=service_arn)
            service = response["Service"]

            env_vars = {
                **service["SourceConfiguration"]["ImageRepository"][
                    "ImageConfiguration"
                ].get("RuntimeEnvironmentVariables", {}),
                "SUPERVAIZER_PUBLIC_URL": public_url,
            }

            # Update service
            self.apprunner_client.update_service(
                ServiceArn=service_arn,
                SourceConfiguration={
                    **service["SourceConfiguration"],
                    "ImageRepository": {
                        **service["SourceConfiguration"]["ImageRepository"],
                        "ImageConfiguration": {
                            **service["SourceConfiguration"]["ImageRepository"][
                                "ImageConfiguration"
                            ],
                            "RuntimeEnvironmentVariables": env_vars,
                        },
                    },
                },
            )

            log.info(f"Set SUPERVAIZER_PUBLIC_URL to {public_url}")

        except Exception as e:
            log.error(f"Failed to set SUPERVAIZER_PUBLIC_URL: {e}")

    def _delete_secrets(self, service_name: str) -> None:
        """Delete secrets associated with the service."""
        for env_var in SECRET_ENV_VARS:
            secret_name = self.get_secret_name(service_name, env_var)
            try:
                self.secrets_client.delete_secret(
                    SecretId=secret_name, ForceDeleteWithoutRecovery=True
                )
                log.info(f"Deleted secret {secret_name}")
            except ClientError as e:
                if e.response["Error"]["Code"] != "ResourceNotFoundException":
                    log.warning(f"Failed to delete secret {secret_name}: {e}")
