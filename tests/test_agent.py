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

import json
import os
import sys

import httpx
import pytest

from supervaizer import (
    AGENT_REFRESH_ACTION,
    ActionMethod,
    ActionMethods,
    Agent,
    ApiError,
    ApiSuccess,
    Server,
)
from supervaizer.contracts import ActionRequest, build_agent_registration
from supervaizer.parameter import ParametersSetup
from tests.mock_api_responses import GET_AGENT_BY_SUCCESS_RESPONSE_DETAIL


def test_agent(agent_fixture: Agent) -> None:
    """Test basic agent properties."""
    assert isinstance(agent_fixture, Agent)
    assert agent_fixture.name == "agentName"
    assert agent_fixture.author == "authorName"
    assert agent_fixture.developer == "Dev"
    assert agent_fixture.version == "1.0.0"


def test_agent_requires_registration(agent_fixture: Agent) -> None:
    """Test that agent has registration."""
    assert agent_fixture.registration is not None


def test_agent_rejects_action_method_outside_declared_paths(
    agent_fixture: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    method = ActionMethod(method="tests.test_agent.unregistered_handler")
    monkeypatch.setattr(Agent, "action_method_for_action", lambda self, action: method)
    request = ActionRequest(
        request_id="request-1",
        actor={"user_id": "user-1"},
        workspace={"id": "workspace-1"},
        mission_id="mission-1",
        agent_slug=agent_fixture.slug,
        surface="agent.custom.example",
        action="agent.custom.example",
    )

    with pytest.raises(
        ValueError,
        match="Agent v2 method path is not declared on agent: tests.test_agent.unregistered_handler",
    ):
        agent_fixture.execute_action_method("agent.custom.example", request)


def test_agent_parameters(agent_fixture: Agent) -> None:
    """Test agent parameters_setup."""
    assert agent_fixture.parameters_setup is not None
    parameters_setup = agent_fixture.parameters_setup
    assert isinstance(parameters_setup, ParametersSetup)
    assert len(parameters_setup.definitions) == 2
    assert parameters_setup.definitions["parameter1"].value == "value1"
    assert parameters_setup.definitions["parameter2"].value == "value2"
    assert parameters_setup.definitions["parameter2"].description == "desc2"
    assert parameters_setup.definitions["parameter1"].description is None


def test_agent_secrets_not_found(agent_fixture: Agent) -> None:
    """Test that accessing nonexistent parameters raises KeyError."""
    assert agent_fixture.parameters_setup is not None
    parameters_setup = agent_fixture.parameters_setup
    with pytest.raises(KeyError):
        parameters_setup.definitions["nonexistent"]


def test_agent_updates_parameters_only_with_ciphertext_and_setup(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    decrypted_inputs: list[str] = []

    def decrypt(_server: Server, ciphertext: str) -> str:
        decrypted_inputs.append(ciphertext)
        return json.dumps([{"name": "parameter1", "value": "updated"}])

    monkeypatch.setattr(server_fixture.__class__, "decrypt", decrypt)
    agent_fixture.update_parameters_from_server(server_fixture, None)
    assert decrypted_inputs == []

    agent_fixture.update_parameters_from_server(server_fixture, "encrypted-value")
    assert decrypted_inputs == ["encrypted-value"]
    assert agent_fixture.parameters_setup is not None
    assert agent_fixture.parameters_setup.definitions["parameter1"].value == "updated"

    agent_fixture.parameters_setup = None
    agent_fixture.update_parameters_from_server(server_fixture, "other-ciphertext")
    assert decrypted_inputs == ["encrypted-value"]


def test_agent_update_agent_from_server(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate that decrypt method is called and returns the registered values
    monkeypatch.setattr(
        server_fixture.__class__,
        "decrypt",
        lambda self, encrypted_parameters: json.dumps([
            {"name": "parameter1", "value": "new_value1", "is_environment": True},
            {"name": "parameter2", "value": "new_value2", "is_environment": False},
        ]),
    )
    # Ensure supervisor_account is not None
    assert server_fixture.supervisor_account is not None

    # Simulate server.supervisor_account.get_agent_by() returns agent details
    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiSuccess(
            message="Success",
            detail=GET_AGENT_BY_SUCCESS_RESPONSE_DETAIL,
            code=200,
        ),
    )
    updated_agent = agent_fixture.update_agent_from_server(server_fixture)
    assert isinstance(updated_agent, Agent)

    assert updated_agent.parameters_setup is not None
    parameters_setup = updated_agent.parameters_setup
    assert parameters_setup.definitions["parameter1"].value == "new_value1"

    assert agent_fixture.parameters_setup is not None
    agent_parameters = agent_fixture.parameters_setup
    assert agent_parameters.definitions["parameter2"].value == "new_value2"

    # Check environment variables were set correctly
    assert "parameter1" in os.environ
    assert os.environ["parameter1"] == "new_value1"
    assert "parameter2" not in os.environ

    # Simulate that decrypt returns an invalid parameter name
    monkeypatch.setattr(
        server_fixture.__class__,
        "decrypt",
        lambda self, encrypted_parameters: json.dumps([
            {"invalid_parameter": "invalid_value1"}
        ]),
    )
    with pytest.raises(ValueError):
        agent_fixture.update_agent_from_server(server_fixture)


def test_agent_update_keeps_registration_agent_id_when_detail_omits_id(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_fixture.server_agent_id = "studio-agent-id"
    agent_detail_without_id = dict(GET_AGENT_BY_SUCCESS_RESPONSE_DETAIL)
    agent_detail_without_id.pop("id")
    agent_detail_without_id["onboarding_status"] = "new"

    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiSuccess(
            message="Success",
            detail=agent_detail_without_id,
            code=200,
        ),
    )

    updated_agent = agent_fixture.update_agent_from_server(server_fixture)

    assert updated_agent is agent_fixture
    assert updated_agent.server_agent_id == "studio-agent-id"
    assert updated_agent.server_agent_onboarding_status == "new"


@pytest.mark.parametrize("envelope", ["object", "agent", "data"])
def test_agent_update_accepts_nested_studio_detail(
    agent_fixture: Agent,
    server_fixture: Server,
    monkeypatch: pytest.MonkeyPatch,
    envelope: str,
) -> None:
    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiSuccess(
            message="Success",
            detail={envelope: {"id": "studio-id", "status": "active"}},
            code=200,
        ),
    )

    updated = agent_fixture.update_agent_from_server(server_fixture)

    assert updated is agent_fixture
    assert updated.server_agent_id == "studio-id"
    assert updated.server_agent_status == "active"


def test_agent_update_rejects_non_object_studio_detail(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiSuccess(
            message="Success", detail=["invalid"], code=200
        ),
    )

    with pytest.raises(
        ValueError,
        match="Agent update from Studio failed: response body must be an object",
    ):
        agent_fixture.update_agent_from_server(server_fixture)


def test_agent_update_reports_missing_studio_agent_id(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_fixture.server_agent_id = None
    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiSuccess(
            message="Success", detail={"zebra": 1, "alpha": 2}, code=200
        ),
    )

    with pytest.raises(ValueError) as error:
        agent_fixture.update_agent_from_server(server_fixture)

    assert str(error.value) == (
        "Agent update from Studio failed: response did not include agent id "
        f"for slug={agent_fixture.slug}. response_keys=['alpha', 'zebra']"
    )


def test_agent_update_raises_when_studio_agent_lookup_fails(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_fixture.server_agent_id = "01KNXZKKSBXJEE3G2F9Z9Y893V"
    url = "https://studio.test/w/ws/api/v1/agents/01KNXZKKSBXJEE3G2F9Z9Y893V"
    request = httpx.Request("GET", url)
    not_found = httpx.HTTPStatusError(
        "Not Found", request=request, response=httpx.Response(404, request=request)
    )
    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiError(
            message="Error GET Agent", url=url, exception=not_found
        ),
    )

    with pytest.raises(RuntimeError) as error:
        agent_fixture.update_agent_from_server(server_fixture)

    message = str(error.value)
    assert f"slug={agent_fixture.slug}" in message
    assert "server_agent_id=01KNXZKKSBXJEE3G2F9Z9Y893V" in message
    assert f"GET {url}" in message
    assert "404" in message


def test_agent_update_raises_on_real_agent_id_mismatch(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_fixture.server_agent_id = "01KNXZKKSBXJEE3G2F9Z9Y893V"
    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiSuccess(
            message="Success", detail=GET_AGENT_BY_SUCCESS_RESPONSE_DETAIL, code=200
        ),
    )

    with pytest.raises(ValueError, match="Agent ID mismatch"):
        agent_fixture.update_agent_from_server(server_fixture)


def test_agent_update_skips_without_studio_account(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(server_fixture, "supervisor_account", None)

    assert agent_fixture.update_agent_from_server(server_fixture) is None


def test_agent_data_resources_default_empty() -> None:
    """Agent.data_resources defaults to empty list."""
    registration = build_agent_registration(
        agent_slug="agentname",
        display_name="agentName",
        a2ui_catalog_version="test-1.0.0",
    ).model_dump(mode="json")
    agent = Agent(
        name="agentName",
        author="authorName",
        developer="Dev",
        version="1.0.0",
        description="description",
        registration=registration,
    )
    assert agent.data_resources == []


def test_agent_rejects_duplicate_data_resource_names() -> None:
    """Two DataResources with the same name on one agent are invalid."""
    from supervaizer.data_resource import DataResource

    registration = build_agent_registration(
        agent_slug="agentname",
        display_name="agentName",
        a2ui_catalog_version="test-1.0.0",
    ).model_dump(mode="json")
    dup = DataResource(name="items", fields=[], on_list=list, read_only=True)
    with pytest.raises(ValueError, match="Duplicate DataResource name"):
        Agent(
            name="agentName",
            author="authorName",
            developer="Dev",
            version="1.0.0",
            description="description",
            registration=registration,
            data_resources=[dup, dup],
        )


def test_agent_registration_info_includes_data_resources() -> None:
    """Agent.registration_info includes data_resources when declared."""
    from supervaizer.data_resource import DataResource, DataResourceField, Editable

    registration = build_agent_registration(
        agent_slug="agentname",
        display_name="agentName",
        a2ui_catalog_version="test-1.0.0",
    ).model_dump(mode="json")
    contacts_resource = DataResource(
        name="contacts",
        display_name="Contacts",
        fields=[
            DataResourceField(
                name="id", editable=Editable.NEVER, visible_on=["list", "detail"]
            ),
            DataResourceField(name="email", field_type="email", required=True),
        ],
        on_list=list,
        on_create=lambda d: {**d, "id": "1"},
    )
    agent = Agent(
        name="agentName",
        author="authorName",
        developer="Dev",
        version="1.0.0",
        description="description",
        registration=registration,
        data_resources=[contacts_resource],
    )
    info = agent.registration_info
    assert "data_resources" in info
    assert len(info["data_resources"]) == 1
    assert info["data_resources"][0]["name"] == "contacts"
    assert info["data_resources"][0]["operations"]["create"] is True


def test_agent_registration_info_includes_release_notes_url() -> None:
    """Agent.registration_info includes the optional release notes URL."""
    registration = build_agent_registration(
        agent_slug="agentname",
        display_name="agentName",
        a2ui_catalog_version="test-1.0.0",
    ).model_dump(mode="json")
    agent = Agent(
        name="agentName",
        author="authorName",
        developer="Dev",
        version="1.0.0",
        release_notes_url="https://example.com/releases/1.0.0",
        description="description",
        registration=registration,
    )

    info = agent.registration_info

    assert info["version"] == "1.0.0"
    assert info["release_notes_url"] == "https://example.com/releases/1.0.0"


def test_agent_registration_info_includes_registration_contract() -> None:
    """Agent.registration_info emits the registration wire key only."""
    agent = Agent(
        name="Agent Name",
        author="authorName",
        developer="Dev",
        version="1.0.0",
        description="description",
        registration={
            "agent": {
                "id": "agent_name",
                "slug": "agent-name",
                "display_name": "Agent Name",
            },
            "versions": {
                "a2ui_version": "v0.8",
                "a2ui_catalog_version": "test.0",
                "a2a_version": "0.2.6",
            },
            "a2a": {
                "agent_card_url": "/.well-known/agents/agent-name_agent.json",
                "controller_url": "/a2a",
            },
        },
    )

    info = agent.registration_info

    assert info["registration"]["supervaizer_contract_version"] == 2
    assert info["registration"]["versions"]["a2ui_version"] == "v0.8"
    assert "supervaizer_v2" not in info
    assert "methods" not in info


def test_agent_accepts_v2_registration_with_matching_slug() -> None:
    """Agent accepts a v2 registration whose declared slug matches its runtime slug."""
    agent = Agent(
        name="Agent Name",
        author="authorName",
        developer="Dev",
        version="1.0.0",
        description="description",
        registration={
            "agent": {
                "id": "agent_name",
                "slug": "agent-name",
                "display_name": "Agent Name",
            },
            "versions": {
                "a2ui_version": "v0.8",
                "a2ui_catalog_version": "test.0",
                "a2a_version": "0.2.6",
            },
            "a2a": {
                "agent_card_url": "/.well-known/agents/v1.0.0/agent-name_agent.json",
                "controller_url": "/a2a",
            },
        },
    )

    assert agent.slug == "agent-name"
    assert agent.registration is not None
    assert agent.registration.agent.slug == "agent-name"


def test_agent_v2_methods_are_added_to_v2_capabilities() -> None:
    agent = Agent(
        name="Agent Name",
        version="1.0.0",
        registration={
            "agent": {
                "id": "agent_name",
                "slug": "agent-name",
                "display_name": "Agent Name",
            },
            "versions": {
                "a2ui_version": "v0.8",
                "a2ui_catalog_version": "test.0",
                "a2a_version": "0.2.6",
            },
            "a2a": {
                "agent_card_url": "/.well-known/agents/v1.0.0/agent-name_agent.json",
                "controller_url": "/a2a",
            },
            "capabilities": {"actions": ["job.sync"]},
        },
        action_methods=ActionMethods(
            refresh=ActionMethod(method="tests.test_agent.refresh_agent")
        ),
    )

    assert agent.registration is not None
    assert [action.id for action in agent.registration.capabilities.actions] == [
        "job.sync",
        AGENT_REFRESH_ACTION,
    ]
    assert agent.registration.capabilities.actions[-1].mutating is True


def test_agent_dispatches_declared_action_with_configured_parameters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(*, request: ActionRequest, required_value: str) -> dict[str, str]:
        return {"request_id": request.request_id, "value": required_value}

    monkeypatch.setattr(
        sys.modules[__name__], "dispatch_handler", handler, raising=False
    )
    agent = Agent(
        name="Dispatch Agent",
        version="1.0.0",
        registration=build_agent_registration(
            agent_slug="dispatch-agent",
            display_name="Dispatch Agent",
            a2ui_catalog_version="test.0",
            actions=["agent.custom.dispatch"],
            surfaces=["agent.custom.dispatch"],
        ),
        action_methods=ActionMethods(
            custom={
                "dispatch": ActionMethod(
                    method="tests.test_agent.dispatch_handler",
                    params={"required_value": "configured"},
                )
            }
        ),
    )
    request = ActionRequest(
        request_id="request-1",
        actor={"user_id": "user-1"},
        workspace={"id": "workspace-1"},
        mission_id="mission-1",
        agent_slug="dispatch-agent",
        surface="agent.custom.dispatch",
        action="agent.custom.dispatch",
    )

    assert agent.execute_action_method("agent.custom.dispatch", request) == {
        "request_id": "request-1",
        "value": "configured",
    }


def test_agent_rejects_v2_registration_with_mismatched_slug() -> None:
    """Agent rejects a v2 registration whose declared slug differs from runtime slug."""
    with pytest.raises(
        ValueError,
        match=(
            "Supervaizer v2 registration agent.slug must match Agent.slug: "
            "'other-agent' != 'agent-name'"
        ),
    ):
        Agent(
            name="Agent Name",
            author="authorName",
            developer="Dev",
            version="1.0.0",
            description="description",
            registration={
                "agent": {
                    "id": "agent_name",
                    "slug": "other-agent",
                    "display_name": "Agent Name",
                },
                "versions": {
                    "a2ui_version": "v0.8",
                    "a2ui_catalog_version": "test.0",
                    "a2a_version": "0.2.6",
                },
                "a2a": {
                    "agent_card_url": "/.well-known/agents/v1.0.0/agent-name_agent.json",
                    "controller_url": "/a2a",
                },
            },
        )


def test_agent_reports_undeclared_action_name() -> None:
    agent = Agent(
        name="Dispatch Agent",
        registration=build_agent_registration(
            agent_slug="dispatch-agent",
            display_name="Dispatch Agent",
            a2ui_catalog_version="test.0",
        ),
    )
    request = ActionRequest(
        request_id="request-1",
        actor={"user_id": "user-1"},
        workspace={"id": "workspace-1"},
        mission_id="mission-1",
        agent_slug="dispatch-agent",
        surface="agent.custom.missing",
        action="agent.custom.missing",
    )

    with pytest.raises(ValueError, match="agent.custom.missing"):
        agent.execute_action_method("agent.custom.missing", request)


def test_agent_rejects_removed_dynamic_choices_callback() -> None:
    registration = build_agent_registration(
        agent_slug="agent-name",
        display_name="Agent Name",
        a2ui_catalog_version="test.0",
    )

    with pytest.raises(ValueError, match="dynamic_choices_callback was removed") as exc:
        Agent(
            name="Agent Name",
            registration=registration,
            dynamic_choices_callback=lambda: None,
        )

    assert "resource option_sources or typed A2A actions" in str(exc.value)


def test_agent_preserves_runtime_configuration() -> None:
    registration = build_agent_registration(
        agent_slug="runtime-agent",
        display_name="Runtime Agent",
        a2ui_catalog_version="test-1.0.0",
    )
    custom_routes = object()
    agent = Agent(
        name="Runtime Agent",
        registration=registration,
        server_agent_status="active",
        server_agent_onboarding_status="configured",
        max_execution_time=123,
        custom_routes=custom_routes,
    )

    assert agent.server_agent_status == "active"
    assert agent.server_agent_onboarding_status == "configured"
    assert agent.max_execution_time == 123
    assert agent.custom_routes is custom_routes


def test_agent_preserves_supplied_metadata() -> None:
    agent = Agent(
        name="Metadata Agent",
        registration=build_agent_registration(
            agent_slug="metadata-agent",
            display_name="Metadata Agent",
            a2ui_catalog_version="test-1.0.0",
        ),
        maintainer="maintainer",
        editor="editor",
        description="Agent description",
        tags=["operations", "support"],
    )

    assert agent.maintainer == "maintainer"
    assert agent.editor == "editor"
    assert agent.description == "Agent description"
    assert agent.tags == ["operations", "support"]


def test_agent_update_uses_studio_id_from_response(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_fixture.server_agent_id = None
    agent_detail = dict(GET_AGENT_BY_SUCCESS_RESPONSE_DETAIL)
    agent_detail["id"] = "studio-agent-id"
    agent_detail["onboarding_status"] = "new"
    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiSuccess(
            message="Success", detail=agent_detail, code=200
        ),
    )

    updated_agent = agent_fixture.update_agent_from_server(server_fixture)

    assert updated_agent is not None
    assert updated_agent.server_agent_id == "studio-agent-id"


def test_agent_update_uses_status_from_studio_response(
    agent_fixture: Agent, server_fixture: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent_detail = dict(GET_AGENT_BY_SUCCESS_RESPONSE_DETAIL)
    agent_detail.update(id="studio-agent-id", status="active", onboarding_status="new")
    monkeypatch.setattr(
        server_fixture.supervisor_account.__class__,
        "get_agent_by",
        lambda self, agent_id=None, agent_slug=None: ApiSuccess(
            message="Success", detail=agent_detail, code=200
        ),
    )

    updated_agent = agent_fixture.update_agent_from_server(server_fixture)

    assert updated_agent is not None
    assert updated_agent.server_agent_status == "active"


def test_agent_registration_preserves_dictionary_metadata_and_catalog() -> None:
    registration = build_agent_registration(
        agent_slug="metadata-agent",
        display_name="Metadata Agent",
        a2ui_catalog_version="test-1.0.0",
    )
    agent = Agent(
        name="Metadata Agent",
        registration=registration,
        action_methods={"refresh": {"method": "tests.test_agent.refresh_agent"}},
        introduction={
            "tagline": "Help with tasks",
            "summary": "Helps with support tasks.",
            "example_goals": ["Resolve a request"],
        },
        full_description={"format": "html", "content": "<p>Details</p>"},
        billing_catalog=[{"sku": "support_minute", "unit": "minute"}],
    )

    assert agent.action_methods is not None
    assert agent.action_methods.refresh is not None
    assert agent.action_methods.refresh.method == "tests.test_agent.refresh_agent"
    assert agent.introduction is not None
    assert agent.introduction.tagline == "Help with tasks"
    assert agent.full_description is not None
    assert agent.full_description.content == "<p>Details</p>"
    assert agent.billing_catalog is not None
    assert agent.billing_catalog[0].sku == "support_minute"


def test_agent_reports_expected_id_when_supplied_id_does_not_match() -> None:
    registration = build_agent_registration(
        agent_slug="identity-agent",
        display_name="Identity Agent",
        a2ui_catalog_version="test-1.0.0",
    )
    expected_id = Agent(name="Identity Agent", registration=registration).id

    with pytest.raises(ValueError) as error:
        Agent(name="Identity Agent", id="incorrect-id", registration=registration)

    assert str(error.value) == (
        "Agent id 'incorrect-id' does not match deterministic id for name "
        f"'Identity Agent' ({expected_id!r}); omit id or use the expected value"
    )
