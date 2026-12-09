# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

import supervaizer.server as server_module
from supervaizer import Server, scheduled_steps, server_config, server_info
from supervaizer.account import Account
from supervaizer.common import ApiSuccess
from supervaizer.contracts import WorkspaceAuthorizationSettings
from supervaizer.server_registration import build_server_registration_info
from supervaizer.studio_handshake import validate_registration_handshake


@pytest.fixture
def clean_workspace_auth_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for suffix in (
        "REQUIRED",
        "ISSUER",
        "PUBLIC_KEY",
        "JWKS_URL",
        "AUDIENCE",
        "LEEWAY_SECONDS",
    ):
        monkeypatch.delenv(f"SUPERVAIZER_WORKSPACE_AUTH_{suffix}", raising=False)


def test_production_workspace_defaults_to_studio_authorization(
    clean_workspace_auth_environment: None,
) -> None:
    account = Account(
        workspace_id="team_1", api_key="test", api_url="https://app.supervaize.com/"
    )

    settings = server_config._resolve_workspace_authorization_settings(
        None, studio_account=account
    )

    assert settings.enabled is True
    assert settings.issuer == "https://studio.supervaize.com"
    assert (
        settings.jwks_url
        == "https://app.supervaize.com/w/team_1/api/v1/workspace-agent-grants/jwks/"
    )


@pytest.mark.parametrize("workspace_id", ["bad/slug", "bad.slug", "bad slug"])
def test_production_workspace_rejects_invalid_slug(
    clean_workspace_auth_environment: None, workspace_id: str
) -> None:
    account = Account(
        workspace_id=workspace_id, api_key="test", api_url="https://app.supervaize.com"
    )

    with pytest.raises(
        ValueError,
        match="SUPERVAIZE_WORKSPACE_ID must be a valid Studio workspace slug",
    ):
        server_config._resolve_workspace_authorization_settings(
            None, studio_account=account
        )


def test_nonproduction_workspace_does_not_enable_studio_defaults(
    clean_workspace_auth_environment: None,
) -> None:
    account = Account(
        workspace_id="team_1", api_key="test", api_url="https://other.example"
    )

    settings = server_config._resolve_workspace_authorization_settings(
        None, studio_account=account
    )

    assert settings.enabled is False
    assert settings.issuer is None
    assert settings.jwks_url is None


@pytest.mark.parametrize("suffix", ["ISSUER", "PUBLIC_KEY", "JWKS_URL"])
def test_explicit_trust_settings_do_not_receive_studio_defaults(
    clean_workspace_auth_environment: None,
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
) -> None:
    monkeypatch.setenv(f"SUPERVAIZER_WORKSPACE_AUTH_{suffix}", "configured-value")
    account = Account(
        workspace_id="team_1", api_key="test", api_url="https://app.supervaize.com"
    )

    settings = server_config._resolve_workspace_authorization_settings(
        None, studio_account=account
    )

    assert settings.issuer == ("configured-value" if suffix == "ISSUER" else None)
    assert settings.jwks_url == ("configured-value" if suffix == "JWKS_URL" else None)


def test_production_workspace_accepts_uppercase_slug(
    clean_workspace_auth_environment: None,
) -> None:
    account = Account(
        workspace_id="Team_1", api_key="test", api_url="https://app.supervaize.com"
    )

    settings = server_config._resolve_workspace_authorization_settings(
        None, studio_account=account
    )

    assert (
        settings.jwks_url
        == "https://app.supervaize.com/w/Team_1/api/v1/workspace-agent-grants/jwks/"
    )


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "  TrUe  "])
def test_workspace_authorization_accepts_enabled_environment_values(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_REQUIRED", value)

    settings = server_config._resolve_workspace_authorization_settings(None)

    assert settings.enabled is True


def test_server_key_generation_preserves_identity_during_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SUPERVAIZER_PRIVATE_KEY", raising=False)

    generated = server_config._get_or_create_private_key()
    reloaded = server_config._get_or_create_private_key()

    assert generated.key_size == 2048
    assert (
        reloaded.public_key().public_numbers()
        == generated.public_key().public_numbers()
    )


def test_server_uses_configured_private_key(monkeypatch: pytest.MonkeyPatch) -> None:
    supplied = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = supplied.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    monkeypatch.setenv("SUPERVAIZER_PRIVATE_KEY", pem.decode("utf-8"))

    loaded = server_config._get_or_create_private_key()

    assert (
        loaded.public_key().public_numbers() == supplied.public_key().public_numbers()
    )


def test_server_module_reexports_scheduled_step_helpers() -> None:
    assert (
        server_module._execute_scheduled_method
        is scheduled_steps._execute_scheduled_method
    )
    assert (
        server_module._run_scheduled_step_loop
        is scheduled_steps._run_scheduled_step_loop
    )


def test_server_module_reexports_config_helpers() -> None:
    assert server_module._env_bool is server_config._env_bool
    assert (
        server_module._controller_key_fingerprint
        is server_config._controller_key_fingerprint
    )


def test_server_module_reexports_server_info_helpers() -> None:
    assert server_module.ServerInfo is server_info.ServerInfo
    assert (
        server_module.get_server_info_from_storage
        is server_info.get_server_info_from_storage
    )
    assert (
        server_module.get_server_info_from_live is server_info.get_server_info_from_live
    )


def test_execute_scheduled_method_calls_dotted_function() -> None:
    result = scheduled_steps._execute_scheduled_method(
        "tests.test_server_refactor_modules._scheduled_step_target",
        {"value": "ok"},
    )

    assert result == "scheduled-ok"


def test_resolve_workspace_authorization_settings_reads_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_REQUIRED", "yes")
    monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_ISSUER", "https://studio.test")
    monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_AUDIENCE", "server-audience")
    monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_JWKS_URL", "https://jwks.test")
    monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_LEEWAY_SECONDS", "9")

    settings = server_config._resolve_workspace_authorization_settings(None)

    assert settings.enabled is True
    assert settings.issuer == "https://studio.test"
    assert settings.audience == "server-audience"
    assert settings.jwks_url == "https://jwks.test"
    assert settings.leeway_seconds == 9


@pytest.mark.parametrize(
    ("environment", "expected_environment"),
    [("module-test", "module-test"), (None, "development")],
)
def test_get_server_info_from_live_uses_server_start_time(
    server_fixture: Server,
    monkeypatch: pytest.MonkeyPatch,
    environment: str | None,
    expected_environment: str,
) -> None:
    if environment is None:
        monkeypatch.delenv("SUPERVAIZER_ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("SUPERVAIZER_ENVIRONMENT", environment)
    object.__setattr__(server_fixture, "_start_time", 123.0)

    info = server_info.get_server_info_from_live(server_fixture)

    assert info.start_time == 123.0
    assert info.port == server_fixture.port
    assert info.port > 0
    assert info.environment == expected_environment
    assert info.agents == [
        {
            "name": server_fixture.agents[0].name,
            "description": server_fixture.agents[0].description,
            "version": server_fixture.agents[0].version,
            "api_path": server_fixture.agents[0].path,
            "slug": server_fixture.agents[0].slug,
            "instructions_path": server_fixture.agents[0].instructions_path,
        }
    ]


def test_server_info_storage_round_trip(
    server_fixture: Server,
    storage_manager: Any,
) -> None:
    storage_manager.reset_storage()

    server_info.save_server_info_to_storage(server_fixture)
    stored_info = server_info.get_server_info_from_storage()

    assert stored_info is not None
    assert stored_info.id == server_info.SERVER_INFO_ID
    assert stored_info.host == server_fixture.host


def test_live_server_info_defaults_missing_host_and_port() -> None:
    info = server_info.get_server_info_from_live(SimpleNamespace())

    assert info.host == "N/A"
    assert info.port == 0
    assert info.agents == []


def test_registration_builder_matches_server_property(server_fixture: Server) -> None:
    assert (
        build_server_registration_info(server_fixture)
        == server_fixture.registration_info
    )


def test_validate_registration_handshake_function_accepts_key_match(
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

    validate_registration_handshake(server_fixture, result)


def _scheduled_step_target(value: str) -> str:
    return f"scheduled-{value}"


@pytest.mark.parametrize("detail", [None, {}, {"object": None}, {"object": "invalid"}])
def test_registration_handshake_rejects_missing_response_object(
    server_fixture: Server, detail: dict[str, Any] | None
) -> None:
    result = ApiSuccess(message="registered", detail=detail)

    with pytest.raises(
        RuntimeError, match="response did not include a response object"
    ):
        validate_registration_handshake(server_fixture, result)


@pytest.mark.parametrize(
    ("configured", "kept"),
    [("studio-server-1", True), ("abcdef", True), ("abcde", False), (None, False)],
)
def test_server_identity_is_preserved_or_generated_once(
    monkeypatch: pytest.MonkeyPatch, configured: str | None, kept: bool
) -> None:
    if configured is None:
        monkeypatch.delenv("SUPERVAIZER_SERVER_ID", raising=False)
    else:
        monkeypatch.setenv("SUPERVAIZER_SERVER_ID", configured)

    server_id = server_config._get_or_create_server_id()

    if kept:
        assert server_id == configured
    else:
        assert str(UUID(server_id)) == server_id
    assert server_config._get_or_create_server_id() == server_id


def test_workspace_authorization_reads_configured_public_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "SUPERVAIZER_WORKSPACE_AUTH_PUBLIC_KEY", "public-key-from-studio"
    )

    settings = server_config._resolve_workspace_authorization_settings(None)

    assert settings.public_key_pem == "public-key-from-studio"


def test_explicit_workspace_authorization_overrides_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_ISSUER", "environment-issuer")
    monkeypatch.setenv("SUPERVAIZER_WORKSPACE_AUTH_PUBLIC_KEY", "environment-key")

    settings = server_config._resolve_workspace_authorization_settings({
        "enabled": True,
        "issuer": "explicit-issuer",
        "public_key_pem": "explicit-key",
    })

    assert settings.enabled is True
    assert settings.issuer == "explicit-issuer"
    assert settings.public_key_pem == "explicit-key"


def test_controller_key_fingerprint_is_stable_and_does_not_expose_key() -> None:
    assert (
        server_config._controller_key_fingerprint("example-controller-key")
        == "215345834bf2"
    )
    assert server_config._controller_key_fingerprint("") is None
    assert server_config._controller_key_fingerprint(None) is None


def test_server_handshake_applies_audience_and_agent_bindings(
    server_fixture: Server,
) -> None:
    assert server_fixture.agents
    server_fixture.workspace_authorization = WorkspaceAuthorizationSettings(
        enabled=True
    )
    bindings = []
    for agent in server_fixture.agents:
        agent.server_agent_id = None
        bindings.append({"slug": agent.slug, "id": f"studio-{agent.slug}"})

    server_fixture._apply_workspace_authorization_handshake({
        "workspace_authorization": {"audience": "studio-audience", "agents": bindings}
    })

    assert server_fixture.workspace_authorization.audience == "studio-audience"
    assert [agent.server_agent_id for agent in server_fixture.agents] == [
        item["id"] for item in bindings
    ]


def test_server_applies_workspace_agent_bindings(server_fixture: Server) -> None:
    assert server_fixture.agents
    bindings = []
    for agent in server_fixture.agents:
        agent.server_agent_id = None
        bindings.append({"slug": agent.slug, "id": f"studio-{agent.slug}"})

    server_fixture._apply_workspace_authorization_agent_bindings(bindings)

    assert [agent.server_agent_id for agent in server_fixture.agents] == [
        item["id"] for item in bindings
    ]


def test_live_server_info_uses_current_time_when_start_time_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server_info.time, "time", lambda: 123.0)
    server = SimpleNamespace(host="localhost", port=8080, agents=[])

    info = server_info.get_server_info_from_live(server)

    assert info.start_time == 123.0


def test_server_info_storage_failure_logs_the_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    errors: list[str] = []

    def fail_storage() -> None:
        raise RuntimeError("storage unavailable")

    monkeypatch.setattr(server_info, "StorageManager", fail_storage)
    monkeypatch.setattr(server_info.log, "error", errors.append)

    server_info.save_server_info_to_storage(SimpleNamespace())

    assert errors == [
        "[Server] Failed to save server info to storage: storage unavailable"
    ]
