# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Tests for versioned Studio controller contracts."""

from __future__ import annotations

import base64
import importlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from supervaizer.contracts import (
    AGENT_REFRESH_ACTION,
    API_VERSION,
    MISSION_METADATA_HEADER,
    ACTION_CONTEXT_ASSIGN,
    ControllerContract,
    ControllerEndpoint,
    DataResourceContextContract,
    EventType,
    ServerRegistrationContract,
    AgentRegistration,
    A2UIResourceImportDocument,
    ActionDefinition,
    ActionRequest,
    ActionResult,
    AgentCapabilities,
    ActionMethod,
    ActionMethods,
    AwaitingState,
    CaseSnapshot,
    ContextAssignment,
    ContextAssignmentItem,
    DashboardDefinition,
    DashboardWidgetDataRef,
    DashboardWidgetDefinition,
    DashboardWidgetVisualization,
    Effect,
    JobSetupPolicy,
    JobStateSnapshot,
    JobSyncPolicy,
    JobSyncResult,
    MissionContext,
    ReplaySafetyMetadata,
    ResourceDefinition,
    ResourceFieldDefinition,
    StepSnapshot,
    SurfaceDefinition,
    SurfaceRequest,
    SurfaceResult,
    VerifiedWorkspaceContext,
    WorkspaceAuthorizationSettings,
    WorkspaceBindingDefinition,
    build_data_resource_context_headers,
    build_agent_registration,
    controller_contract_info,
    decode_mission_metadata_header,
    encode_mission_metadata_header,
    resolve_controller_endpoint,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "supervaizer_v2"


def load_v2_fixture(name: str) -> dict:
    with (FIXTURE_DIR / name).open() as fixture_file:
        return json.load(fixture_file)


def test_mission_metadata_accepts_header_at_size_limit() -> None:
    metadata = {"blob": "x" * 3061}
    header = base64.urlsafe_b64encode(b'{"blob":"' + b"x" * 3061 + b'"}').decode()

    assert len(header) == 4096
    assert encode_mission_metadata_header(metadata) == header
    assert decode_mission_metadata_header(header) == metadata


def test_mission_metadata_rejects_header_above_size_limit() -> None:
    header = base64.urlsafe_b64encode(b'{"blob":"' + b"x" * 3064 + b'"}').decode()

    assert len(header) == 4100
    with pytest.raises(ValueError, match="limit"):
        decode_mission_metadata_header(header)


@pytest.mark.parametrize(
    ("header", "value"),
    [
        ("eyJ4Ijoi8J-SviJ9", "💾"),
        ("eyJ4Ijoi77-_In0", "\uffff"),
        ("eyJ4Ijoiw6kifQ", "é"),
    ],
)
def test_mission_metadata_decodes_urlsafe_unpadded_unicode(
    header: str, value: str
) -> None:
    assert decode_mission_metadata_header(header) == {"x": value}


@pytest.mark.parametrize("metadata", [None, [], "text"])
def test_mission_metadata_encode_rejects_non_object_with_header_name(
    metadata: Any,
) -> None:
    with pytest.raises(ValueError, match="X-Supervaize-Mission-Metadata.*JSON object"):
        encode_mission_metadata_header(metadata)


def test_mission_metadata_preserves_multiple_nested_fields() -> None:
    metadata = {
        "region": "west",
        "active": True,
        "filter": {"priority": 2, "label": "urgent"},
    }

    header = encode_mission_metadata_header(metadata)

    assert decode_mission_metadata_header(header) == metadata


def test_mission_metadata_encodes_large_unicode_value_within_limit() -> None:
    metadata = {"blob": "é" * 1500}

    header = encode_mission_metadata_header(metadata)

    assert len(header) == 4016
    assert decode_mission_metadata_header(header) == metadata


def test_controller_contract_endpoints_are_api_prefixed() -> None:
    info = controller_contract_info()

    assert API_VERSION == "v1"
    assert info["controller_contract_version"] == "1.0"
    assert info["api_base_path"] == "/api"
    assert (
        info["endpoints"]["POST_AGENT_JOB_START"]
        == "/api/supervaizer/agents/{agent_slug}/jobs"
    )
    assert (
        info["endpoints"]["POST_AGENT_STATUS"]
        == "/api/supervaizer/agents/{agent_slug}/status"
    )
    assert (
        info["endpoints"]["DATA_RESOURCE"]
        == "/api/agents/{agent_slug}/data/{resource_name}/"
    )
    assert (
        info["endpoints"]["POST_CONTROLLER_REGISTRATION_REFRESH"]
        == "/api/supervaizer/registration/refresh"
    )
    assert "POST_AGENT_JOB_START_DYNAMIC_CHOICES" not in info["endpoints"]


def test_contract_models_export_json_schema() -> None:
    controller_schema = ControllerContract.model_json_schema()
    server_schema = ServerRegistrationContract.model_json_schema()

    assert controller_schema["properties"]["endpoints"]["type"] == "object"
    assert server_schema["properties"]["agents"]["type"] == "array"
    agent_schema = server_schema["$defs"]["AgentRegistrationContract"]
    assert "release_notes_url" in agent_schema["properties"]


def test_contract_module_import_does_not_load_controller_runtime() -> None:
    sys.modules.pop("supervaizer.server", None)
    sys.modules.pop("supervaizer.routes", None)
    importlib.import_module("supervaizer.contracts")

    assert "supervaizer.server" not in sys.modules
    assert "supervaizer.routes" not in sys.modules


def test_version_module_is_package_version_only() -> None:
    version_info = importlib.import_module("supervaizer.__version__")

    assert version_info.__version__ == version_info.VERSION
    assert not hasattr(version_info, "API_VERSION")
    assert not hasattr(version_info, "TELEMETRY_VERSION")


def test_event_type_agent_anomaly_members_are_not_aliases() -> None:
    assert EventType.AGENT_SEND_ANOMALY is not EventType.AGENT_ANOMALY
    assert EventType.AGENT_SEND_ANOMALY.value != EventType.AGENT_ANOMALY.value


def test_v2_effect_has_typed_common_fields() -> None:
    effect = Effect(
        type="resource.imported",
        job_id="job-1",
        resource="campaign_contacts",
        count=1,
        items=[{"email": "ada@example.com"}],
        errors=[],
        gaps=[],
        summary={"enrollments_created": 1},
        case={"lane": "setup", "title": "User enrollment"},
    )

    assert effect.job_id == "job-1"
    assert effect.resource == "campaign_contacts"
    assert effect.count == 1
    assert effect.model_dump(mode="json", exclude_none=True) == {
        "type": "resource.imported",
        "job_id": "job-1",
        "resource": "campaign_contacts",
        "count": 1,
        "items": [{"email": "ada@example.com"}],
        "errors": [],
        "gaps": [],
        "summary": {"enrollments_created": 1},
        "case": {"lane": "setup", "title": "User enrollment"},
    }


def test_v2_case_snapshot_accepts_public_metadata() -> None:
    case = CaseSnapshot(
        id="enrollment-1",
        metadata={"interview_url": "https://app.example.com/interview/tok-abc"},
    )

    assert case.metadata == {
        "interview_url": "https://app.example.com/interview/tok-abc"
    }


def test_v2_snapshot_optional_fields_stay_off_the_wire_when_unset() -> None:
    bare = CaseSnapshot(
        id="c", steps=[StepSnapshot(id="s", activity="operation", status="completed")]
    ).model_dump(mode="json")
    assert not {"started_at", "finished_at"} & bare.keys()
    assert not {"cost", "is_final"} & bare["steps"][0].keys()

    full = CaseSnapshot(
        id="c",
        started_at="2026-11-16T10:00:00Z",
        finished_at="2026-11-16T10:05:00Z",
        steps=[
            StepSnapshot(
                id="s",
                activity="operation",
                status="completed",
                cost=0.25,
                is_final=True,
            )
        ],
    ).model_dump(mode="json")
    assert full["started_at"] == "2026-11-16T10:00:00Z"
    assert full["finished_at"] == "2026-11-16T10:05:00Z"
    assert full["steps"][0]["cost"] == 0.25
    assert full["steps"][0]["is_final"] is True


def test_v2_snapshot_tags_omit_or_clear_explicitly() -> None:
    unset = CaseSnapshot(
        id="c", steps=[StepSnapshot(id="s", activity="operation", status="completed")]
    ).model_dump(mode="json")
    cleared = CaseSnapshot(
        id="c",
        tags=[],
        steps=[
            StepSnapshot(id="s", activity="operation", status="completed", tags=[])
        ],
    ).model_dump(mode="json")
    tagged = CaseSnapshot(id="c", tags=[" review "]).model_dump(mode="json")

    assert "tags" not in unset
    assert "tags" not in unset["steps"][0]
    assert cleared["tags"] == []
    assert cleared["steps"][0]["tags"] == []
    assert tagged["tags"] == ["review"]


@pytest.mark.parametrize("tags", [[""], ["review", "review"]])
def test_v2_snapshot_tags_reject_blank_or_duplicate_values(tags: list[str]) -> None:
    with pytest.raises(ValidationError, match="tags must not"):
        CaseSnapshot(id="c", tags=tags)


def test_v2_action_result_validates_job_state() -> None:
    with pytest.raises(ValidationError):
        ActionResult.model_validate({
            "status": "ok",
            "job_state": {"job": {"id": "missing-required-fields"}},
        })


def test_resolve_controller_endpoint() -> None:
    contract = ControllerContract()

    assert (
        resolve_controller_endpoint(
            contract,
            ControllerEndpoint.POST_AGENT_JOB_START,
            agent_slug="agent-interviewer",
        )
        == "/api/supervaizer/agents/agent-interviewer/jobs"
    )
    assert (
        resolve_controller_endpoint(
            contract,
            ControllerEndpoint.POST_AGENT_STATUS,
            agent_slug="agent-interviewer",
        )
        == "/api/supervaizer/agents/agent-interviewer/status"
    )
    assert (
        resolve_controller_endpoint(
            contract.model_dump(mode="json"),
            "DATA_RESOURCE_ITEM",
            agent_slug="agent-interviewer",
            resource_name="contacts",
            item_id="c1",
        )
        == "/api/agents/agent-interviewer/data/contacts/c1"
    )


def test_resolve_controller_endpoint_rejects_unknown_endpoint() -> None:
    contract = ControllerContract()

    try:
        resolve_controller_endpoint(contract, "UNKNOWN")
    except KeyError as exc:
        assert "UNKNOWN" in str(exc)
    else:
        raise AssertionError("Expected unknown endpoint to raise KeyError")


def test_data_resource_context_headers() -> None:
    headers = build_data_resource_context_headers(
        workspace_id="1",
        workspace_slug="team-slug",
        mission_id="mission-1",
        agent_slug="agent-interviewer",
        request_id="request-1",
    )

    assert headers == {
        "X-Supervaize-Workspace-Id": "1",
        "X-Supervaize-Workspace-Slug": "team-slug",
        "X-Supervaize-Mission-Id": "mission-1",
        "X-Supervaize-Agent-Slug": "agent-interviewer",
        "X-Supervaize-Request-Id": "request-1",
    }


def test_v2_agent_interviewer_registration_fixture() -> None:
    fixture = load_v2_fixture("agent_interviewer_mvp.json")

    registration = AgentRegistration.model_validate(
        fixture["registration"]
    )

    assert registration.supervaizer_contract_version == 2
    assert registration.versions.a2ui_version == "v0.8"
    assert registration.versions.a2a_version == "0.2.6"
    assert registration.a2a.transport.json_rpc is True
    assert registration.a2a.transport.sse is True
    assert registration.a2a.transport.push_notifications is False
    assert registration.job_policy.sync is not None
    assert registration.job_policy.sync.action == "job.sync"
    assert "mission.agent.overview" in registration.capabilities.surfaces
    assert (
        "mission.agent.resource.campaign_contacts" in registration.capabilities.surfaces
    )
    assert "job.start" in registration.capabilities.surfaces
    assert "mission.agent.surface.contact_import" in registration.capabilities.surfaces
    assert "mission.agent.surface.prompt_editor" in registration.capabilities.surfaces
    assert (
        "mission.agent.surface.scenario_builder" in registration.capabilities.surfaces
    )
    action_ids = [action.id for action in registration.capabilities.actions]
    assert AGENT_REFRESH_ACTION in action_ids
    assert "resource.campaign_contacts.create" in action_ids
    assert "resource.campaign_contacts.delete" in action_ids
    assert "resource.contacts.import" in action_ids
    assert "resource.scenarios.update" in action_ids
    assert any(
        lane.id == "work" and lane.default
        for lane in registration.capabilities.case_lanes
    )
    assert {resource.id for resource in registration.resources} >= {
        "campaigns",
        "contacts",
        "campaign_contacts",
        "prompts",
        "scenarios",
    }
    campaign_contacts = next(
        resource
        for resource in registration.resources
        if resource.id == "campaign_contacts"
    )
    assert set(campaign_contacts.operations) >= {"list", "create", "delete"}
    assert [field.id for field in campaign_contacts.fields] == [
        "campaign_id",
        "contact_id",
    ]
    assert campaign_contacts.fields[0].options_source is not None
    assert campaign_contacts.fields[0].options_source.resource == "campaigns"
    assert campaign_contacts.fields[1].options_source is not None
    assert campaign_contacts.fields[1].options_source.resource == "contacts"
    campaigns = next(
        resource for resource in registration.resources if resource.id == "campaigns"
    )
    assert [field.id for field in campaigns.fields] == ["name"]
    assert campaigns.fields[0].required is True
    contacts = next(
        resource for resource in registration.resources if resource.id == "contacts"
    )
    assert len(contacts.mounted_views) == 1
    assert contacts.mounted_views[0].view == "import"
    assert contacts.mounted_views[0].surface == "mission.agent.surface.contact_import"


def test_v2_resource_field_options_source_is_typed() -> None:
    field = ResourceFieldDefinition.model_validate({
        "id": "contact_id",
        "label": "Contact",
        "type": "resource_ref",
        "required": True,
        "options_source": {
            "type": "resource",
            "resource": "contacts",
            "value_field": "id",
            "label_field": "email",
        },
    })

    assert field.options_source is not None
    assert field.options_source.resource == "contacts"
    assert field.options_source.value_field == "id"
    assert field.options_source.label_field == "email"


def test_build_v2_agent_registration_defaults_identity_and_urls() -> None:
    registration = build_agent_registration(
        agent_slug="hello-world",
        display_name="Hello World",
        a2ui_catalog_version="hello-ui.1",
    )

    assert registration.agent.id == "hello-world"
    assert registration.a2a.controller_url == "/a2a"
    assert (
        registration.a2a.agent_card_url == "/.well-known/agents/hello-world_agent.json"
    )

    explicit = build_agent_registration(
        agent_id="agent-123",
        agent_slug="hello-world",
        display_name="Hello World",
        agent_card_url="/.well-known/agents/v1/hello-world_agent.json",
        controller_url="/custom",
        a2ui_catalog_version="hello-ui.1",
    )

    assert explicit.agent.id == "agent-123"
    assert explicit.a2a.controller_url == "/custom"
    assert (
        explicit.a2a.agent_card_url == "/.well-known/agents/v1/hello-world_agent.json"
    )


@pytest.mark.parametrize("scope", ["job", "workspace"])
def test_basic_row_actions_require_registered_job_scope(scope: str) -> None:
    def register():
        return build_agent_registration(
            agent_slug="aidan",
            display_name="Aidan",
            a2ui_catalog_version="1",
            actions=[{"id": "interview.inspect", "scope": scope, "mutating": False}],
            surfaces=["contacts"],
            presentation={
                "basic": {
                    "case_collection_surface": "contacts",
                    "row_actions": ["interview.inspect"],
                }
            },
        )

    if scope == "workspace":
        with pytest.raises(ValidationError, match="row_actions"):
            register()
    else:
        assert register().model_dump(mode="json")["presentation"]["basic"][
            "row_actions"
        ] == ["interview.inspect"]


def test_v2_registration_agent_presentation_round_trips() -> None:
    registration = build_agent_registration(
        agent_slug="aidan",
        display_name="Aidan",
        a2ui_catalog_version="aidan.1",
        surfaces=["job.basic", "case.collection.basic", "case.basic"],
        presentation={
            "labels": {
                "mission": {"singular": "Project", "plural": "Projects"},
                "job": {"singular": "Campaign", "plural": "Campaigns"},
                "case": {"singular": "Contact", "plural": "Contacts"},
            },
            "collection": {
                "views": ["list", "board"],
                "default_view": "list",
                "layouts": ["vertical", "dialog"],
                "default_layout": "vertical",
            },
            "basic": {
                "job_surface": "job.basic",
                "case_collection_surface": "case.collection.basic",
                "case_surface": "case.basic",
            },
        },
    )

    payload = registration.model_dump(mode="json")
    assert payload["presentation"]["labels"]["case"] == {
        "singular": "Contact",
        "plural": "Contacts",
    }
    assert payload["presentation"]["collection"]["default_view"] == "list"
    assert (
        AgentRegistration.model_validate(payload).model_dump(
            mode="json"
        )
        == payload
    )


@pytest.mark.parametrize(
    "case_presentation",
    [
        {},
        {"layouts": ["horizontal"]},
        {"layouts": ["vertical"], "default_layout": "vertical"},
        {"layouts": ["horizontal", "vertical"], "default_layout": "horizontal"},
    ],
)
def test_v2_case_presentation_round_trips(case_presentation: dict[str, Any]) -> None:
    registration = build_agent_registration(
        agent_slug="agent",
        display_name="Agent",
        a2ui_catalog_version="1",
        presentation={"case": case_presentation},
    )
    expected = {"layouts": [], **case_presentation}
    payload = registration.model_dump(mode="json")
    assert payload["presentation"]["case"] == expected
    assert (
        AgentRegistration.model_validate(payload).model_dump(
            mode="json"
        )
        == payload
    )
    assert (
        importlib
        .import_module("supervaizer")
        .CasePresentation.model_validate(case_presentation)
        .model_dump(mode="json")
        == expected
    )


@pytest.mark.parametrize(
    "case_presentation",
    [
        {"default_layout": "vertical"},
        {"layouts": ["horizontal"], "default_layout": "vertical"},
    ],
)
def test_v2_case_presentation_rejects_unavailable_default(
    case_presentation: dict[str, Any],
) -> None:
    with pytest.raises(
        ValidationError,
        match=r"presentation\.case\.default_layout must be listed in layouts",
    ):
        build_agent_registration(
            agent_slug="agent",
            display_name="Agent",
            a2ui_catalog_version="1",
            presentation={"case": case_presentation},
        )


@pytest.mark.parametrize("field", ["layouts", "default_layout"])
def test_v2_case_presentation_rejects_collection_only_layout(field: str) -> None:
    with pytest.raises(ValidationError, match=field):
        build_agent_registration(
            agent_slug="agent",
            display_name="Agent",
            a2ui_catalog_version="1",
            presentation={
                "case": {field: ["dialog"] if field == "layouts" else "dialog"}
            },
        )


def test_v2_registration_presentation_rejects_unavailable_values_and_surfaces() -> None:
    with pytest.raises(ValidationError, match="default_view must be listed"):
        build_agent_registration(
            agent_slug="aidan",
            display_name="Aidan",
            a2ui_catalog_version="aidan.1",
            presentation={"collection": {"views": ["list"], "default_view": "board"}},
        )

    with pytest.raises(ValidationError, match="references undeclared surface"):
        build_agent_registration(
            agent_slug="aidan",
            display_name="Aidan",
            a2ui_catalog_version="aidan.1",
            presentation={"basic": {"job_surface": "job.basic"}},
        )

    with pytest.raises(ValidationError, match="presentation labels must not be blank"):
        build_agent_registration(
            agent_slug="aidan",
            display_name="Aidan",
            a2ui_catalog_version="aidan.1",
            presentation={"labels": {"case": {"singular": " ", "plural": "Cases"}}},
        )


@pytest.mark.parametrize("enabled", [None, False, True])
def test_v2_encrypted_job_parameters_are_opt_in(enabled: bool | None) -> None:
    options = {} if enabled is None else {"encrypted_job_parameters": enabled}
    registration = build_agent_registration(
        agent_slug="hello-world",
        display_name="Hello World",
        a2ui_catalog_version="hello-ui.1",
        actions=["job.start"],
        **options,
    )

    payload = registration.model_dump(mode="json")
    capabilities = payload["capabilities"]
    assert ("encrypted_job_parameters" in capabilities) is (enabled is True)
    if enabled:
        assert capabilities["encrypted_job_parameters"] is True
    restored = AgentRegistration.model_validate(payload)
    assert restored.capabilities.encrypted_job_parameters is (enabled is True)


def test_v2_encrypted_job_parameters_requires_job_start() -> None:
    with pytest.raises(ValidationError, match="requires a declared job.start action"):
        build_agent_registration(
            agent_slug="hello-world",
            display_name="Hello World",
            a2ui_catalog_version="hello-ui.1",
            actions=["job.sync"],
            encrypted_job_parameters=True,
        )


@pytest.mark.parametrize("scheduled_start", [None, False, True])
def test_v2_scheduled_start_registration_round_trip(
    scheduled_start: bool | None,
) -> None:
    options = {} if scheduled_start is None else {"scheduled_start": scheduled_start}
    registration = build_agent_registration(
        agent_slug="hello-world",
        display_name="Hello World",
        a2ui_catalog_version="hello-ui.1",
        actions=["job.start"] if scheduled_start else [],
        **options,
    )

    payload = registration.model_dump(mode="json")
    capabilities = payload["capabilities"]
    assert capabilities.get("scheduled_start", False) is (scheduled_start is True)
    assert ("scheduled_start" in capabilities) is (scheduled_start is True)
    assert "job.schedule" not in [action["id"] for action in capabilities["actions"]]
    restored = AgentRegistration.model_validate(payload)
    assert restored.capabilities.scheduled_start is (scheduled_start is True)
    assert restored.model_dump(mode="json") == payload


def test_v2_scheduled_start_requires_job_start_after_derived_actions() -> None:
    details = {
        "agent_slug": "hello-world",
        "display_name": "Hello World",
        "a2ui_catalog_version": "hello-ui.1",
        "scheduled_start": True,
    }

    with pytest.raises(
        ValidationError,
        match="capabilities.scheduled_start requires a declared job.start action",
    ):
        build_agent_registration(**details)

    registration = build_agent_registration(
        **details,
        job_policy={"setup": {}},
    )
    assert registration.capabilities.scheduled_start is True
    assert "job.start" in [action.id for action in registration.capabilities.actions]


def test_build_v2_agent_registration_derives_capabilities() -> None:
    registration = build_agent_registration(
        agent_id="hello",
        agent_slug="hello-world",
        display_name="Hello World",
        agent_card_url="/.well-known/agents/v1/hello-world_agent.json",
        controller_url="/a2a",
        a2ui_catalog_version="supervaizer-v2-local.0",
        surfaces=["job.start", "case.step.awaiting", "job.start"],
        actions=["job.start", "step.awaiting.submit"],
        resources=[
            {
                "id": "contacts",
                "label": "Contacts",
                "auto_surface": True,
                "operations": ["list", "create"],
                "fields": [{"id": "email", "label": "Email", "required": True}],
            }
        ],
        datasets=[
            {
                "id": "campaign_progress",
                "label": "Campaign Progress",
                "auto_surface": True,
                "display": {"columns": ["campaign_name", "completion_pct"]},
            }
        ],
        dashboards=[
            {
                "id": "mission_overview",
                "label": "Mission Overview",
                "widgets": [
                    {
                        "id": "completion_chart",
                        "title": "Completion",
                        "data": {
                            "mode": "ref",
                            "datasetId": "campaign_progress",
                        },
                        "visualization": {
                            "type": "vega-lite",
                            "spec": {
                                "mark": "bar",
                                "encoding": {
                                    "x": {
                                        "field": "campaign_name",
                                        "type": "nominal",
                                    },
                                    "y": {
                                        "field": "completion_pct",
                                        "type": "quantitative",
                                    },
                                },
                            },
                        },
                    }
                ],
            }
        ],
        case_lanes=[{"id": "work", "label": "Work", "default": True}],
        job_policy={"sync": {"action": "job.sync"}},
        workspace_binding={
            "required": True,
            "modes": ["bind_existing", "create_and_bind"],
            "reference_label": "Agent workspace reference",
            "create": {
                "fields": [
                    {
                        "id": "display_name",
                        "label": "Display name",
                        "type": "text",
                        "required": True,
                    }
                ]
            },
        },
    )

    assert registration.versions.a2ui_version == "v0.8"
    assert registration.versions.a2a_version == "0.2.6"
    assert registration.a2a.controller_url == "/a2a"
    assert registration.a2a.transport.push_notifications is False
    assert registration.capabilities.surfaces == [
        "job.start",
        "case.step.awaiting",
        "mission.agent.resource.contacts",
        "mission.agent.dataset.campaign_progress",
        "mission.analytics",
        "workspace_binding.create",
    ]
    assert [
        (action.id, action.mutating, action.scope)
        for action in registration.capabilities.actions
    ] == [
        ("job.start", True, "job"),
        ("step.awaiting.submit", True, "job"),
        ("resource.contacts.list", True, "workspace"),
        ("resource.contacts.create", True, "workspace"),
        ("dataset.campaign_progress.query", False, "workspace"),
        ("job.sync", True, "job"),
        ("workspace_binding.options", True, "workspace"),
        ("workspace_binding.create", True, "workspace"),
    ]
    assert registration.workspace_binding is not None
    assert registration.workspace_binding.existing is not None
    assert registration.workspace_binding.existing.action == "workspace_binding.options"
    assert registration.workspace_binding.create is not None
    assert registration.workspace_binding.create.surface == "workspace_binding.create"
    assert registration.workspace_binding.create.action == "workspace_binding.create"
    assert registration.resources[0].scope == "workspace"
    assert registration.resources[0].requires_context == ["workspace.id"]
    assert registration.resources[0].fields[0].id == "email"
    assert registration.datasets[0].display is not None
    assert registration.datasets[0].display.columns == [
        "campaign_name",
        "completion_pct",
    ]
    widget = registration.dashboards[0].widgets[0]
    assert widget.visualization.type == "vega-lite"
    assert widget.data is not None
    assert widget.data.mode == "ref"
    assert widget.data.datasetId == "campaign_progress"
    assert widget.visualization.spec == {
        "mark": "bar",
        "encoding": {
            "x": {"field": "campaign_name", "type": "nominal"},
            "y": {"field": "completion_pct", "type": "quantitative"},
        },
    }
    assert registration.capabilities.case_lanes[0].default is True


def test_build_v2_agent_registration_derives_agent_method_actions() -> None:
    registration = build_agent_registration(
        agent_id="hello",
        agent_slug="hello-world",
        display_name="Hello World",
        agent_card_url="/.well-known/agents/v1/hello-world_agent.json",
        controller_url="/a2a",
        a2ui_catalog_version="supervaizer-v2-local.0",
        agent_methods=ActionMethods(
            refresh=ActionMethod(method="hello_agent.refresh"),
            custom={
                "reindex": ActionMethod(method="hello_agent.reindex"),
                "dry-run": ActionMethod(method="hello_agent.dry_run"),
            },
        ),
    )

    assert [action.id for action in registration.capabilities.actions] == [
        AGENT_REFRESH_ACTION,
        "agent.custom.reindex",
        "agent.custom.dry-run",
    ]


def test_v2_capabilities_coerce_bare_action_strings() -> None:
    """A legacy `list[str]` keeps today's meaning: mutating and job-scoped."""
    capabilities = AgentCapabilities.model_validate({"actions": ["job.start"]})

    assert capabilities.actions == [
        ActionDefinition(id="job.start", mutating=True, scope="job")
    ]
    assert capabilities.model_dump()["actions"] == [
        {"id": "job.start", "mutating": True, "scope": "job"}
    ]


def test_v2_capabilities_reject_blank_action_id() -> None:
    with pytest.raises(ValidationError, match="non-empty id"):
        AgentCapabilities.model_validate({"actions": [" "]})


def test_v2_declared_action_overrides_derived_metadata() -> None:
    """An explicit definition wins over the metadata derived from its parent."""
    registration = build_agent_registration(
        agent_id="agent-1",
        agent_slug="agent",
        display_name="Agent",
        agent_card_url="/card.json",
        controller_url="/a2a",
        a2ui_catalog_version="supervaizer-v2-local.0",
        actions=[
            ActionDefinition(
                id="resource.invoices.reconcile", mutating=True, scope="job"
            )
        ],
        resources=[
            ResourceDefinition(
                id="invoices",
                label="Invoices",
                scope="workspace",
                operations=["reconcile"],
            )
        ],
    )

    reconcile = next(
        action
        for action in registration.capabilities.actions
        if action.id == "resource.invoices.reconcile"
    )
    assert reconcile.scope == "job"
    assert len(registration.capabilities.actions) == 1


@pytest.mark.parametrize("bare_first", [False, True])
def test_v2_mixed_action_forms_keep_explicit_metadata(bare_first: bool) -> None:
    """An id declared both ways keeps the explicit metadata, in either order."""
    explicit = ActionDefinition(
        id="resource.invoices.reconcile", mutating=False, scope="job"
    )
    declared: list[str | ActionDefinition] = (
        ["resource.invoices.reconcile", explicit]
        if bare_first
        else [explicit, "resource.invoices.reconcile"]
    )
    registration = build_agent_registration(
        agent_id="agent-1",
        agent_slug="agent",
        display_name="Agent",
        agent_card_url="/card.json",
        controller_url="/a2a",
        a2ui_catalog_version="supervaizer-v2-local.0",
        actions=declared,
        resources=[
            ResourceDefinition(
                id="invoices",
                label="Invoices",
                scope="workspace",
                operations=["reconcile"],
            )
        ],
    )

    assert registration.capabilities.actions == [explicit]


def test_v2_bare_action_string_defers_to_derived_metadata() -> None:
    """A bare id declares no metadata, so the setup policy's derivation wins."""
    registration = build_agent_registration(
        agent_id="agent-1",
        agent_slug="agent",
        display_name="Agent",
        agent_card_url="/card.json",
        controller_url="/a2a",
        a2ui_catalog_version="supervaizer-v2-local.0",
        actions=["job.start.preview", "job.start"],
        job_policy={"setup": {}},
    )

    assert [
        (action.id, action.mutating) for action in registration.capabilities.actions
    ] == [
        ("job.start.preview", False),
        ("job.start", True),
        ("step.awaiting.submit", True),
    ]


def _minimal_registration(**kwargs: Any) -> AgentRegistration:
    return build_agent_registration(
        agent_id="agent-1",
        agent_slug="agent",
        display_name="Agent",
        agent_card_url="/card.json",
        controller_url="/a2a",
        a2ui_catalog_version="supervaizer-v2-local.0",
        **kwargs,
    )


def test_v2_surface_definitions_ride_alongside_string_surface_ids() -> None:
    """Described surfaces keep `surfaces` a list of ids and add display text beside it."""
    registration = _minimal_registration(
        surfaces=[
            "job.start",
            SurfaceDefinition(
                id="mission.agent.overview",
                label="Overview",
                description="Start here to see what the agent manages.",
            ),
            {"id": "job.start", "label": "New job"},
            {"id": "case.step.detail"},
            # A derived auto surface can be described by declaring it explicitly.
            {
                "id": "mission.agent.resource.contacts",
                "description": "People the agent talks to.",
            },
        ],
        resources=[
            ResourceDefinition(
                id="contacts", label="Contacts", auto_surface=True, operations=["list"]
            )
        ],
    )

    capabilities = registration.model_dump(mode="json")["capabilities"]
    assert capabilities["surfaces"] == [
        "job.start",
        "mission.agent.overview",
        "case.step.detail",
        "mission.agent.resource.contacts",
    ]
    assert capabilities["surface_definitions"] == [
        {
            "id": "mission.agent.overview",
            "label": "Overview",
            "description": "Start here to see what the agent manages.",
        },
        {"id": "job.start", "label": "New job"},
        {
            "id": "mission.agent.resource.contacts",
            "description": "People the agent talks to.",
        },
    ]


def test_v2_undescribed_registration_serializes_unchanged() -> None:
    """No display text declared: no `surface_definitions` key, no action text keys."""
    registration = _minimal_registration(
        surfaces=["job.start", {"id": "case.step.detail", "label": "  "}],
        actions=["job.start"],
    )

    capabilities = registration.model_dump(mode="json")["capabilities"]
    assert "surface_definitions" not in capabilities
    assert capabilities["surfaces"] == ["job.start", "case.step.detail"]
    assert capabilities["actions"] == [
        {"id": "job.start", "mutating": True, "scope": "job"}
    ]


def test_v2_action_definition_serializes_display_text_when_set() -> None:
    registration = _minimal_registration(
        actions=[
            {
                "id": "campaign.launch",
                "mutating": True,
                "scope": "job",
                "label": " Launch ",
                "description": "Start calling the enrolled contacts.",
            }
        ],
    )

    assert registration.model_dump(mode="json")["capabilities"]["actions"] == [
        {
            "id": "campaign.launch",
            "mutating": True,
            "scope": "job",
            "label": "Launch",
            "description": "Start calling the enrolled contacts.",
        }
    ]


@pytest.mark.parametrize("model", [SurfaceDefinition, ActionDefinition])
@pytest.mark.parametrize("field", ["label", "description"])
def test_v2_display_text_is_capped(model: type, field: str) -> None:
    assert getattr(model(id="x", **{field: "a" * 300}), field) == "a" * 300
    with pytest.raises(ValidationError, match="at most 300 characters"):
        model(id="x", **{field: "a" * 301})


def test_v2_surface_definitions_must_describe_declared_surfaces() -> None:
    with pytest.raises(ValidationError, match="undeclared surface 'job.details'"):
        AgentCapabilities.model_validate({
            "surfaces": ["job.start"],
            "surface_definitions": [{"id": "job.details", "label": "Details"}],
        })
    with pytest.raises(ValidationError, match="describes surface 'job.start' twice"):
        AgentCapabilities.model_validate({
            "surfaces": ["job.start"],
            "surface_definitions": [
                {"id": "job.start", "label": "Start"},
                {"id": "job.start", "description": "Start a job."},
            ],
        })


def test_v2_surface_definition_rejects_blank_id() -> None:
    with pytest.raises(ValidationError, match="non-empty id"):
        _minimal_registration(surfaces=[{"id": " ", "label": "Nothing"}])


def test_v2_surface_definitions_without_text_are_dropped() -> None:
    """Constructing the model directly with text-less definitions still omits the field."""
    capabilities = AgentCapabilities.model_validate({
        "surfaces": ["job.start", "case.step.detail"],
        "surface_definitions": [
            {"id": "job.start"},
            {"id": "case.step.detail", "label": "  ", "description": ""},
        ],
    })
    assert capabilities.surface_definitions == []
    assert "surface_definitions" not in capabilities.model_dump(mode="json")


def test_v2_awaiting_state_is_not_reopenable_by_default() -> None:
    awaiting = AwaitingState.model_validate({
        "reason": "Review campaign setup",
        "surface": "case.step.awaiting",
        "action": "step.awaiting.submit",
    })

    assert awaiting.reopenable is False
    assert (
        AwaitingState.model_validate({
            "reason": "Review campaign setup",
            "surface": "case.step.awaiting",
            "action": "step.awaiting.submit",
            "reopenable": True,
        }).reopenable
        is True
    )


def test_v2_workspace_binding_required_requires_mode() -> None:
    with pytest.raises(ValidationError, match="at least one mode"):
        WorkspaceBindingDefinition(required=True)


def test_v2_dashboard_widget_validates_data_ref_target() -> None:
    with pytest.raises(ValidationError, match="datasetId"):
        DashboardWidgetDataRef(mode="ref")


def test_v2_dashboard_widget_requires_vega_lite_spec() -> None:
    with pytest.raises(ValidationError, match="visualization.spec"):
        DashboardWidgetDefinition(
            id="missing-spec",
            title="Missing Spec",
            visualization={"type": "vega-lite"},
            data={"mode": "ref", "datasetId": "metrics"},
        )


def test_v2_dashboard_widget_rejects_unknown_visualization() -> None:
    with pytest.raises(ValidationError):
        DashboardWidgetVisualization(type="agent-specific-chart")


def test_v2_dashboard_widget_omits_unset_catalog_fields() -> None:
    widget = DashboardWidgetDefinition(id="rows", title="Rows")

    assert widget.model_dump(mode="json") == {
        "id": "rows",
        "title": "Rows",
        "data": None,
        "layout": {},
        "visualization": {"type": "table", "spec": None},
    }


def test_v2_dashboard_widget_serializes_catalog_fields() -> None:
    widget = DashboardWidgetDefinition(
        id="summary",
        title="Summary",
        description="Main findings of the job.",
        kind="metric",
        default_visible=False,
    )

    dumped = widget.model_dump(mode="json")

    assert (dumped["description"], dumped["kind"], dumped["default_visible"]) == (
        "Main findings of the job.",
        "metric",
        False,
    )


@pytest.mark.parametrize("kind", ["chart", "table", "metric"])
def test_v2_dashboard_widget_accepts_catalog_kind(kind: str) -> None:
    assert DashboardWidgetDefinition(id="w", title="W", kind=kind).kind == kind


def test_v2_dashboard_widget_rejects_unknown_kind() -> None:
    with pytest.raises(ValidationError):
        DashboardWidgetDefinition(id="w", title="W", kind="insight")


def test_v2_dashboard_rejects_duplicate_widget_ids() -> None:
    with pytest.raises(
        ValidationError, match="Duplicate dashboard 'overview' widget id 'chart:rows'"
    ):
        DashboardDefinition(
            id="overview",
            label="Overview",
            widgets=[
                {"id": "rows", "title": "Rows"},
                {"id": "rows", "title": "Rows again", "kind": "chart"},
            ],
        )


def test_v2_dashboard_accepts_same_widget_id_for_two_kinds() -> None:
    dashboard = DashboardDefinition(
        id="overview",
        label="Overview",
        widgets=[
            {"id": "sessions", "title": "Sessions chart", "kind": "chart"},
            {"id": "sessions", "title": "Sessions table", "kind": "table"},
        ],
    )

    assert [widget.kind for widget in dashboard.widgets] == ["chart", "table"]


def test_v2_registration_accepts_two_charts_with_different_ids() -> None:
    registration = build_agent_registration(
        agent_slug="catalog-agent",
        display_name="Catalog Agent",
        a2ui_catalog_version="catalog-agent.1",
        dashboards=[
            {
                "id": "overview",
                "label": "Overview",
                "widgets": [
                    {"id": "rows", "title": "Rows"},
                    {"id": "sessions", "title": "Sessions", "kind": "chart"},
                ],
            }
        ],
    )

    assert [widget.id for widget in registration.dashboards[0].widgets] == [
        "rows",
        "sessions",
    ]


def test_v2_registration_rejects_duplicate_catalog_key_on_one_surface() -> None:
    with pytest.raises(
        ValidationError,
        match="Duplicate catalog id 'mission.analytics:chart:rows'",
    ):
        build_agent_registration(
            agent_slug="catalog-agent",
            display_name="Catalog Agent",
            a2ui_catalog_version="catalog-agent.1",
            dashboards=[
                {
                    "id": "overview",
                    "label": "Overview",
                    "widgets": [{"id": "rows", "title": "Rows"}],
                },
                {
                    "id": "detail",
                    "label": "Detail",
                    "widgets": [{"id": "rows", "title": "Rows", "kind": "chart"}],
                },
            ],
        )


def test_v2_registration_accepts_same_id_for_two_kinds_on_one_surface() -> None:
    registration = build_agent_registration(
        agent_slug="catalog-agent",
        display_name="Catalog Agent",
        a2ui_catalog_version="catalog-agent.1",
        dashboards=[
            {
                "id": "charts",
                "label": "Charts",
                "surface": "job.analytics",
                "widgets": [
                    {"id": "sessions", "title": "Sessions chart", "kind": "chart"}
                ],
            },
            {
                "id": "tables",
                "label": "Tables",
                "surface": "job.analytics",
                "widgets": [
                    {"id": "sessions", "title": "Sessions table", "kind": "table"}
                ],
            },
        ],
    )

    assert [dashboard.id for dashboard in registration.dashboards] == [
        "charts",
        "tables",
    ]


def test_v2_dashboards_accept_same_widget_id_in_two_dashboards() -> None:
    registration = build_agent_registration(
        agent_slug="catalog-agent",
        display_name="Catalog Agent",
        a2ui_catalog_version="catalog-agent.1",
        dashboards=[
            {
                "id": "mission",
                "label": "Mission",
                "widgets": [{"id": "rows", "title": "Rows"}],
            },
            {
                "id": "job",
                "label": "Job",
                "surface": "job.analytics",
                "widgets": [{"id": "rows", "title": "Rows"}],
            },
        ],
    )

    assert [dashboard.id for dashboard in registration.dashboards] == ["mission", "job"]


def test_v2_registration_rejects_duplicate_dashboard_ids() -> None:
    with pytest.raises(ValidationError, match="Duplicate dashboard id 'overview'"):
        build_agent_registration(
            agent_slug="catalog-agent",
            display_name="Catalog Agent",
            a2ui_catalog_version="catalog-agent.1",
            dashboards=[
                {"id": "overview", "label": "Overview"},
                {"id": "overview", "label": "Overview again"},
            ],
        )


def test_v2_awaiting_state_declares_typed_form_fields() -> None:
    awaiting = AwaitingState.model_validate({
        "reason": "Review campaign setup",
        "surface": "case.step.awaiting",
        "action": "step.awaiting.submit",
        "fields": [
            {
                "id": "approve_scenario",
                "label": "Approve scenario",
                "type": "boolean",
                "required": True,
            }
        ],
    })

    assert awaiting.fields[0].id == "approve_scenario"
    assert awaiting.fields[0].type == "boolean"
    assert awaiting.fields[0].required is True


def test_v2_action_request_and_result_fixture() -> None:
    fixture = load_v2_fixture("agent_interviewer_mvp.json")

    request = ActionRequest.model_validate(fixture["action_request"])
    result = ActionResult.model_validate(fixture["action_result"])

    assert request.action == "job.start"
    assert request.idempotency_key == "idem_start_campaign_123"
    assert request.draft_session_id == "draft_123"
    assert result.status == "ok"
    assert [effect.type for effect in result.effects] == [
        "job.started",
        "case.created",
    ]


def test_v2_job_setup_policy_round_trips_through_registration_builder() -> None:
    registration = build_agent_registration(
        agent_id="agent-1",
        agent_slug="agent-1",
        display_name="Agent 1",
        agent_card_url="/.well-known/agent.json",
        controller_url="/a2a",
        a2ui_catalog_version="test.0",
        job_policy={
            "setup": {
                "preview_action": "job.start.preview",
                "start_action": "job.start",
                "submit_action": "step.awaiting.submit",
                "action_scopes": ["workspace", "job", "case", "step"],
            }
        },
    )
    payload = registration.model_dump(mode="json")
    round_trip = AgentRegistration.model_validate(payload)

    assert "setup" not in payload["capabilities"]
    assert round_trip.job_policy.setup is not None
    assert round_trip.job_policy.setup.action_scopes == [
        "workspace",
        "job",
        "case",
        "step",
    ]
    mutating_by_id = {
        action.id: action.mutating for action in round_trip.capabilities.actions
    }
    assert (
        mutating_by_id.items()
        >= {
            "job.start.preview": False,
            "job.start": True,
            "step.awaiting.submit": True,
        }.items()
    )


def test_v2_job_setup_policy_declares_no_scopes_by_default() -> None:
    policy = JobSetupPolicy()

    assert policy.action_scopes == []


def test_v2_job_setup_policy_rejects_blank_action_ids() -> None:
    for field in ("preview_action", "start_action", "submit_action"):
        with pytest.raises(ValidationError):
            JobSetupPolicy.model_validate({field: ""})
        with pytest.raises(ValidationError):
            JobSetupPolicy.model_validate({field: "   "})


def test_v2_job_sync_policy_rejects_blank_action_id() -> None:
    with pytest.raises(ValidationError):
        JobSyncPolicy.model_validate({"action": ""})


def test_v2_action_result_validates_replay_safety() -> None:
    with pytest.raises(ValidationError):
        ActionResult.model_validate({
            "status": "ok",
            "replay_safety": {"dedupe_keys": ["job-1"], "convergent": "sometimes"},
        })


def test_v2_action_result_requires_setup_plan_mapping() -> None:
    result = ActionResult.model_validate({
        "status": "ok",
        "setup_plan": {"agent_descriptor": {"campaign_template_id": "opaque-id"}},
    })

    assert result.setup_plan == {
        "agent_descriptor": {"campaign_template_id": "opaque-id"}
    }
    with pytest.raises(ValidationError):
        ActionResult.model_validate({"status": "ok", "setup_plan": ["invalid"]})


_MISSION_METADATA = {"filter": {"contact": {"client_name": "ACME CORP"}}}


def _v2_request_payload(**overrides: Any) -> dict[str, Any]:
    return {
        "request_id": "request-1",
        "actor": {"user_id": "user-1"},
        "workspace": {"id": "workspace-1", "slug": "workspace"},
        "mission_id": "mission-1",
        "agent_slug": "agent-interviewer",
        "surface": "job.configurator",
        "action": "resource.contacts.list",
        **overrides,
    }


def test_v2_mission_context_keeps_metadata_uninterpreted() -> None:
    mission = MissionContext.model_validate({
        "id": "mission-1",
        "name": "ACME onboarding",
        "metadata": _MISSION_METADATA,
    })

    assert mission.model_dump() == {
        "id": "mission-1",
        "name": "ACME onboarding",
        "metadata": _MISSION_METADATA,
    }


@pytest.mark.parametrize("metadata", [json.dumps(_MISSION_METADATA), None, ["a"]])
def test_v2_mission_context_rejects_non_object_metadata(metadata: Any) -> None:
    with pytest.raises(ValidationError):
        MissionContext.model_validate({"id": "mission-1", "metadata": metadata})


def test_v2_mission_context_rejects_json_string_metadata_in_json_mode() -> None:
    payload = json.dumps({"id": "mission-1", "metadata": json.dumps(_MISSION_METADATA)})

    with pytest.raises(ValidationError):
        MissionContext.model_validate_json(payload)


@pytest.mark.parametrize("mission_id", ["", "   "])
def test_v2_mission_context_rejects_blank_id(mission_id: str) -> None:
    with pytest.raises(ValidationError, match="mission.id must not be blank"):
        MissionContext.model_validate({"id": mission_id})


@pytest.mark.parametrize("model", [SurfaceRequest, ActionRequest])
def test_v2_request_rejects_blank_mission_id(
    model: type[SurfaceRequest | ActionRequest],
) -> None:
    with pytest.raises(ValidationError, match="mission.id must not be blank"):
        model.model_validate(_v2_request_payload(mission_id=" ", mission={"id": " "}))


@pytest.mark.parametrize("model", [SurfaceRequest, ActionRequest])
def test_v2_request_carries_mission(
    model: type[SurfaceRequest | ActionRequest],
) -> None:
    request = model.model_validate(
        _v2_request_payload(mission={"id": "mission-1", "metadata": _MISSION_METADATA})
    )

    assert request.model_dump()["mission"] == {
        "id": "mission-1",
        "name": None,
        "metadata": _MISSION_METADATA,
    }


@pytest.mark.parametrize("model", [SurfaceRequest, ActionRequest])
def test_v2_request_without_mission_still_validates(
    model: type[SurfaceRequest | ActionRequest],
) -> None:
    assert model.model_validate(_v2_request_payload()).mission is None


@pytest.mark.parametrize("model", [SurfaceRequest, ActionRequest])
def test_v2_request_rejects_mission_id_mismatch(
    model: type[SurfaceRequest | ActionRequest],
) -> None:
    with pytest.raises(ValidationError, match="does not match mission_id"):
        model.model_validate(_v2_request_payload(mission={"id": "mission-2"}))


def test_data_resource_context_contract_rejects_mission_id_mismatch() -> None:
    with pytest.raises(ValidationError, match="does not match mission_id"):
        DataResourceContextContract.model_validate({
            "mission_id": "mission-1",
            "mission": {"id": "mission-2"},
        })


def test_mission_metadata_header_round_trip() -> None:
    metadata = {"filter": {"contact": {"client_name": "Société ACME"}}}
    headers = build_data_resource_context_headers(
        mission_id="mission-1", mission_metadata=metadata
    )

    assert decode_mission_metadata_header(headers[MISSION_METADATA_HEADER]) == metadata


def test_mission_metadata_header_decodes_unpadded_value() -> None:
    encoded = encode_mission_metadata_header({"a": 1}).rstrip("=")

    assert decode_mission_metadata_header(encoded) == {"a": 1}


@pytest.mark.parametrize("mission_id", [None, "", "   "])
def test_mission_metadata_header_requires_mission_id(mission_id: str | None) -> None:
    with pytest.raises(ValueError, match="requires mission_id"):
        build_data_resource_context_headers(
            mission_id=mission_id, mission_metadata=_MISSION_METADATA
        )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_mission_metadata_header_rejects_non_json_numbers_on_encode(
    value: float,
) -> None:
    with pytest.raises(ValueError, match="no NaN or Infinity"):
        encode_mission_metadata_header({"score": value})


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_mission_metadata_header_rejects_non_json_numbers_on_decode(
    constant: str,
) -> None:
    encoded = base64.urlsafe_b64encode(f'{{"score":{constant}}}'.encode()).decode()

    with pytest.raises(ValueError, match="not base64url-encoded UTF-8 JSON"):
        decode_mission_metadata_header(encoded)


def test_mission_metadata_header_rejects_standard_base64_alphabet() -> None:
    standard_base64 = "eyJ4Ijoi4KC+In0="  # {"x":"\u083e"}: "+" is not base64url

    with pytest.raises(ValueError, match="not base64url-encoded"):
        decode_mission_metadata_header(standard_base64)


def test_mission_metadata_header_rejects_oversized_metadata() -> None:
    with pytest.raises(ValueError, match="the limit is 4096"):
        encode_mission_metadata_header({"blob": "x" * 4096})


def test_v2_surface_request_and_result_models() -> None:
    request = SurfaceRequest.model_validate({
        "request_id": "surface-request-1",
        "actor": {"user_id": "user-1"},
        "workspace": {"id": "workspace-1", "slug": "workspace"},
        "mission_id": "mission-1",
        "agent_slug": "agent-interviewer",
        "surface": "job.start",
        "draft_session_id": "draft-1",
        "input": {"campaign_id": "campaign-1"},
    })
    result = SurfaceResult.model_validate({
        "surface": "job.start",
        "a2ui_version": "v0.8",
        "document": {"type": "Form", "submit": {"action": "job.start"}},
    })

    assert request.surface == "job.start"
    assert request.draft_session_id == "draft-1"
    assert result.a2ui_version == "v0.8"
    assert result.document["submit"] == {"action": "job.start"}


def test_v2_surface_result_accepts_document_review_a2ui_document() -> None:
    result = SurfaceResult.model_validate({
        "surface": "case.step.awaiting",
        "a2ui_version": "v0.8",
        "document": {
            "type": "DocumentReview",
            "document": {
                "title": "Review",
                "field": "review_text",
                "language": "markdown",
                "value": "# Draft\n\nReview this content.",
            },
            "submit": {
                "action": "step.awaiting.submit",
                "label": "Approve",
            },
            "fields": [
                {
                    "id": "review_text",
                    "label": "Review text",
                    "type": "text",
                    "multiline": True,
                    "required": True,
                },
                {
                    "id": "approved",
                    "label": "Approved",
                    "type": "boolean",
                    "required": True,
                },
            ],
        },
    })

    assert result.document["type"] == "DocumentReview"
    assert result.document["submit"]["action"] == "step.awaiting.submit"


def test_v2_resource_import_document_declares_columns_and_submit_action() -> None:
    document = A2UIResourceImportDocument.model_validate({
        "id": "agent.contacts.import",
        "title": "Enroll users",
        "resource": "campaign_contacts",
        "accepted_formats": ["csv", "xlsx"],
        "fields": [
            {
                "id": "campaign_id",
                "label": "Campaign",
                "type": "resource_ref",
                "required": True,
                "options_source": {"type": "resource", "resource": "campaigns"},
            }
        ],
        "columns": [
            {"id": "email", "label": "Email", "required": True},
            {"id": "first_name", "label": "First name"},
        ],
        "submit": {"action": "resource.campaign_contacts.import", "label": "Enroll"},
    })

    assert document.type == "ResourceImport"
    assert document.columns[0].id == "email"
    assert document.submit.action == "resource.campaign_contacts.import"


def test_v2_resource_import_document_requires_csv_columns() -> None:
    with pytest.raises(ValidationError, match="columns"):
        A2UIResourceImportDocument.model_validate({
            "id": "agent.contacts.import",
            "title": "Enroll users",
            "resource": "campaign_contacts",
            "accepted_formats": ["csv"],
            "submit": {"action": "resource.campaign_contacts.import"},
        })


def test_v2_job_state_snapshot_fixture() -> None:
    fixture = load_v2_fixture("agent_interviewer_mvp.json")

    snapshot = JobStateSnapshot.model_validate(fixture["job_state"])
    step = snapshot.cases[0].steps[0]

    assert snapshot.job.source.type == "fresh_start"
    assert snapshot.cases[0].lane == "work"
    assert step.activity == "operation"
    assert step.status == "awaiting"
    assert step.awaiting is not None
    assert step.awaiting.reason == "human_input"
    assert {artifact.type for artifact in step.outputs} == {
        "agent_interviewer.transcript",
        "agent_interviewer.synthesis",
    }


def test_v2_job_sync_result_is_convergent_not_strictly_idempotent() -> None:
    fixture = load_v2_fixture("agent_interviewer_mvp.json")

    sync_result = JobSyncResult.model_validate(fixture["sync_result"])

    assert sync_result.status == "ok"
    assert sync_result.external_version == "campaign_123:rev_42"
    assert sync_result.sync_cursor == "rev_42"
    assert sync_result.job_state is not None
    assert (
        sync_result.job_state.cases[0].steps[0].outputs[0].type
        == "agent_interviewer.transcript"
    )
    assert sync_result.replay_safety is not None
    assert sync_result.replay_safety.convergent is True
    assert sync_result.replay_safety.strictly_idempotent_response is False


def test_v2_contract_models_are_public_sdk_exports() -> None:
    import supervaizer

    assert supervaizer.SUPERVAIZER_CONTRACT_VERSION == 2
    assert (
        supervaizer.AgentRegistration
        is AgentRegistration
    )
    assert supervaizer.A2AController.__name__ == "A2AController"
    assert supervaizer.A2AExternalInterop.__name__ == "A2AExternalInterop"
    assert supervaizer.A2ATransport.__name__ == "A2ATransport"
    assert supervaizer.A2UIResourceImportDocument is A2UIResourceImportDocument
    assert supervaizer.ActionRequest is ActionRequest
    assert supervaizer.ActionMethod is ActionMethod
    assert supervaizer.ActionMethods is ActionMethods
    assert supervaizer.DashboardDefinition.__name__ == "DashboardDefinition"
    assert supervaizer.DashboardWidgetDataRef is DashboardWidgetDataRef
    assert supervaizer.DashboardWidgetDefinition is DashboardWidgetDefinition
    assert supervaizer.DashboardWidgetVisualization is DashboardWidgetVisualization
    assert supervaizer.JobStateSnapshot is JobStateSnapshot
    assert supervaizer.JobSyncPolicy.__name__ == "JobSyncPolicy"
    assert supervaizer.MountedResourceViewDefinition.__name__ == (
        "MountedResourceViewDefinition"
    )
    assert supervaizer.ReplaySafetyMetadata is ReplaySafetyMetadata
    assert supervaizer.AwaitingFieldDefinition.__name__ == (
        "AwaitingFieldDefinition"
    )
    assert supervaizer.ResourceDisplayDefinition.__name__ == (
        "ResourceDisplayDefinition"
    )
    assert supervaizer.ResourceFieldDefinition.__name__ == (
        "ResourceFieldDefinition"
    )
    assert supervaizer.ResourceFieldOptionsSource.__name__ == (
        "ResourceFieldOptionsSource"
    )
    assert supervaizer.SurfaceDefinition is SurfaceDefinition
    assert supervaizer.SurfaceRequest is SurfaceRequest
    assert supervaizer.SurfaceResult is SurfaceResult
    assert supervaizer.VerifiedWorkspaceContext is VerifiedWorkspaceContext
    assert (
        supervaizer.WorkspaceAuthorizationSettings is WorkspaceAuthorizationSettings
    )
    assert supervaizer.WorkspaceBindingDefinition is WorkspaceBindingDefinition
    assert supervaizer.build_agent_registration is build_agent_registration


def test_v2_context_assignment_parses_items() -> None:
    assignment = ContextAssignment(
        items=[
            ContextAssignmentItem(
                ref="supervaize.context.mission.january-brief",
                version=3,
                scope="mission",
                title="January brief",
            )
        ],
        mission_id="mis_1",
        job_id="job_1",
        assigned_at="2026-07-02T09:00:00+00:00",
    )
    assert assignment.items[0].version == 3
    assert ACTION_CONTEXT_ASSIGN == "context.assign"


def test_v2_context_assignment_allows_empty_items() -> None:
    assignment = ContextAssignment(
        items=[], job_id="job_1", assigned_at="2026-07-02T09:00:00+00:00"
    )
    assert assignment.items == []
    assert assignment.mission_id is None


def test_v2_context_assignment_requires_mission_id_for_mission_items() -> None:
    with pytest.raises(ValidationError, match="mission_id is required"):
        ContextAssignment(
            items=[
                ContextAssignmentItem(
                    ref="supervaize.context.mission.january-brief",
                    version=3,
                    scope="mission",
                    title="January brief",
                )
            ],
            job_id="job_1",
            assigned_at="2026-07-02T09:00:00+00:00",
        )


def test_v2_context_assignment_rejects_blank_mission_id_for_mission_items() -> None:
    with pytest.raises(ValidationError, match="mission_id is required"):
        ContextAssignment(
            items=[
                ContextAssignmentItem(
                    ref="supervaize.context.mission.january-brief",
                    version=3,
                    scope="mission",
                    title="January brief",
                )
            ],
            mission_id="   ",
            job_id="job_1",
            assigned_at="2026-07-02T09:00:00+00:00",
        )


def test_v2_context_assignment_workspace_items_do_not_require_mission_id() -> None:
    assignment = ContextAssignment(
        items=[
            ContextAssignmentItem(
                ref="supervaize.context.workspace.brand-voice",
                version=1,
                scope="workspace",
                title="Brand voice",
            )
        ],
        job_id="job_1",
        assigned_at="2026-07-02T09:00:00+00:00",
    )
    assert assignment.mission_id is None


def test_v2_context_assignment_item_rejects_unknown_scope() -> None:
    with pytest.raises(ValidationError):
        ContextAssignmentItem(
            ref="supervaize.context.mission.january-brief",
            version=3,
            scope="missions",
            title="January brief",
        )


def test_resource_import_defaults_to_csv_with_required_columns() -> None:
    document = A2UIResourceImportDocument.model_validate({
        "id": "items-import",
        "title": "Import items",
        "resource": "items",
        "columns": [{"id": "name"}],
        "submit": {"action": "resource.items.import"},
    })

    assert document.model_dump(mode="json")["accepted_formats"] == ["csv"]
    with pytest.raises(ValidationError, match="csv must declare columns"):
        A2UIResourceImportDocument.model_validate({
            "id": "items-import",
            "title": "Import items",
            "resource": "items",
            "submit": {"action": "resource.items.import"},
        })
