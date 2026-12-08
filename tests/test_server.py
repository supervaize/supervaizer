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

import asyncio
import base64
import json
import os
import time
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from fastapi import status
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from rich import inspect

import supervaizer.server as server_module
from supervaizer import Account, Server
from supervaizer.__version__ import VERSION
from supervaizer.agent import Agent
from supervaizer.common import ApiSuccess
from supervaizer.contracts import WorkspaceAuthorizationSettings
from supervaizer.job import Job
from supervaizer.lifecycle import EntityStatus
from supervaizer.server_utils import ErrorType, create_error_response
from supervaizer.workspace_authorization import WORKSPACE_AUTHORIZATION_HEADER

insp = inspect


def _enable_workspace_authorization_eddsa(
    server: Server,
) -> ed25519.Ed25519PrivateKey:
    key = ed25519.Ed25519PrivateKey.generate()
    public_key_pem = (
        key
        .public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    server.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.example.test",
        public_key_pem=public_key_pem,
        leeway_seconds=0,
    )
    server.agents[0].server_agent_id = "studio-agent-1"
    return key


def _workspace_authorization_eddsa_token(
    server: Server,
    key: ed25519.Ed25519PrivateKey,
    *,
    agent_slug: str,
    scopes: list[str],
    workspace_id: str = "workspace-1",
) -> str:
    agent = next(agent for agent in server.agents if agent.slug == agent_slug)
    now = int(time.time())
    claims = {
        "iss": "https://studio.example.test",
        "aud": f"supervaizer-server:{server.server_id}",
        "sub": "workspace-agent-grant:grant-1",
        "grant_id": "grant-1",
        "workspace_id": workspace_id,
        "agent_id": agent.server_agent_id or agent.id,
        "agent_slug": agent.slug,
        "server_id": server.server_id,
        "scopes": scopes,
        "agent_workspace_ref": "agent-workspace-1",
        "iat": now,
        "exp": now + 300,
        "jti": "token-1",
    }
    return _sign_eddsa_jwt(key, {"alg": "EdDSA", "typ": "JWT"}, claims)


def _a2a_workspace_headers(
    server: Server,
    key: ed25519.Ed25519PrivateKey,
    *,
    agent_slug: str,
    scopes: list[str],
) -> dict[str, str]:
    token = _workspace_authorization_eddsa_token(
        server,
        key,
        agent_slug=agent_slug,
        scopes=scopes,
    )
    return {
        "X-API-Key": server.api_key or "",
        WORKSPACE_AUTHORIZATION_HEADER: f"Bearer {token}",
    }


def _sign_eddsa_jwt(
    key: ed25519.Ed25519PrivateKey,
    header: dict[str, object],
    claims: dict[str, object],
) -> str:
    encoded_header = _base64url_json(header)
    encoded_claims = _base64url_json(claims)
    signing_input = f"{encoded_header}.{encoded_claims}".encode("ascii")
    signature = key.sign(signing_input)
    return f"{encoded_header}.{encoded_claims}.{_base64url(signature)}"


def _base64url_json(value: dict[str, object]) -> str:
    return _base64url(json.dumps(value, separators=(",", ":")).encode("utf-8"))


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


@pytest.fixture
def no_response_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fixture to disable response validation."""

    async def mocked_serialize_response(*args, **kwargs):
        """Accept any args/kwargs and just return the first arg (the response_content)."""
        return args[0] if args else kwargs.get("response_content")

    monkeypatch.setattr("fastapi.routing.serialize_response", mocked_serialize_response)


def test_server_scheme_validator(
    server_fixture: Server, agent_fixture: Agent, account_fixture: Any
) -> None:
    with pytest.raises(ValueError):
        Server(
            agents=[agent_fixture],
            scheme="http://",
            host="localhost",
            port=8001,
            environment="test",
            debug=True,
            account=account_fixture,
        )


def test_server_host_validator(agent_fixture: Agent, account_fixture: Any) -> None:
    with pytest.raises(ValueError):
        Server(
            agents=[agent_fixture],
            scheme="http",
            host="http://localhost",
            port=8001,
            environment="test",
            debug=True,
            account=account_fixture,
        )


def test_server(server_fixture: Server) -> None:
    assert isinstance(server_fixture, Server)
    assert server_fixture.host == "localhost"
    assert server_fixture.port == 8001
    assert server_fixture.url in [
        "http://host.docker.internal:8001",
        "http://localhost:8001",
    ]
    assert server_fixture.environment == "test"
    assert server_fixture.debug
    assert len(server_fixture.agents) == 1


def test_server_registration_handshake_rejects_key_mismatch(
    server_fixture: Server,
) -> None:
    result = ApiSuccess(
        message="POST Event SERVER_REGISTER sent",
        detail={
            "object": {
                "supervaizer_handshake": {
                    "server_id": "server-1",
                    "controller_api_key_match": False,
                    "stored_controller_api_key_fingerprint": "stored-key",
                    "reason": "stored_controller_api_key_mismatch",
                }
            }
        },
    )

    with pytest.raises(RuntimeError, match="Studio registration handshake failed"):
        server_fixture._validate_registration_handshake(result)


def test_server_registration_handshake_accepts_key_match(
    server_fixture: Server,
) -> None:
    result = ApiSuccess(
        message="POST Event SERVER_REGISTER sent",
        detail={
            "object": {
                "supervaizer_handshake": {
                    "server_id": "server-1",
                    "controller_api_key_match": True,
                }
            }
        },
    )

    server_fixture._validate_registration_handshake(result)


def test_studio_a2a_requires_workspace_authorization(server_fixture: Server) -> None:
    with pytest.raises(
        RuntimeError,
        match="Studio-registered Supervaizer v2 A2A requires workspace authorization",
    ):
        server_fixture._validate_studio_a2a_workspace_authorization()


@pytest.fixture
def production_studio_account(monkeypatch: pytest.MonkeyPatch) -> Account:
    monkeypatch.delenv("SUPERVAIZER_LOCAL_MODE", raising=False)
    for suffix in ("REQUIRED", "ISSUER", "AUDIENCE", "PUBLIC_KEY", "JWKS_URL"):
        monkeypatch.delenv(f"SUPERVAIZER_WORKSPACE_AUTH_{suffix}", raising=False)
    return Account(
        api_url="https://app.supervaize.com/",
        api_key="test-key",
        workspace_id="test-Team_2",
    )


def test_production_studio_a2a_defaults(
    production_studio_account: Account,
) -> None:
    server = Server(agents=[], supervisor_account=production_studio_account)

    server._validate_studio_a2a_workspace_authorization()
    assert server.workspace_authorization.enabled is True
    assert server.workspace_authorization.issuer == "https://studio.supervaize.com"
    assert server.workspace_authorization.jwks_url == (
        "https://app.supervaize.com/w/test-Team_2/api/v1/workspace-agent-grants/jwks/"
    )


@pytest.mark.parametrize("mode", ["local", "no-a2a", "other-api", "disabled"])
def test_production_studio_defaults_only_apply_to_connected_a2a(
    production_studio_account: Account, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    if mode == "local":
        monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    if mode == "other-api":
        production_studio_account.api_url = "https://app.supervaize.comX/"
    if mode == "disabled":
        monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_REQUIRED", "false")

    server = Server(
        agents=[],
        supervisor_account=production_studio_account,
        a2a_endpoints=mode != "no-a2a",
    )

    assert server.workspace_authorization.enabled is False
    assert server.workspace_authorization.issuer is None
    assert server.workspace_authorization.jwks_url is None


def test_production_studio_keeps_explicit_verifier_settings(
    production_studio_account: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "SUPERVAIZER_WORKSPACE_AUTH_ISSUER", "https://issuer.example.test"
    )
    monkeypatch.setenv(
        "SUPERVAIZER_WORKSPACE_AUTH_JWKS_URL", "https://keys.example.test/jwks"
    )

    server = Server(agents=[], supervisor_account=production_studio_account)

    assert server.workspace_authorization.enabled is True
    assert server.workspace_authorization.issuer == "https://issuer.example.test"
    assert server.workspace_authorization.jwks_url == "https://keys.example.test/jwks"


@pytest.mark.parametrize(
    ("setting", "value", "missing"),
    [
        ("ISSUER", "https://issuer.example.test", "no public_key_pem or jwks_url"),
        ("PUBLIC_KEY", "test public key", "issuer is not configured"),
        ("JWKS_URL", "https://keys.example.test/jwks", "issuer is not configured"),
    ],
)
def test_production_studio_rejects_partial_verification_settings(
    production_studio_account: Account,
    monkeypatch: pytest.MonkeyPatch,
    setting: str,
    value: str,
    missing: str,
) -> None:
    monkeypatch.setenv(f"SUPERVAIZER_WORKSPACE_AUTH_{setting}", value)

    with pytest.raises(ValueError, match=missing):
        Server(agents=[], supervisor_account=production_studio_account)


def test_production_studio_rejects_invalid_workspace_slug(
    production_studio_account: Account,
) -> None:
    production_studio_account.workspace_id = "../other"

    with pytest.raises(
        ValueError,
        match="^SUPERVAIZE_WORKSPACE_ID must be a valid Studio workspace slug$",
    ):
        Server(agents=[], supervisor_account=production_studio_account)


def test_studio_a2a_accepts_enabled_workspace_authorization(
    server_fixture: Server,
) -> None:
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.supervaize.com",
        jwks_url="https://studio.supervaize.com/jwks",
    )

    server_fixture._validate_studio_a2a_workspace_authorization()


def test_local_a2a_can_start_without_workspace_authorization(
    server_fixture: Server,
) -> None:
    server_fixture.supervisor_account = None

    server_fixture._validate_studio_a2a_workspace_authorization()


def test_server_registration_handshake_sets_workspace_authorization_audience(
    server_fixture: Server,
) -> None:
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.supervaize.com",
        jwks_url="https://studio.supervaize.com/jwks",
    )
    result = ApiSuccess(
        message="POST Event SERVER_REGISTER sent",
        detail={
            "object": {
                "supervaizer_handshake": {
                    "server_id": "remote-server-1",
                    "controller_api_key_match": True,
                    "workspace_authorization": {
                        "audience": "supervaizer-server:studio-server-1",
                        "studio_server_id": "studio-server-1",
                        "agents": [
                            {
                                "id": "studio-agent-1",
                                "slug": server_fixture.agents[0].slug,
                            }
                        ],
                    },
                }
            }
        },
    )

    server_fixture._validate_registration_handshake(result)

    assert (
        server_fixture.workspace_authorization.audience
        == "supervaizer-server:studio-server-1"
    )
    assert server_fixture.agents[0].server_agent_id == "studio-agent-1"


def test_server_registration_handshake_requires_workspace_authorization_agent_binding(
    server_fixture: Server,
) -> None:
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.supervaize.com",
        jwks_url="https://studio.supervaize.com/jwks",
    )
    result = ApiSuccess(
        message="POST Event SERVER_REGISTER sent",
        detail={
            "object": {
                "supervaizer_handshake": {
                    "server_id": "remote-server-1",
                    "controller_api_key_match": True,
                    "workspace_authorization": {
                        "audience": "supervaizer-server:studio-server-1",
                        "studio_server_id": "studio-server-1",
                        "agents": [],
                    },
                }
            }
        },
    )

    with pytest.raises(RuntimeError, match="did not return Studio agent id"):
        server_fixture._validate_registration_handshake(result)


def test_server_registration_handshake_requires_workspace_authorization_audience(
    server_fixture: Server,
) -> None:
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True,
        issuer="https://studio.supervaize.com",
        jwks_url="https://studio.supervaize.com/jwks",
    )
    result = ApiSuccess(
        message="POST Event SERVER_REGISTER sent",
        detail={
            "object": {
                "supervaizer_handshake": {
                    "server_id": "remote-server-1",
                    "controller_api_key_match": True,
                }
            }
        },
    )

    with pytest.raises(RuntimeError, match="workspace_authorization is missing"):
        server_fixture._validate_registration_handshake(result)


def test_server_registration_handshake_rejects_missing_handshake(
    server_fixture: Server,
) -> None:
    result = ApiSuccess(
        message="POST Event SERVER_REGISTER sent",
        detail={"object": {}},
    )

    with pytest.raises(RuntimeError, match="did not include supervaizer_handshake"):
        server_fixture._validate_registration_handshake(result)


def test_server_generated_api_key_is_exported_for_reload(
    agent_fixture: Agent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SUPERVAIZER_API_KEY", raising=False)
    monkeypatch.setenv("SUPERVAIZER_DISABLE_HELLO_WORLD", "true")
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "false")

    server = Server(
        agents=[agent_fixture],
        supervisor_account=None,
        host="localhost",
        port=8001,
        environment="test",
    )

    assert server.api_key
    assert os.environ["SUPERVAIZER_API_KEY"] == server.api_key


@pytest.mark.asyncio
async def test_server_lifespan_cancels_scheduled_step_task(
    agent_fixture: Agent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "false")
    created_task_names: list[str | None] = []
    waited_tasks: list[set[object]] = []
    waited_timeouts: list[float | None] = []

    class FakeScheduledStepTask:
        def __init__(self) -> None:
            self.cancelled = False
            self.awaited = False

        def cancel(self) -> None:
            self.cancelled = True

        def __await__(self) -> Any:
            async def _cancelled() -> None:
                self.awaited = True
                raise asyncio.CancelledError

            return _cancelled().__await__()

    scheduled_step_task = FakeScheduledStepTask()

    def fake_create_task(
        coro: object, *, name: str | None = None, **_kwargs: Any
    ) -> FakeScheduledStepTask:
        if hasattr(coro, "close"):
            coro.close()
        created_task_names.append(name)
        return scheduled_step_task

    async def fake_wait(
        tasks: set[object], *, timeout: float | None = None
    ) -> tuple[set[object], set[object]]:
        waited_tasks.append(set(tasks))
        waited_timeouts.append(timeout)
        return set(tasks), set()

    monkeypatch.setattr(
        Server.__init__.__globals__["asyncio"],
        "create_task",
        fake_create_task,
    )
    monkeypatch.setattr(
        Server.__init__.__globals__["asyncio"],
        "wait",
        fake_wait,
    )

    server = Server(
        agents=[agent_fixture],
        supervisor_account=None,
        admin_interface=False,
        host="localhost",
        port=8001,
        environment="test",
        api_key="test-key",
    )

    async with server.app.router.lifespan_context(server.app):
        assert created_task_names == ["supervaizer-scheduled-step-loop"]
        assert scheduled_step_task.cancelled is False

    assert scheduled_step_task.cancelled is True
    assert scheduled_step_task.awaited is True
    assert waited_tasks == [{scheduled_step_task}]
    assert waited_timeouts == [server_module.SCHEDULED_STEP_SHUTDOWN_TIMEOUT_SECONDS]


@pytest.mark.asyncio
async def test_server_lifespan_leaves_shutdown_after_scheduler_timeout(
    agent_fixture: Agent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "false")

    class PendingScheduledStepTask:
        def __init__(self) -> None:
            self.cancelled = False
            self.awaited = False

        def cancel(self) -> None:
            self.cancelled = True

        def __await__(self) -> Any:
            async def _unexpected() -> None:
                self.awaited = True
                raise AssertionError("pending scheduler task should not be awaited")

            return _unexpected().__await__()

    pending_task = PendingScheduledStepTask()

    def fake_create_task(
        coro: object, *, name: str | None = None, **_kwargs: Any
    ) -> PendingScheduledStepTask:
        if hasattr(coro, "close"):
            coro.close()
        return pending_task

    async def fake_wait(
        tasks: set[object], *, timeout: float | None = None
    ) -> tuple[set[object], set[object]]:
        assert timeout == server_module.SCHEDULED_STEP_SHUTDOWN_TIMEOUT_SECONDS
        return set(), set(tasks)

    monkeypatch.setattr(
        Server.__init__.__globals__["asyncio"],
        "create_task",
        fake_create_task,
    )
    monkeypatch.setattr(
        Server.__init__.__globals__["asyncio"],
        "wait",
        fake_wait,
    )

    server = Server(
        agents=[agent_fixture],
        supervisor_account=None,
        admin_interface=False,
        host="localhost",
        port=8001,
        environment="test",
        api_key="test-key",
    )

    async with server.app.router.lifespan_context(server.app):
        assert pending_task.cancelled is False

    assert pending_task.cancelled is True
    assert pending_task.awaited is False


def test_server_decrypt(server_fixture: Server) -> None:
    unencrypted_parameters = str({"KEY": "VALUE"})
    encrypted_parameters = server_fixture.encrypt(unencrypted_parameters)
    assert encrypted_parameters is not None
    assert isinstance(encrypted_parameters, str)
    assert len(encrypted_parameters) > len(unencrypted_parameters)

    decrypted_parameters = server_fixture.decrypt(encrypted_parameters)
    assert decrypted_parameters == unencrypted_parameters


def test_get_job_status_endpoint(
    server_fixture: Server, job_fixture: Job, mocker: Any
) -> None:
    """Test the get_job_status endpoint"""
    client = TestClient(server_fixture.app)

    # Test success case
    mock_jobs = mocker.patch("supervaizer.routes.Jobs")
    mock_jobs_instance = mocker.MagicMock()
    mock_jobs_instance.get_job.return_value = job_fixture
    mock_jobs.return_value = mock_jobs_instance

    # Use the API key from the server fixture
    headers = {"X-API-Key": server_fixture.api_key or ""}
    response = client.get(f"/api/supervaizer/jobs/{job_fixture.id}", headers=headers)
    assert response.status_code == 200
    assert response.json()["job_id"] == job_fixture.id

    # Test unauthorized access (missing API key)
    response = client.get("/api/supervaizer/jobs/test-job-id")
    assert response.status_code == 401
    assert "API key" in response.json()["detail"]

    # Test job not found case with valid API key
    mock_jobs_instance.get_job.return_value = None
    response = client.get("/api/supervaizer/jobs/non-existent-job-id", headers=headers)
    assert response.status_code == 404
    assert "detail" in response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exception,status_filter,expected_error_type,expected_status",
    [
        (None, None, None, 200),  # Success case, no filter
        (None, EntityStatus.COMPLETED, None, 200),  # Success case with filter
        (
            ValueError("Test error"),
            None,
            ErrorType.INVALID_REQUEST,
            status.HTTP_400_BAD_REQUEST,
        ),
        (
            Exception("Test error"),
            None,
            ErrorType.INTERNAL_ERROR,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        ),
    ],
)
async def test_get_all_jobs_endpoint(
    server_fixture: Server,
    agent_fixture: Agent,
    job_fixture: Job,
    mocker: Any,
    monkeypatch: pytest.MonkeyPatch,
    no_response_validation: Any,
    exception: Exception | None,
    status_filter: EntityStatus | None,
    expected_error_type: ErrorType | None,
    expected_status: int | None,
) -> None:
    """Test the GET /supervaizer/jobs endpoint for listing all jobs."""
    if not exception:
        monkeypatch.undo()

    if exception:
        # Mock Jobs() to raise an exception when its attribute is accessed
        mock_jobs_class = mocker.patch("supervaizer.routes.Jobs")
        mock_jobs_instance = mocker.MagicMock()
        # Use a property to raise the exception on access
        type(mock_jobs_instance).jobs_by_agent = mocker.PropertyMock(
            side_effect=exception
        )
        mock_jobs_class.return_value = mock_jobs_instance
    else:
        # For non-exception cases, mock the Jobs registry to return jobs
        mock_jobs = mocker.patch("supervaizer.routes.Jobs")
        mock_jobs_instance = mocker.MagicMock()
        mock_jobs.return_value = mock_jobs_instance
        # If filtering, update the job's status to match
        if status_filter:
            job_fixture.status = status_filter
        # The endpoint iterates over jobs_by_agent, so we mock that attribute
        mock_jobs_instance.jobs_by_agent = {
            agent_fixture.name: {job_fixture.id: job_fixture}
        }

    # Add API key headers
    client = TestClient(server_fixture.app)
    headers = {"X-API-Key": server_fixture.api_key}

    # Create test URL and add status filter if provided
    url = "/api/supervaizer/jobs"
    if status_filter:
        url += f"?status={status_filter.value}"

    # Make the API call for all test cases
    response = client.get(url, headers=headers)

    # Assert expected status code
    assert response.status_code == expected_status

    if not exception:
        # For success cases, check the response body and unauthorized access
        response_data = response.json()
        assert agent_fixture.name in response_data
        assert len(response_data[agent_fixture.name]) > 0
        assert response_data[agent_fixture.name][0]["job_id"] == job_fixture.id

        # Verify unauthorized access
        unauth_response = client.get(url)
        assert unauth_response.status_code == 401
        assert "API key" in unauth_response.json()["detail"]


def test_utils_routes(server_fixture: Server) -> None:
    """Test the utils routes"""
    client = TestClient(server_fixture.app)
    headers = {"X-API-Key": server_fixture.api_key or ""}

    # Test get_public_key endpoint — all /api routes require API key
    response = client.get("/api/supervaizer/utils/public_key", headers=headers)
    assert response.status_code == 200
    assert "BEGIN PUBLIC KEY" in response.text

    # Test encrypt endpoint
    response = client.post(
        "/api/supervaizer/utils/encrypt", headers=headers, json="test_string"
    )
    assert response.status_code == 200
    encrypted = response.json()
    assert isinstance(encrypted, str)
    # Optional verification if needed
    decrypted = server_fixture.decrypt(encrypted)
    assert decrypted == "test_string"


def test_error_response() -> None:
    """Test error response creation"""
    error = create_error_response(
        ErrorType.INTERNAL_ERROR,
        "Test error",
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
    assert isinstance(error, JSONResponse)
    assert error.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR


def test_server_registration_info(server_fixture: Server) -> None:
    """Test the Server.registration_info property."""
    registration_info = server_fixture.registration_info

    # Verify the structure of registration_info
    assert isinstance(registration_info, dict)

    # Check for required keys
    assert "url" in registration_info
    assert "uri" in registration_info
    assert "api_version" in registration_info
    assert registration_info["controller_version"] == VERSION
    assert "environment" in registration_info
    assert "public_key" in registration_info
    assert "api_key" in registration_info
    assert "docs" in registration_info
    assert "agents" in registration_info
    assert "url" in registration_info
    assert "server_id" in registration_info
    assert registration_info["controller_contract_version"] == "1.1"
    assert registration_info["api_base_path"] == "/api"
    assert registration_info["endpoints"]["GET_JOB_STATUS"].startswith(
        "/api/supervaizer/"
    )
    assert "POST_AGENT_JOB_START" not in registration_info["endpoints"]

    # Check values match the fixture
    assert registration_info.pop("public_key").startswith("-----BEGIN PUBLIC KEY")
    assert len(registration_info.pop("agents")) == 1
    url = registration_info.pop("url")
    assert url in [
        "http://host.docker.internal:8001",
        "http://localhost:8001",
    ]
    assert registration_info.pop("docs") == {
        "swagger": f"{url}/docs",
        "redoc": f"{url}/redoc",
        "openapi": f"{url}/openapi.json",
    }
    # Remove server_id from registration_info
    server_id = registration_info.pop("server_id")
    assert server_id == os.getenv("SUPERVAIZER_SERVER_ID")
    assert registration_info == {
        "uri": "server:E2-AC-ED-22-BF-B2",
        "api_version": "v1",
        "controller_version": VERSION,
        "controller_contract_version": "1.1",
        "api_base_path": "/api",
        "endpoints": registration_info["endpoints"],
        "environment": "test",
        "api_key": "test-api-key",
    }


class TestServerLocalMode:
    """Tests for SUPERVAIZER_LOCAL_MODE behavior in Server.__init__."""

    def test_local_mode_injects_hello_world_agent(self, agent_fixture: Agent) -> None:
        """When SUPERVAIZER_LOCAL_MODE=true, Hello World agent is prepended."""
        os.environ["SUPERVAIZER_LOCAL_MODE"] = "true"
        try:
            server = Server(
                agents=[agent_fixture],
                host="localhost",
                port=8002,
                environment="test",
                api_key="test-key",
            )
            assert len(server.agents) == 2
            assert server.agents[0].name == "Hello World AI Agent"
            assert server.agents[1].name == agent_fixture.name
            assert server.agents[0].registration is not None
        finally:
            del os.environ["SUPERVAIZER_LOCAL_MODE"]

    def test_local_mode_registers_hello_world_v2_handlers(self) -> None:
        """The built-in Hello World agent works through the v2 A2A surface/action path."""
        os.environ["SUPERVAIZER_LOCAL_MODE"] = "true"
        try:
            server = Server(
                agents=[],
                host="localhost",
                port=8002,
                environment="test",
                api_key="test-key",
            )
            agent_slug = server.agents[0].slug
            client = TestClient(server.app)
            key = _enable_workspace_authorization_eddsa(server)

            card_response = client.get(f"/.well-known/agents/{agent_slug}_agent.json")
            assert card_response.status_code == 200
            assert (
                card_response.json()["supervaizer"]["a2a"]["controller_url"] == "/a2a"
            )
            capabilities = card_response.json()["supervaizer"]["capabilities"]
            assert "case.step.awaiting" in capabilities["surfaces"]
            assert "mission.agent.resource.hello_messages" in capabilities["surfaces"]
            action_ids = [action["id"] for action in capabilities["actions"]]
            assert "job.sync" in action_ids
            assert "step.awaiting.submit" in action_ids
            assert "resource.hello_messages.list" in action_ids

            surface_response = client.post(
                "/a2a",
                headers=_a2a_workspace_headers(
                    server,
                    key,
                    agent_slug=agent_slug,
                    scopes=["supervaizer/surface.load", "job.start"],
                ),
                json={
                    "jsonrpc": "2.0",
                    "id": "surface-1",
                    "method": "supervaizer/surface.load",
                    "params": {
                        "request_id": "surface-1",
                        "actor": {"user_id": "user-1"},
                        "workspace": {"id": "workspace-1"},
                        "mission_id": "mission-1",
                        "agent_slug": agent_slug,
                        "surface": "job.start",
                        "input": {},
                        "draft_session_id": "draft-1",
                    },
                },
            )
            assert surface_response.status_code == 200
            assert (
                surface_response.json()["result"]["document"]["submit"]["action"]
                == "job.start"
            )

            action_response = client.post(
                "/a2a",
                headers=_a2a_workspace_headers(
                    server,
                    key,
                    agent_slug=agent_slug,
                    scopes=["supervaizer/action.invoke", "job.start.preview"],
                ),
                json={
                    "jsonrpc": "2.0",
                    "id": "action-1",
                    "method": "supervaizer/action.invoke",
                    "params": {
                        "request_id": "action-1",
                        "actor": {"user_id": "user-1"},
                        "workspace": {"id": "workspace-1"},
                        "mission_id": "mission-1",
                        "agent_slug": agent_slug,
                        "surface": "job.start",
                        "action": "job.start.preview",
                        "input": {"count": 0},
                    },
                },
            )
            assert action_response.status_code == 200
            assert (
                action_response.json()["result"]["effects"][0]["type"]
                == "job.start.previewed"
            )

            resource_response = client.post(
                "/a2a",
                headers=_a2a_workspace_headers(
                    server,
                    key,
                    agent_slug=agent_slug,
                    scopes=[
                        "supervaizer/action.invoke",
                        "resource.hello_messages.list",
                    ],
                ),
                json={
                    "jsonrpc": "2.0",
                    "id": "resource-1",
                    "method": "supervaizer/action.invoke",
                    "params": {
                        "request_id": "resource-1",
                        "actor": {"user_id": "user-1"},
                        "workspace": {"id": "workspace-1"},
                        "mission_id": "mission-1",
                        "agent_slug": agent_slug,
                        "surface": "mission.agent.resource.hello_messages",
                        "action": "resource.hello_messages.list",
                        "input": {},
                    },
                },
            )
            assert resource_response.status_code == 200
            resource_result = resource_response.json()["result"]
            assert resource_result["effects"][0]["type"] == "resource.listed"
            assert resource_result["effects"][0]["resource"] == "hello_messages"

            start_response = client.post(
                "/a2a",
                headers=_a2a_workspace_headers(
                    server,
                    key,
                    agent_slug=agent_slug,
                    scopes=["supervaizer/action.invoke", "job.start"],
                ),
                json={
                    "jsonrpc": "2.0",
                    "id": "start-1",
                    "method": "supervaizer/action.invoke",
                    "params": {
                        "request_id": "start-1",
                        "actor": {"user_id": "user-1"},
                        "workspace": {"id": "workspace-1"},
                        "mission_id": "mission-1",
                        "agent_slug": agent_slug,
                        "surface": "job.start",
                        "action": "job.start",
                        "input": {"count": 1, "enable_human_review": True},
                        "job_id": "job-1",
                    },
                },
            )
            assert start_response.status_code == 200
            start_result = start_response.json()["result"]
            assert start_result["effects"][0]["status"] == "awaiting"
            step = start_result["job_state"]["cases"][0]["steps"][0]
            assert step["status"] == "awaiting"
            assert step["awaiting"]["surface"] == "case.step.awaiting"

            awaiting_surface_response = client.post(
                "/a2a",
                headers=_a2a_workspace_headers(
                    server,
                    key,
                    agent_slug=agent_slug,
                    scopes=["supervaizer/surface.load", "case.step.awaiting"],
                ),
                json={
                    "jsonrpc": "2.0",
                    "id": "awaiting-surface-1",
                    "method": "supervaizer/surface.load",
                    "params": {
                        "request_id": "awaiting-surface-1",
                        "actor": {"user_id": "user-1"},
                        "workspace": {"id": "workspace-1"},
                        "mission_id": "mission-1",
                        "agent_slug": agent_slug,
                        "surface": "case.step.awaiting",
                        "input": {},
                        "job_id": "job-1",
                        "case_id": "hello-review-1",
                        "step_id": "human-review",
                    },
                },
            )
            assert awaiting_surface_response.status_code == 200
            assert (
                awaiting_surface_response.json()["result"]["document"]["submit"][
                    "action"
                ]
                == "step.awaiting.submit"
            )

            submit_response = client.post(
                "/a2a",
                headers=_a2a_workspace_headers(
                    server,
                    key,
                    agent_slug=agent_slug,
                    scopes=["supervaizer/action.invoke", "step.awaiting.submit"],
                ),
                json={
                    "jsonrpc": "2.0",
                    "id": "submit-1",
                    "method": "supervaizer/action.invoke",
                    "params": {
                        "request_id": "submit-1",
                        "actor": {"user_id": "user-1"},
                        "workspace": {"id": "workspace-1"},
                        "mission_id": "mission-1",
                        "agent_slug": agent_slug,
                        "surface": "case.step.awaiting",
                        "action": "step.awaiting.submit",
                        "input": {"response_data": {"approved": True}},
                        "job_id": "job-1",
                        "case_id": "hello-review-1",
                        "step_id": "human-review",
                    },
                },
            )
            assert submit_response.status_code == 200
            submit_result = submit_response.json()["result"]
            assert submit_result["effects"][0]["type"] == "step.awaiting.submitted"
            assert submit_result["job_state"]["job"]["status"] == "completed"
        finally:
            del os.environ["SUPERVAIZER_LOCAL_MODE"]

    def test_local_mode_skips_hello_world_when_disabled(
        self, agent_fixture: Agent
    ) -> None:
        """When SUPERVAIZER_DISABLE_HELLO_WORLD=true, Hello World is not injected."""
        os.environ["SUPERVAIZER_LOCAL_MODE"] = "true"
        os.environ["SUPERVAIZER_DISABLE_HELLO_WORLD"] = "true"
        try:
            server = Server(
                agents=[agent_fixture],
                host="localhost",
                port=8002,
                environment="test",
                api_key="test-key",
            )
            assert len(server.agents) == 1
            assert server.agents[0].name == agent_fixture.name
        finally:
            del os.environ["SUPERVAIZER_LOCAL_MODE"]
            del os.environ["SUPERVAIZER_DISABLE_HELLO_WORLD"]

    def test_local_mode_skips_duplicate_hello_world(self) -> None:
        """If user already has an agent with Hello World slug, skip injection."""
        from supervaizer.examples.local_server import get_default_local_agent

        os.environ["SUPERVAIZER_LOCAL_MODE"] = "true"
        try:
            hw_agent = get_default_local_agent()
            server = Server(
                agents=[hw_agent],
                host="localhost",
                port=8002,
                environment="test",
                api_key="test-key",
            )
            assert len(server.agents) == 1
        finally:
            del os.environ["SUPERVAIZER_LOCAL_MODE"]

    def test_local_mode_forces_supervisor_account_none(
        self, agent_fixture: Agent, account_fixture: Any
    ) -> None:
        """When local mode is on, supervisor_account is forced to None."""
        os.environ["SUPERVAIZER_LOCAL_MODE"] = "true"
        try:
            server = Server(
                agents=[agent_fixture],
                supervisor_account=account_fixture,
                host="localhost",
                port=8002,
                environment="test",
                api_key="test-key",
            )
            assert server.supervisor_account is None
        finally:
            del os.environ["SUPERVAIZER_LOCAL_MODE"]

    def test_local_mode_defaults_api_key_to_local_dev(
        self, agent_fixture: Agent
    ) -> None:
        """In local mode without SUPERVAIZER_API_KEY env var, default to 'local-dev'."""
        os.environ["SUPERVAIZER_LOCAL_MODE"] = "true"
        old_key = os.environ.pop("SUPERVAIZER_API_KEY", None)
        try:
            server = Server(
                agents=[agent_fixture],
                host="localhost",
                port=8002,
                environment="test",
            )
            assert server.api_key == "local-dev"
        finally:
            del os.environ["SUPERVAIZER_LOCAL_MODE"]
            if old_key is not None:
                os.environ["SUPERVAIZER_API_KEY"] = old_key

    def test_local_mode_deploys_agent_routes(self, agent_fixture: Agent) -> None:
        """In local mode, agent routes are deployed even without supervisor_account."""
        os.environ["SUPERVAIZER_LOCAL_MODE"] = "true"
        try:
            server = Server(
                agents=[agent_fixture],
                host="localhost",
                port=8002,
                environment="test",
                api_key="test-key",
            )
            client = TestClient(server.app)
            response = client.get(f"/api/supervaizer{agent_fixture.path}/")
            assert response.status_code != 404
        finally:
            del os.environ["SUPERVAIZER_LOCAL_MODE"]

    def test_local_mode_empty_server_still_starts(self) -> None:
        """Local mode with Hello World disabled and no agents starts an empty server."""
        os.environ["SUPERVAIZER_LOCAL_MODE"] = "true"
        os.environ["SUPERVAIZER_DISABLE_HELLO_WORLD"] = "true"
        try:
            server = Server(
                agents=[],
                host="localhost",
                port=8002,
                environment="test",
                api_key="test-key",
            )
            assert len(server.agents) == 0
            client = TestClient(server.app)
            response = client.get("/manage/")
            assert response.status_code != 404
        finally:
            del os.environ["SUPERVAIZER_LOCAL_MODE"]
            del os.environ["SUPERVAIZER_DISABLE_HELLO_WORLD"]

    def test_non_local_mode_unchanged(self, agent_fixture: Agent) -> None:
        """Without local mode, Server behaves as before (no Hello World injection)."""
        os.environ.pop("SUPERVAIZER_LOCAL_MODE", None)
        server = Server(
            agents=[agent_fixture],
            host="localhost",
            port=8002,
            environment="test",
            api_key="test-key",
        )
        assert len(server.agents) == 1
        assert server.agents[0].name == agent_fixture.name
