# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""
Tests for deployment CLI Phase 1 functionality.
"""

import json
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from docker.errors import DockerException
from pytest_mock import MockerFixture

from supervaizer.deploy.cli import plan as plan_deployment
from supervaizer.deploy.commands.down import deploy_down
from supervaizer.deploy.commands.plan import plan_deployment as create_plan
from supervaizer.deploy.docker import DockerManager, ensure_docker_running
from supervaizer.deploy.drivers.base import DeploymentPlan
from supervaizer.deploy.state import (
    DeploymentState,
    StateManager,
)
from supervaizer.deploy.utils import create_deployment_directory, get_git_sha


def test_deployment_state_round_trip_preserves_aware_timestamps(tmp_path: Path) -> None:
    created = datetime(2026, 1, 2, 3, 4, tzinfo=timezone(timedelta(hours=2)))
    state = DeploymentState(
        service_name="test-service",
        platform="cloud-run",
        environment="dev",
        region="us-central1",
        image_tag="test:latest",
        created_at=created,
    )
    manager = StateManager(tmp_path / ".deployment")
    before_save = datetime.now(UTC)

    manager.save_state(state)
    after_save = datetime.now(UTC)
    loaded = manager.load_state()

    assert loaded is not None
    assert loaded.created_at.isoformat() == created.isoformat()
    assert loaded.updated_at.tzinfo == UTC
    assert before_save <= loaded.updated_at <= after_save


@pytest.mark.parametrize("has_existing_flags", [False, True])
def test_deployment_state_migration_preserves_existing_provider_metadata(
    tmp_path: Path, has_existing_flags: bool
) -> None:
    manager = StateManager(tmp_path / ".deployment")
    original: dict[str, object] = {"version": 1, "service_name": "service"}
    if has_existing_flags:
        original.update({
            "api_key_generated": True,
            "rsa_key_generated": True,
            "provider_data": {"resource_id": "resource-1"},
        })
    snapshot = original.copy()

    migrated = manager.migrate_state(original)

    assert original == snapshot
    assert migrated["version"] == 2
    assert migrated["api_key_generated"] is has_existing_flags
    assert migrated["rsa_key_generated"] is has_existing_flags
    assert migrated["provider_data"] == (
        {"resource_id": "resource-1"} if has_existing_flags else {}
    )


def test_deployment_state_migration_handles_version_boundaries(tmp_path: Path) -> None:
    manager = StateManager(tmp_path / ".deployment")
    versionless = {"service_name": "service"}
    current = {"version": 2, "service_name": "service"}

    migrated = manager.migrate_state(versionless)

    assert migrated == {
        "service_name": "service",
        "version": 2,
        "api_key_generated": False,
        "rsa_key_generated": False,
        "provider_data": {},
    }
    assert manager.migrate_state(current) == current
    with pytest.raises(ValueError, match="Unsupported state version: 3"):
        manager.migrate_state({"version": 3})


class TestDockerManager:
    """Test Docker manager functionality."""

    def test_docker_manager_init(self, mocker: MockerFixture) -> None:
        """Test Docker manager initialization."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        assert manager.client == mock_client
        mock_client.ping.assert_called_once()

    def test_docker_manager_init_failure(self, mocker: MockerFixture) -> None:
        """Test Docker manager initialization failure."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.side_effect = DockerException("Docker not running")
        mock_docker_client.from_env.return_value = mock_client

        with pytest.raises(RuntimeError, match="Docker is not running"):
            DockerManager()

    def test_generate_dockerfile(self, mocker: MockerFixture) -> None:
        """Test Dockerfile generation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "Dockerfile"

            mocker.patch("docker.DockerClient")
            manager = DockerManager()
            manager.generate_dockerfile(output_path)

            assert output_path.exists()
            content = output_path.read_text()
            assert "FROM ghcr.io/astral-sh/uv:python3.12-bookworm" in content
            assert "EXPOSE 8000" in content
            assert 'ENTRYPOINT ["/entrypoint.sh"]' in content
            # Verify template placeholders are replaced with actual values
            assert "COPY . ." in content  # source directory
            # Verify no template placeholders remain
            assert "{{" not in content
            assert "}}" not in content

    def test_generate_dockerfile_custom_params(self, mocker: MockerFixture) -> None:
        """Test Dockerfile generation with custom parameters."""
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "Dockerfile"

            mocker.patch("docker.DockerClient")
            manager = DockerManager()
            manager.generate_dockerfile(
                output_path,
                python_version="3.11",
                app_port=9000,
                controller_file="my_controller.py",
            )

            assert output_path.exists()
            content = output_path.read_text()
            assert "FROM ghcr.io/astral-sh/uv:python3.11-bookworm" in content
            assert "EXPOSE 9000" in content
            # assert "COPY ./ ././" in content  # source directory - Removed as source_dir is not supported
            assert "COPY my_controller.py ./" in content  # controller file
            # Verify no template placeholders remain
            assert "{{" not in content
            assert "}}" not in content

    def test_generate_dockerignore(self, mocker: MockerFixture) -> None:
        """Test .dockerignore generation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / ".dockerignore"

            mocker.patch("docker.DockerClient")
            manager = DockerManager()
            manager.generate_dockerignore(output_path)

            assert output_path.exists()
            content = output_path.read_text()
            assert "__pycache__/" in content
            assert ".deployment/" in content

    def test_generate_docker_compose(self, mocker: MockerFixture) -> None:
        """Test docker-compose.yml generation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "docker-compose.yml"

            mocker.patch("docker.DockerClient")
            manager = DockerManager()
            manager.generate_docker_compose(
                {"SUPERVAIZER_ENVIRONMENT": "dev", "SUPERVAIZER_API_KEY": "k"},
                output_path,
            )

            assert output_path.exists()
            content = output_path.read_text()
            assert "ports:" in content
            assert "127.0.0.1:8000:8000" in content
            # Verify template placeholders are replaced with actual values
            assert "supervaizer-dev:" in content  # service name
            assert '"SUPERVAIZER_ENVIRONMENT=dev"' in content  # environment
            assert '"SUPERVAIZER_API_KEY=k"' in content  # api key
            # Verify no template placeholders remain
            assert "{{" not in content
            assert "}}" not in content


class TestStateManager:
    """Test state manager functionality."""

    def test_state_manager_init(self) -> None:
        """Test state manager initialization."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            assert manager.deployment_dir == deployment_dir
            assert manager.state_file == deployment_dir / "state.json"
            assert deployment_dir.exists()
            assert (deployment_dir / "logs").exists()

    def test_deployment_state_model(self) -> None:
        """Test deployment state model."""
        state = DeploymentState(
            service_name="test-service",
            platform="cloud-run",
            environment="dev",
            region="us-central1",
            project_id=None,
            image_tag="test:latest",
            image_digest=None,
            service_url=None,
            revision=None,
            status="unknown",
            health_status="unknown",
            port=8000,
            api_key_generated=False,
            rsa_key_generated=False,
        )

        assert state.service_name == "test-service"
        assert state.platform == "cloud-run"
        assert state.environment == "dev"
        assert state.region == "us-central1"
        assert state.image_tag == "test:latest"
        assert state.port == 8000
        assert state.status == "unknown"

    def test_save_and_load_state(self) -> None:
        """Test saving and loading deployment state."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            # Create initial state
            state = DeploymentState(
                version=1,
                service_name="test-service",
                platform="cloud-run",
                environment="dev",
                region="us-central1",
                image_tag="test:latest",
                project_id="p1",
                image_digest="imgdigest",
            )

            # Save state
            manager.save_state(state)
            assert manager.state_file.exists()

            # Load state
            loaded_state = manager.load_state()
            assert loaded_state is not None
            assert loaded_state.service_name == "test-service"
            assert loaded_state.platform == "cloud-run"

    def test_update_state(self) -> None:
        """Test updating deployment state."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            # Create initial state
            manager.update_state(
                service_name="test-service",
                platform="cloud-run",
                environment="dev",
                region="us-central1",
                image_tag="test:latest",
            )

            # Update state
            updated_state = manager.update_state(
                service_url="https://test.example.com", status="deployed"
            )

            assert updated_state.service_url == "https://test.example.com"
            assert updated_state.status == "deployed"
            assert updated_state.service_name == "test-service"  # Should be preserved

    def test_validate_state(self) -> None:
        """Test state validation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            # Valid state
            valid_state = DeploymentState(
                service_name="test-service",
                platform="cloud-run",
                environment="dev",
                region="us-central1",
                image_tag="test:latest",
            )
            assert manager.validate_state(valid_state) is True

            # Invalid platform
            invalid_state = DeploymentState(
                service_name="test-service",
                platform="invalid-platform",
                environment="dev",
                region="us-central1",
                image_tag="test:latest",
            )
            assert manager.validate_state(invalid_state) is False

    def test_get_service_key(self) -> None:
        """Test service key generation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            key = manager.get_service_key("test-service", "dev")
            assert key == "test-service-dev"

    def test_delete_state(self) -> None:
        """Test state deletion."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            # Create and save state
            state = DeploymentState(
                service_name="test-service",
                platform="cloud-run",
                environment="dev",
                region="us-central1",
                image_tag="test:latest",
            )
            manager.save_state(state)
            assert manager.state_file.exists()

            # Delete state
            manager.delete_state()
            assert not manager.state_file.exists()


class TestUtilityFunctions:
    """Test utility functions."""

    def test_ensure_docker_running(self, mocker: MockerFixture) -> None:
        """Test Docker running check."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True
        mock_docker_client.from_env.return_value = mock_client

        assert ensure_docker_running() is True

    def test_ensure_docker_not_running(self, mocker: MockerFixture) -> None:
        """Test Docker not running check."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.side_effect = DockerException("Docker not running")
        mock_docker_client.from_env.return_value = mock_client

        assert ensure_docker_running() is False

    def test_get_git_sha(self, mocker: MockerFixture) -> None:
        """Test git SHA retrieval."""
        mock_run = mocker.patch("subprocess.run")
        mock_run.return_value.stdout = "abc123def456\n"
        mock_run.return_value.returncode = 0

        sha = get_git_sha()

        assert sha == "abc123de"
        mock_run.assert_called_once_with(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )

    def test_get_git_sha_fallback(self, mocker: MockerFixture) -> None:
        """Test git SHA fallback to latest."""
        mock_run = mocker.patch("subprocess.run")
        mock_run.side_effect = subprocess.CalledProcessError(1, "git")

        sha = get_git_sha()
        assert sha == "latest"


class TestDeploymentDirectory:
    """Test deployment directory creation."""

    def test_create_deployment_directory(self) -> None:
        """Test deployment directory creation."""
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)

            deployment_dir = create_deployment_directory(project_root)

            assert deployment_dir == project_root / ".deployment"
            assert deployment_dir.exists()
            assert (deployment_dir / "logs").exists()

            # Check .gitignore
            gitignore_path = project_root / ".gitignore"
            assert gitignore_path.exists()
            assert ".deployment/" in gitignore_path.read_text()

    def test_create_deployment_directory_existing_gitignore(self) -> None:
        """Test deployment directory creation with existing .gitignore."""
        with tempfile.TemporaryDirectory() as temp_dir:
            project_root = Path(temp_dir)

            # Create existing .gitignore
            gitignore_path = project_root / ".gitignore"
            original_content = "*.pyc\n__pycache__/\n"
            gitignore_path.write_text(original_content)

            deployment_dir = create_deployment_directory(project_root)
            create_deployment_directory(project_root)

            gitignore_content = gitignore_path.read_text()
            assert {child.name for child in deployment_dir.iterdir()} == {"logs"}
            assert gitignore_content.startswith(original_content)
            assert gitignore_content.splitlines().count(".deployment/") == 1


class TestDockerManagerAdvanced:
    """Test advanced Docker manager functionality."""

    def test_build_image_success(self, mocker: MockerFixture) -> None:
        """Test successful Docker image building."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True

        # Mock the low-level API build method
        mock_client.api.build.return_value = [
            {"stream": "Step 1/5 : FROM python:3.12-slim"},
            {"aux": {"ID": "sha256:abc123def456"}},
        ]

        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        result = manager.build_image(
            "test:latest", Path("/tmp"), Path("/tmp/Dockerfile")
        )

        assert result == "sha256:abc123def456"
        mock_client.api.build.assert_called_once()

    def test_build_image_failure(self, mocker: MockerFixture) -> None:
        """Test Docker image building failure."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True

        # Mock the low-level API build method to return an error
        mock_client.api.build.return_value = [
            {"stream": "Step 1/5 : FROM python:3.12-slim"},
            {"error": "Build failed"},
        ]

        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        with pytest.raises(RuntimeError, match="Docker build failed"):
            manager.build_image("test:latest", Path("/tmp"), Path("/tmp/Dockerfile"))

    def test_tag_image_success(self, mocker: MockerFixture) -> None:
        """Test successful Docker image tagging."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_image = mocker.Mock()
        mock_client.ping.return_value = True
        mock_client.images.get.return_value = mock_image
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        manager.tag_image("source:latest", "target:v1.0")

        mock_client.images.get.assert_called_once_with("source:latest")
        mock_image.tag.assert_called_once_with("target:v1.0")

    def test_tag_image_failure(self, mocker: MockerFixture) -> None:
        """Test Docker image tagging failure."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True
        mock_client.images.get.side_effect = DockerException("Image not found")
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        with pytest.raises(RuntimeError, match="Failed to tag image"):
            manager.tag_image("source:latest", "target:v1.0")

    def test_push_image_success(self, mocker: MockerFixture) -> None:
        """Test successful Docker image push."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True
        mock_client.images.push.return_value = [{"status": "Pushed"}]
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        # push_image returns None on success, not True
        assert manager.push_image("test:latest") is None

    def test_push_image_failure(self, mocker: MockerFixture) -> None:
        """Test Docker image push failure."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True
        mock_client.images.push.side_effect = DockerException("Push failed")
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        # push_image raises RuntimeError on failure
        with pytest.raises(RuntimeError, match="Failed to push image"):
            manager.push_image("test:latest")

    def test_push_image_auth_failure(self, mocker: MockerFixture) -> None:
        """Test Docker image push with auth failure."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True
        mock_client.images.push.return_value = [{"error": "authentication required"}]
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        # push_image raises RuntimeError on auth failure
        with pytest.raises(RuntimeError, match="Push failed"):
            manager.push_image("test:latest")

    def test_get_image_digest_success(self, mocker: MockerFixture) -> None:
        """Test successful image digest retrieval."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_image = mocker.Mock()
        mock_image.attrs = {"RepoDigests": ["test@sha256:abc123def456"]}
        mock_client.ping.return_value = True
        mock_client.images.get.return_value = mock_image
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        digest = manager.get_image_digest("test:latest")

        # The actual implementation returns the full digest string, not just the hash part
        assert digest == "test@sha256:abc123def456"
        mock_client.images.get.assert_called_once_with("test:latest")

    def test_get_image_digest_no_digest(self, mocker: MockerFixture) -> None:
        """Test image digest retrieval when no digest exists."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_image = mocker.Mock()
        mock_image.attrs = {"RepoDigests": []}
        mock_client.ping.return_value = True
        mock_client.images.get.return_value = mock_image
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        # This will raise IndexError with current implementation
        # The implementation was corrected to return None if RepoDigests is empty or missing.
        digest = manager.get_image_digest("test:latest")
        assert digest is None

    def test_get_image_digest_failure(self, mocker: MockerFixture) -> None:
        """Test image digest retrieval failure."""
        mock_docker_client = mocker.patch("docker.DockerClient")
        mock_client = mocker.Mock()
        mock_client.ping.return_value = True
        mock_client.images.get.side_effect = DockerException("Image not found")
        mock_docker_client.from_env.return_value = mock_client

        manager = DockerManager()
        digest = manager.get_image_digest("test:latest")

        assert digest is None


class TestDeployCommands:
    """Test deployment command functions."""

    def test_plan_deployment_command(self, mocker: MockerFixture) -> None:
        """Test plan deployment command."""

        # Mock console.print to capture output
        mock_print = mocker.patch("supervaizer.deploy.commands.plan.console.print")

        plan_deployment(
            platform="cloud-run",
            name="test-service",
            env="dev",
            region="us-central1",
            project_id="test-project",
        )

        # Verify console output
        assert mock_print.call_count >= 3
        calls = [call[0][0] for call in mock_print.call_args_list]
        assert any("Planning deployment to cloud-run" in call for call in calls)
        assert any("Environment: dev" in call for call in calls)
        assert any("Service name: test-service" in call for call in calls)

    def test_deploy_down_command(
        self,
        mocker: MockerFixture,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test deploy down command."""

        monkeypatch.chdir(tmp_path)
        (tmp_path / ".deployment").mkdir()

        # Mock the driver factory to return a mock driver
        mock_driver = mocker.Mock()
        mock_driver.check_prerequisites.return_value = []
        mock_driver.destroy_service.return_value = mocker.Mock(success=True)
        mocker.patch(
            "supervaizer.deploy.commands.down.create_driver", return_value=mock_driver
        )

        # Mock the StateManager
        mock_state_manager = mocker.Mock(spec=StateManager)
        mock_state_manager.load_state.return_value = mocker.Mock()
        mock_state_file = mocker.Mock()
        mock_state_file.exists.return_value = True
        mock_state_manager.state_file = mock_state_file
        mocker.patch(
            "supervaizer.deploy.commands.down.StateManager",
            return_value=mock_state_manager,
        )

        # Mock shutil.rmtree to avoid actual file system operations
        mock_rmtree = mocker.patch("shutil.rmtree")

        # Call the command with `yes=True` to bypass interactive confirmation
        deploy_down(
            platform="do-app-platform",
            name="test-service",
            env="prod",
            yes=True,
        )

        # Assert that the core destruction and cleanup methods were called
        mock_driver.destroy_service.assert_called_once_with(
            "test-service", "prod", keep_secrets=False
        )
        mock_state_manager.delete_state.assert_called_once()
        mock_rmtree.assert_called_once()


class TestStateManagerAdvanced:
    """Test advanced state manager functionality."""

    def test_migrate_state_v1_to_v2(self, mocker: MockerFixture) -> None:
        """Test state migration from v1 to v2."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            # Create v1 state file
            v1_state = {
                "version": 1,
                "service_name": "test-service",
                "platform": "cloud-run",
                "environment": "dev",
                "region": "us-central1",
                "image_tag": "test:latest",
            }
            manager.state_file.write_text(json.dumps(v1_state))

            # Load and migrate
            state = manager.load_state()
            assert state is not None
            assert state.service_name == "test-service"
            assert state.platform == "cloud-run"
            assert state.version == 2  # Should be migrated to v2

    def test_migrate_state_unknown_version(self, mocker: MockerFixture) -> None:
        """Test state migration with unknown version."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            # Create unknown version state file
            unknown_state = {
                "version": 999,
                "service_name": "test-service",
                "platform": "cloud-run",
                "environment": "dev",
                "region": "us-central1",
                "image_tag": "test:latest",
            }
            manager.state_file.write_text(json.dumps(unknown_state))

            # Should raise error for unknown version
            with pytest.raises(ValueError, match="Unsupported state version"):
                manager.load_state()

    def test_validate_state_invalid_platform(self) -> None:
        """Test state validation with invalid platform."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            invalid_state = DeploymentState(
                service_name="test-service",
                platform="invalid-platform",
                environment="dev",
                region="us-central1",
                image_tag="test:latest",
            )

            assert manager.validate_state(invalid_state) is False

    def test_validate_state_invalid_environment(self) -> None:
        """Test state validation with invalid environment."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            invalid_state = DeploymentState(
                service_name="test-service",
                platform="cloud-run",
                environment="invalid-env",
                region="us-central1",
                image_tag="test:latest",
            )

            assert manager.validate_state(invalid_state) is False

    def test_validate_state_valid_state(self) -> None:
        """Test state validation with valid state."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            valid_state = DeploymentState(
                service_name="test-service",
                platform="cloud-run",
                environment="dev",
                region="us-central1",
                image_tag="test:latest",
            )

            assert manager.validate_state(valid_state) is True

    def test_get_service_key_edge_cases(self) -> None:
        """Test service key generation with edge cases."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)

            # Test with special characters
            key1 = manager.get_service_key("test-service-123", "dev")
            assert key1 == "test-service-123-dev"

            # Test with empty environment
            key2 = manager.get_service_key("test-service", "")
            assert key2 == "test-service-"

    @pytest.mark.parametrize(
        ("contents", "expected_cause"),
        [
            ("{ invalid json }", "Expecting property name"),
            (
                json.dumps({
                    "version": 2,
                    "created_at": "not-an-iso-timestamp",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                }),
                "Invalid isoformat string",
            ),
            (
                json.dumps({
                    "version": 2,
                    "created_at": None,
                    "updated_at": "2026-01-01T00:00:00+00:00",
                }),
                "argument must be str",
            ),
        ],
    )
    def test_state_file_corruption(
        self, mocker: MockerFixture, contents: str, expected_cause: str
    ) -> None:
        """Test handling of corrupted state file."""
        with tempfile.TemporaryDirectory() as temp_dir:
            deployment_dir = Path(temp_dir) / ".deployment"
            manager = StateManager(deployment_dir)
            log_error = mocker.patch("supervaizer.deploy.state.log.error")

            manager.state_file.write_text(contents)

            state = manager.load_state()

            assert state is None
            log_error.assert_called_once()
            diagnostic = log_error.call_args.args[0]
            assert isinstance(diagnostic, str)
            assert "Failed to load or validate deployment state" in diagnostic
            assert expected_cause in diagnostic


def test_plan_passes_deployment_configuration_to_driver(mocker: MockerFixture) -> None:
    mocker.patch(
        "supervaizer.deploy.commands.up.get_container_env",
        return_value={"PORT": "8000"},
    )
    mocker.patch(
        "supervaizer.deploy.commands.plan.get_git_sha", return_value="abc12345"
    )
    driver = mocker.Mock()
    driver.check_prerequisites.return_value = []
    driver.plan_deployment.return_value = DeploymentPlan(
        platform="cloud-run",
        service_name="service",
        environment="prod",
        region="europe-west1",
        target_image="service-prod:abc12345",
    )
    factory = mocker.patch(
        "supervaizer.deploy.commands.plan.create_driver", return_value=driver
    )

    create_plan("cloud-run", "service", "prod", "europe-west1", "project-1")

    factory.assert_called_once_with("cloud-run", "europe-west1", "project-1")
    driver.plan_deployment.assert_called_once_with(
        service_name="service",
        environment="prod",
        image_tag="service-prod:abc12345",
        port=8000,
        env_vars={"PORT": "8000"},
        secrets={
            "SUPERVAIZER_API_KEY": "placeholder",
            "SUPERVAIZER_PRIVATE_KEY": "placeholder",
        },
    )
