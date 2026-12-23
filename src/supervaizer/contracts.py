# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Versioned controller contract shared with Studio integrations.

This module is intentionally import-light. Studio imports it directly as the
single source of truth for the controller wire contract, so it must not import
the Supervaizer server/runtime surface.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    Field,
    PrivateAttr,
    SecretStr,
    field_validator,
    model_validator,
)

CONTROLLER_CONTRACT_VERSION = "1.1"
API_VERSION = "v1"
API_BASE_PATH = "/api"
SUPERVAIZER_CONTRACT_VERSION: Literal[2] = 2
SUPERVAIZER_A2UI_VERSION = "v0.8"
SUPERVAIZER_A2A_VERSION = "0.2.6"
WORKSPACE_BINDING_OPTIONS_ACTION = "workspace_binding.options"
WORKSPACE_BINDING_CREATE_ACTION = "workspace_binding.create"
WORKSPACE_BINDING_CREATE_SURFACE = "workspace_binding.create"
AGENT_REFRESH_ACTION = "agent.refresh"
AGENT_REFRESH_EFFECT = "agent.refreshed"
RULE_CHECKPOINT_RESUME_ACTION = "rule.checkpoint.resume"
CHAT_MESSAGE_ACTION = "job.message"
CHAT_STOP_ACTION = "job.message.stop"
CHAT_BUSY_CODE = "chat.busy"
CHAT_MESSAGE_MAX_CHARS = 64_000
CHAT_DEFAULT_MAX_MESSAGE_CHARS = 16_000
AGENT_CUSTOM_ACTION_PREFIX = "agent.custom."
_AGENT_CUSTOM_METHOD_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_BASE64URL_RE = re.compile(r"^[A-Za-z0-9_-]*={0,2}$")
DISPLAY_TEXT_MAX_LENGTH = 300
SHORT_TEXT_MAX_LENGTH = 120
FULL_DESCRIPTION_MAX_LENGTH = 100_000
MISSION_ID_HEADER = "X-Supervaize-Mission-Id"
MISSION_METADATA_HEADER = "X-Supervaize-Mission-Metadata"
MISSION_METADATA_HEADER_MAX_LENGTH = 4096
BILLING_SKU_PATTERN = r"^[a-z0-9_]+$"
BILLING_CONSUMPTION_MAX_RECORDS = 200
BILLING_DECIMAL_MAX_DIGITS = 18
BILLING_DECIMAL_PLACES = 6
BILLING_REFERENCE_MAX_LENGTH = 64


class ContractModel(BaseModel):
    """Base class for SDK-owned wire contract models."""

    model_config = {"use_enum_values": True, "extra": "allow"}


class ControllerEndpoint(StrEnum):
    """Endpoints still mounted on the controller. Job start/stop/custom use POST /a2a."""

    GET_JOB_STATUS = "GET_JOB_STATUS"
    GET_AGENT_BY_ID = "GET_AGENT_BY_ID"
    GET_AGENT_LIST = "GET_AGENT_LIST"
    GET_AGENT_BY_SLUG = "GET_AGENT_BY_SLUG"
    POST_AGENT_PARAMETERS = "POST_AGENT_PARAMETERS"
    POST_AGENT_CASE_UPDATE = "POST_AGENT_CASE_UPDATE"
    POST_AGENT_PARAMETER_VALIDATION = "POST_AGENT_PARAMETER_VALIDATION"
    DATA_RESOURCE = "DATA_RESOURCE"
    DATA_RESOURCE_ITEM = "DATA_RESOURCE_ITEM"
    DATA_RESOURCE_IMPORT = "DATA_RESOURCE_IMPORT"
    HEALTH_CHECK = "HEALTH_CHECK"
    CONTROLLER_CONTRACT = "CONTROLLER_CONTRACT"
    POST_CONTROLLER_REGISTRATION_REFRESH = "POST_CONTROLLER_REGISTRATION_REFRESH"


CONTROLLER_ENDPOINTS: dict[ControllerEndpoint, str] = {
    ControllerEndpoint.GET_JOB_STATUS: "/api/supervaizer/jobs/{job_id}",
    ControllerEndpoint.GET_AGENT_BY_ID: "/api/supervaizer/agent/{agent_id}",
    ControllerEndpoint.GET_AGENT_LIST: "/api/supervaizer/agents",
    ControllerEndpoint.GET_AGENT_BY_SLUG: "/api/supervaizer/agents/{agent_slug}",
    ControllerEndpoint.POST_AGENT_PARAMETERS: "/api/supervaizer/agents/{agent_slug}/parameters",
    ControllerEndpoint.POST_AGENT_CASE_UPDATE: "/api/supervaizer/jobs/{job_id}/cases/{case_id}/update",
    ControllerEndpoint.POST_AGENT_PARAMETER_VALIDATION: "/api/supervaizer/agents/{agent_slug}/validate-agent-parameters",
    ControllerEndpoint.DATA_RESOURCE: "/api/agents/{agent_slug}/data/{resource_name}/",
    ControllerEndpoint.DATA_RESOURCE_ITEM: "/api/agents/{agent_slug}/data/{resource_name}/{item_id}",
    ControllerEndpoint.DATA_RESOURCE_IMPORT: "/api/agents/{agent_slug}/data/{resource_name}/import/",
    ControllerEndpoint.HEALTH_CHECK: ".well-known/health",
    ControllerEndpoint.CONTROLLER_CONTRACT: "/api/supervaizer/contract",
    ControllerEndpoint.POST_CONTROLLER_REGISTRATION_REFRESH: "/api/supervaizer/registration/refresh",
}


class EventType(StrEnum):
    SERVER_REGISTER = "server.register"
    SERVER_ONLINE = "server.online"
    SERVER_DOWN = "server.down"
    AGENT_REGISTER = "agent.register"
    AGENT_WAKEUP = "agent.wakeup"
    AGENT_ANOMALY = "agent.anomaly"
    AGENT_SEND_ANOMALY = "agent.send_anomaly"
    AGENT_PING = "agent.ping"
    INTERMEDIARY = "agent.intermediary"
    JOB_START = "agent.job.start"
    JOB_START_CONFIRMATION = "agent.job.start.confirmation"
    JOB_END = "agent.job.end"
    JOB_STATUS = "agent.job.status"
    JOB_RESULT = "agent.job.result"
    JOB_ERROR = "agent.job.error"
    JOB_TIMEOUT = "agent.job.timeout"
    CASE_START = "agent.case.start"
    CASE_END = "agent.case.end"
    CASE_STATUS = "agent.case.status"
    CASE_RESULT = "agent.case.result"
    CASE_UPDATE = "agent.case.update"
    CASE_ERROR = "agent.case.error"
    JOB_UPDATED = "supervaizer.job.updated"
    JOB_REFRESH_REQUESTED = "supervaizer.job.refresh_requested"
    EFFECT = "supervaizer.effect"
    CHAT_DELTA = "supervaizer.chat.delta"
    CHAT_MESSAGE = "supervaizer.chat.message"


class MissionContext(ContractModel):
    """Studio mission sent with a request. The SDK does not read ``metadata`` keys."""

    id: str
    name: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict, strict=True)

    @field_validator("id")
    @classmethod
    def _require_non_blank_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("mission.id must not be blank")
        return value


def _require_mission_matches_mission_id(
    mission: MissionContext | None, mission_id: str | None
) -> None:
    if mission is not None and mission.id != mission_id:
        raise ValueError(
            f"mission.id {mission.id!r} does not match mission_id {mission_id!r}"
        )


class DataResourceContextContract(ContractModel):
    workspace_id: str | None = None
    workspace_slug: str | None = None
    mission_id: str | None = None
    mission: MissionContext | None = None
    agent_slug: str | None = None
    request_id: str | None = None

    @model_validator(mode="after")
    def _require_mission_matches(self) -> DataResourceContextContract:
        _require_mission_matches_mission_id(self.mission, self.mission_id)
        return self


class DataResourceFieldContract(ContractModel):
    name: str
    field_type: str = "string"
    label: str | None = None
    required: bool = False
    editable: str = "always"
    visible_on: list[str] = Field(
        default_factory=lambda: ["list", "detail", "create", "edit"]
    )
    description: str | None = None
    related_resource: str | None = None
    sensitive: bool = False
    display_label: str | None = None


class DataResourceContract(ContractModel):
    name: str
    display_name: str
    description: str = ""
    fields: list[DataResourceFieldContract] = Field(default_factory=list)
    read_only: bool = False
    importable: bool = False
    operations: dict[str, bool] = Field(default_factory=dict)
    scope: Literal["workspace", "mission", "job"] = "workspace"
    requires_context: list[str] = Field(default_factory=lambda: ["workspace_id"])


class ControllerContract(ContractModel):
    """Canonical controller surface advertised by a Supervaizer server."""

    controller_contract_version: str = Field(default=CONTROLLER_CONTRACT_VERSION)
    api_base_path: str = Field(default=API_BASE_PATH)
    endpoints: dict[str, str] = Field(
        default_factory=lambda: {
            endpoint.value: template
            for endpoint, template in CONTROLLER_ENDPOINTS.items()
        }
    )


def _default_registration_data_resources() -> list[
    DataResourceContract | dict[str, Any]
]:
    return []


class AgentRegistrationContract(ContractModel):
    """Minimal schema for agent registration payloads consumed by Studio.

    The v1 ``methods`` field has been removed. Job operations are declared via
    the v2 registration (``Agent.registration``, ``AgentRegistration``) and
    invoked via POST /a2a with action surfaces.
    """

    id: str | None = None
    slug: str
    name: str
    api_path: str
    release_notes_url: str | None = None
    # v1 methods removed; use Agent.registration (AgentRegistration)
    parameters_setup: list[dict[str, Any]] = Field(default_factory=list)
    data_resources: list[DataResourceContract | dict[str, Any]] = Field(
        default_factory=_default_registration_data_resources
    )
    introduction: AgentIntroduction | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Roster text a consumer shows for the agent; omitted when unset.",
    )
    full_description: AgentFullDescription | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Long-form markdown or HTML a consumer shows on the agent detail "
            "page; omitted when unset. The SDK only types and bounds it; the "
            "consumer sanitizes it before rendering."
        ),
    )
    billing_catalog: list[BillingCatalogItem] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Billable SKUs the agent may report consumption for; omitted when "
            "unset. No prices: the owner workspace prices each SKU in Studio."
        ),
    )

    @field_validator("billing_catalog")
    @classmethod
    def check_billing_catalog(
        cls, value: list[BillingCatalogItem] | None
    ) -> list[BillingCatalogItem] | None:
        return validate_billing_catalog(value)


class ServerRegistrationContract(ControllerContract):
    """Minimal schema for server.register details."""

    server_id: str
    url: str
    uri: str
    api_version: str
    controller_version: str | None = None
    environment: str | None = None
    agents: list[AgentRegistrationContract] = Field(default_factory=list)


class JobStartRequest(ContractModel):
    job_context: dict[str, Any]
    job_fields: dict[str, Any] = Field(default_factory=dict)
    encrypted_agent_parameters: str | None = None
    rule_snapshot: RuleCheckpointSnapshot | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class CaseUpdateEvent(ContractModel):
    name: str
    payload: dict[str, Any] = Field(default_factory=dict)
    cost: float = 0.0
    index: int | None = None
    is_final: bool = False


class CaseUpdateRequest(ContractModel):
    answer: dict[str, Any]
    message: str | None = None


class DataResourceListResponse(ContractModel):
    """Structured response shape for DataResource list operations."""

    items: list[dict[str, Any]] = Field(default_factory=list)


class AgentIdentity(ContractModel):
    id: str
    slug: str
    display_name: str


class ProtocolVersions(ContractModel):
    a2ui_version: str
    a2ui_catalog_version: str
    a2a_version: str
    ag_ui_version: str | None = None


class A2ATransport(ContractModel):
    json_rpc: bool = True
    sse: bool = True
    push_notifications: bool = False


class A2AExternalInterop(ContractModel):
    inbound_tasks: bool = False
    outbound_delegation: bool = False


class A2AController(ContractModel):
    agent_card_url: str
    controller_url: str
    transport: A2ATransport = Field(default_factory=A2ATransport)
    external_interop: A2AExternalInterop = Field(default_factory=A2AExternalInterop)


class CaseLaneDefinition(ContractModel):
    id: str
    label: str
    default: bool = False


class ArtifactTypeDefinition(ContractModel):
    type: str
    label: str
    renderer_surface: str | None = None


def _is_none(value: Any) -> bool:
    return value is None


def _is_empty(value: Any) -> bool:
    return not value


def _strip_display_text(value: Any) -> Any:
    """Trim agent-declared display text; blank text declares nothing."""
    if isinstance(value, str):
        return value.strip() or None
    return value


_LABEL_FIELD_HELP = (
    "Short caption a consumer may show instead of one derived from the id. "
    "Plain text; display only, never an authorization input."
)
_DESCRIPTION_FIELD_HELP = (
    "One or two plain-language sentences a consumer may show as help text, "
    "such as a tooltip. Plain text; display only, never an authorization input."
)


class AgentIntroduction(ContractModel):
    """Plain-text roster block a consumer renders before any job exists."""

    tagline: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_LENGTH)
    summary: str = Field(
        min_length=1,
        max_length=DISPLAY_TEXT_MAX_LENGTH,
        description="What the agent does, in one or two sentences.",
    )
    example_goals: list[str] = Field(
        min_length=1,
        max_length=5,
        description="Suggested first requests a consumer may offer verbatim.",
    )
    avatar_url: str | None = Field(default=None, exclude_if=_is_none)

    @field_validator("example_goals")
    @classmethod
    def validate_example_goals(cls, value: list[str]) -> list[str]:
        for goal in value:
            if not goal.strip() or len(goal) > SHORT_TEXT_MAX_LENGTH:
                raise ValueError(
                    "example_goals items must be non-empty and at most "
                    f"{SHORT_TEXT_MAX_LENGTH} characters"
                )
        return value

    @field_validator("avatar_url")
    @classmethod
    def validate_avatar_url(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("https://"):
            raise ValueError("avatar_url must be an https URL")
        return value


class AgentFullDescription(ContractModel):
    """Long-form description a consumer shows on the agent detail page.

    The SDK only types and bounds the content. The consumer sanitizes HTML
    (and the HTML it renders from markdown) before display.
    """

    format: Literal["markdown", "html"] = Field(
        default="markdown", description="Markup of ``content``."
    )
    content: str = Field(
        min_length=1,
        max_length=FULL_DESCRIPTION_MAX_LENGTH,
        description=(
            "Markdown or HTML body, 1 to 100,000 characters, not whitespace "
            "only. Not sanitized by the SDK; the consumer sanitizes it."
        ),
    )

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content must not be whitespace only")
        return value


BillingSku = Annotated[
    str, Field(min_length=1, max_length=64, pattern=BILLING_SKU_PATTERN)
]
BillingUnit = Annotated[str, Field(min_length=1, max_length=32)]


class BillingCatalogItem(ContractModel):
    """One billable SKU an agent declares at registration.

    The catalog carries no prices: the owner workspace prices each SKU in Studio.
    """

    sku: BillingSku = Field(
        description="SKU id: 1 to 64 lowercase letters, digits or underscores."
    )
    unit: BillingUnit = Field(
        description="Unit one quantity counts, such as minute or token (1 to 32)."
    )
    description: str = Field(
        default="", max_length=255, description="Plain text shown with the SKU."
    )


def validate_billing_catalog(
    items: list[BillingCatalogItem] | None,
) -> list[BillingCatalogItem] | None:
    """Reject a billing catalog that declares the same SKU twice."""
    if items is None:
        return None
    seen: set[str] = set()
    for item in items:
        if item.sku in seen:
            raise ValueError(f"billing_catalog declares sku {item.sku!r} twice")
        seen.add(item.sku)
    return items


class BillableConsumption(ContractModel):
    """One billable quantity an agent used for a Studio job."""

    sku: BillingSku = Field(description="SKU declared in the agent billing_catalog.")
    quantity: Decimal = Field(
        gt=0,
        max_digits=BILLING_DECIMAL_MAX_DIGITS,
        decimal_places=BILLING_DECIMAL_PLACES,
        description=(
            "Positive quantity of unit, at most 18 digits with 6 decimal "
            "places; sent as a decimal string."
        ),
    )
    unit: BillingUnit = Field(description="Unit of the quantity.")
    job_id: str = Field(
        min_length=1,
        max_length=BILLING_REFERENCE_MAX_LENGTH,
        description="Studio job the record bills.",
    )
    case_id: str | None = Field(
        default=None,
        max_length=BILLING_REFERENCE_MAX_LENGTH,
        description="Studio case, if any.",
    )
    idempotency_key: str = Field(
        min_length=1,
        max_length=128,
        description=(
            "One key per unit of work and SKU. Studio books a key once; a "
            "resend answers duplicate."
        ),
    )
    agent_cost_usd: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=BILLING_DECIMAL_MAX_DIGITS,
        decimal_places=BILLING_DECIMAL_PLACES,
        description="Optional hint of what the agent paid, in USD. Not billed.",
    )
    description: str | None = Field(
        default=None, max_length=255, description="Short plain text; no personal data."
    )
    occurred_at: AwareDatetime = Field(
        description="When the consumption happened; timezone-aware ISO 8601."
    )

    @field_validator("quantity", "agent_cost_usd")
    @classmethod
    def check_written_decimal_places(cls, value: Decimal | None) -> Decimal | None:
        """Count trailing zeros as Studio does: ``1.5000000`` has 7 places."""
        exponent = None if value is None else value.as_tuple().exponent
        if isinstance(exponent, int) and exponent < -BILLING_DECIMAL_PLACES:
            raise ValueError(
                f"at most {BILLING_DECIMAL_PLACES} decimal places, trailing "
                "zeros included"
            )
        return value


class ConsumptionReport(ContractModel):
    """Body of ``POST /w/<workspace>/api/v1/billing/consumption/``."""

    agent_slug: str = Field(min_length=1, description="Slug of the reporting agent.")
    records: list[BillableConsumption] = Field(
        min_length=1, max_length=BILLING_CONSUMPTION_MAX_RECORDS
    )


class ConsumptionReceipt(ContractModel):
    """Studio's answer for one record of a consumption report."""

    idempotency_key: str
    status: Literal["accepted", "duplicate", "rejected"] = Field(
        description=(
            "accepted: booked. duplicate: the key was received before; nothing "
            "is booked again. rejected: final, do not resend."
        )
    )
    reason: str | None = Field(
        default=None, description="Why a record was rejected, such as unknown_sku."
    )


class ConsumptionReportResponse(ContractModel):
    """Studio's answer to a consumption report: one receipt per record, in order."""

    results: list[ConsumptionReceipt]


class ActionDefinition(ContractModel):
    """Declared metadata for one invokable agent action.

    Consumers authorize, group and filter actions from these fields. They must
    never be inferred from the identifier string: `id` is caller-supplied on
    invocation, so pattern-matching it turns an authorization decision into
    something the caller controls.
    """

    id: str = Field(description="Action identifier used to invoke the action.")
    mutating: bool = Field(
        default=True,
        description=(
            "Whether invoking the action changes agent-side state. "
            "Defaults to True so an undeclared action requires write permission."
        ),
    )
    scope: Literal["workspace", "mission", "job"] = Field(
        default="job",
        description="Context the action operates within.",
    )
    label: str | None = Field(
        default=None,
        max_length=DISPLAY_TEXT_MAX_LENGTH,
        exclude_if=_is_none,
        description=_LABEL_FIELD_HELP,
    )
    description: str | None = Field(
        default=None,
        max_length=DISPLAY_TEXT_MAX_LENGTH,
        exclude_if=_is_none,
        description=_DESCRIPTION_FIELD_HELP,
    )
    kind: Literal["command", "help"] = Field(
        default="command",
        exclude_if=lambda value: value == "command",
        description=(
            "`help` actions propose or check a draft for `target_field` and must "
            "declare `mutating=False`. Omitted when `command`."
        ),
    )
    target_field: str | None = Field(
        default=None,
        exclude_if=_is_none,
        description="Setup field id whose draft a `help` action result fills.",
    )
    dry_run: bool = Field(
        default=False,
        exclude_if=_is_empty,
        description=(
            "Test run defined by outcome: may create temporary agent-side data "
            "and incur model cost, never sends external communication and never "
            "appears in results or sync counts. Omitted when False."
        ),
    )

    @field_validator("id")
    @classmethod
    def validate_id_is_named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("action definitions must have a non-empty id")
        return value

    @field_validator("label", "description", mode="before")
    @classmethod
    def strip_display_text(cls, value: Any) -> Any:
        return _strip_display_text(value)

    @model_validator(mode="after")
    def validate_kind(self) -> ActionDefinition:
        if self.kind == "help" and self.mutating:
            raise ValueError(f"help action {self.id!r} must declare mutating=False")
        if self.target_field is not None and self.kind != "help":
            raise ValueError(
                f"action {self.id!r} declares target_field but is not kind='help'"
            )
        return self


class SurfaceDefinition(ContractModel):
    """Display text for one declared surface.

    `capabilities.surfaces` stays a list of ids, so consumers keep matching
    surfaces by string; a definition only adds human-readable text for one of
    those ids.
    """

    id: str = Field(description="Surface id, as listed in `capabilities.surfaces`.")
    label: str | None = Field(
        default=None,
        max_length=DISPLAY_TEXT_MAX_LENGTH,
        exclude_if=_is_none,
        description=_LABEL_FIELD_HELP,
    )
    description: str | None = Field(
        default=None,
        max_length=DISPLAY_TEXT_MAX_LENGTH,
        exclude_if=_is_none,
        description=_DESCRIPTION_FIELD_HELP,
    )

    @field_validator("id")
    @classmethod
    def validate_id_is_named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("surface definitions must have a non-empty id")
        return value

    @field_validator("label", "description", mode="before")
    @classmethod
    def strip_display_text(cls, value: Any) -> Any:
        return _strip_display_text(value)


class ChatCapability(ContractModel):
    """The agent talks with people: one thread is one job.

    It needs the declared actions `job.start` and `job.message`. The optional
    action `job.message.stop` lets a person stop the running turn.
    """

    max_message_chars: int = Field(
        default=CHAT_DEFAULT_MAX_MESSAGE_CHARS,
        ge=1,
        le=CHAT_MESSAGE_MAX_CHARS,
        description=(
            "The longest message of a person that the agent takes, in characters. "
            "Studio refuses a longer text before it sends it."
        ),
    )
    streams: bool = Field(
        default=True,
        description=(
            "Whether the agent sends `supervaizer.chat.delta` events before the "
            "`supervaizer.chat.message` that ends a reply."
        ),
    )


class AgentCapabilities(ContractModel):
    surfaces: list[str] = Field(default_factory=list)
    surface_definitions: list[SurfaceDefinition] = Field(
        default_factory=list,
        exclude_if=_is_empty,
        description=(
            "Display text for declared surfaces, at most one per id. "
            "Omitted from the serialized registration when empty."
        ),
    )
    actions: list[ActionDefinition] = Field(default_factory=list)
    case_lanes: list[CaseLaneDefinition] = Field(default_factory=list)
    artifact_types: list[ArtifactTypeDefinition] = Field(default_factory=list)
    rule_checkpoints: RuleCheckpointCapability | None = Field(
        default=None, exclude_if=_is_none
    )
    scheduled_start: bool = Field(default=False, exclude_if=lambda value: not value)
    encrypted_job_parameters: bool = Field(
        default=False, strict=True, exclude_if=lambda value: not value
    )
    job_end_report: Literal["sdk", "agent"] | None = Field(
        default=None,
        exclude_if=_is_none,
        description=(
            "How Studio learns that a run of a job ended. 'sdk': start_job_run, or "
            "the SDK pushes a final job_state that a handler answers. 'agent': the "
            "code of the agent pushes it. 3.0.0 will require it with job.start."
        ),
    )
    chat: ChatCapability | None = Field(
        default=None,
        exclude_if=_is_none,
        description=(
            "Set when the agent is a chat agent: Studio shows it as a chat, and "
            "one thread is one job. Omitted from the registration when not set."
        ),
    )

    @field_validator("actions", mode="before")
    @classmethod
    def coerce_action_strings(cls, value: Any) -> Any:
        """Accept the legacy `list[str]` form; a bare id keeps the safe defaults."""
        if not isinstance(value, list):
            return value
        return [{"id": item} if isinstance(item, str) else item for item in value]

    @model_validator(mode="after")
    def validate_surface_definitions(self) -> AgentCapabilities:
        self.surface_definitions = _described_surface_definitions(
            self.surfaces,
            self.surface_definitions,
        )
        _add_rule_checkpoint_resume_action(self)
        _validate_scheduled_start_action(self)
        _validate_job_end_report_action(self)
        _validate_chat_actions(self)
        if self.encrypted_job_parameters and not any(
            action.id == "job.start" for action in self.actions
        ):
            raise ValueError(
                "capabilities.encrypted_job_parameters requires a declared job.start action"
            )
        return self


class PresentationLabel(ContractModel):
    """Agent-defined singular and plural labels for one Studio entity."""

    singular: str = Field(max_length=SHORT_TEXT_MAX_LENGTH)
    plural: str = Field(max_length=SHORT_TEXT_MAX_LENGTH)

    @field_validator("singular", "plural", mode="before")
    @classmethod
    def strip_label(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("presentation labels must not be blank")
        return value


class AgentPresentationLabels(ContractModel):
    """Optional labels for the four protocol entities shown in Studio."""

    mission: PresentationLabel | None = Field(default=None, exclude_if=_is_none)
    job: PresentationLabel | None = Field(default=None, exclude_if=_is_none)
    case: PresentationLabel | None = Field(default=None, exclude_if=_is_none)
    step: PresentationLabel | None = Field(default=None, exclude_if=_is_none)


class CollectionPresentation(ContractModel):
    """Views and layouts that Studio may offer for a job's case collection."""

    views: list[Literal["board", "list", "calendar"]] = Field(default_factory=list)
    default_view: Literal["board", "list", "calendar"] | None = Field(
        default=None, exclude_if=_is_none
    )
    layouts: list[Literal["horizontal", "vertical", "deliverables", "dialog"]] = Field(
        default_factory=list
    )
    default_layout: (
        Literal["horizontal", "vertical", "deliverables", "dialog"] | None
    ) = Field(default=None, exclude_if=_is_none)

    @model_validator(mode="after")
    def validate_defaults_are_available(self) -> CollectionPresentation:
        if self.default_view is not None and self.default_view not in self.views:
            raise ValueError(
                "presentation.collection.default_view must be listed in views"
            )
        if self.default_layout is not None and self.default_layout not in self.layouts:
            raise ValueError(
                "presentation.collection.default_layout must be listed in layouts"
            )
        return self


class CasePresentation(ContractModel):
    """Layouts that Studio may offer for an individual case's steps."""

    layouts: list[Literal["horizontal", "vertical"]] = Field(default_factory=list)
    default_layout: Literal["horizontal", "vertical"] | None = Field(
        default=None, exclude_if=_is_none
    )

    @model_validator(mode="after")
    def validate_default_is_available(self) -> CasePresentation:
        if self.default_layout is not None and self.default_layout not in self.layouts:
            raise ValueError(
                "presentation.case.default_layout must be listed in layouts"
            )
        return self


class BasicPresentation(ContractModel):
    """A2UI surfaces that replace the matching Basic Studio views."""

    job_surface: str | None = Field(default=None, exclude_if=_is_none)
    case_collection_surface: str | None = Field(default=None, exclude_if=_is_none)
    case_surface: str | None = Field(default=None, exclude_if=_is_none)
    row_actions: list[str] = Field(default_factory=list, exclude_if=_is_empty)

    @field_validator("job_surface", "case_collection_surface", "case_surface")
    @classmethod
    def require_named_surface(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("presentation surface ids must not be blank")
        return value


class AgentPresentation(ContractModel):
    """How Studio presents an agent's work to Basic and Full users."""

    labels: AgentPresentationLabels | None = Field(default=None, exclude_if=_is_none)
    collection: CollectionPresentation | None = Field(default=None, exclude_if=_is_none)
    case: CasePresentation | None = Field(default=None, exclude_if=_is_none)
    basic: BasicPresentation | None = Field(default=None, exclude_if=_is_none)


def _described_surface_definitions(
    surfaces: list[str],
    definitions: list[SurfaceDefinition],
) -> list[SurfaceDefinition]:
    """Validate and retain definitions that contain display text."""
    declared = set(surfaces)
    described: set[str] = set()
    with_text: list[SurfaceDefinition] = []
    for definition in definitions:
        if definition.id not in declared:
            raise ValueError(
                f"surface_definitions describes undeclared surface {definition.id!r}"
            )
        if definition.id in described:
            raise ValueError(
                f"surface_definitions describes surface {definition.id!r} twice"
            )
        described.add(definition.id)
        if definition.label is not None or definition.description is not None:
            with_text.append(definition)
    return with_text


def _add_rule_checkpoint_resume_action(capabilities: AgentCapabilities) -> None:
    """Add the required checkpoint resume action when it is not declared."""
    if capabilities.rule_checkpoints is not None and not any(
        action.id == RULE_CHECKPOINT_RESUME_ACTION for action in capabilities.actions
    ):
        capabilities.actions.append(
            ActionDefinition(
                id=RULE_CHECKPOINT_RESUME_ACTION,
                mutating=True,
                scope="job",
            )
        )


def _validate_scheduled_start_action(capabilities: AgentCapabilities) -> None:
    """Require the start action when scheduled starts are enabled."""
    if capabilities.scheduled_start and not any(
        action.id == "job.start" for action in capabilities.actions
    ):
        raise ValueError(
            "capabilities.scheduled_start requires a declared job.start action"
        )


def _validate_job_end_report_action(capabilities: AgentCapabilities) -> None:
    """Require the start action when the agent says how its runs end."""
    if capabilities.job_end_report and not any(
        action.id == "job.start" for action in capabilities.actions
    ):
        raise ValueError(
            "capabilities.job_end_report requires a declared job.start action"
        )


def _validate_chat_actions(capabilities: AgentCapabilities) -> None:
    """Require the actions that a chat needs: a thread starts and takes messages."""
    if capabilities.chat is None:
        return
    declared = {action.id for action in capabilities.actions}
    missing = [
        action
        for action in ("job.start", CHAT_MESSAGE_ACTION)
        if action not in declared
    ]
    if missing:
        raise ValueError(
            "capabilities.chat requires the declared actions job.start and "
            f"{CHAT_MESSAGE_ACTION}; missing: {', '.join(missing)}"
        )


class RuleCheckpointCapability(ContractModel):
    """Opt-in support for Studio before/after rule checkpoints."""

    version: Literal[1] = 1
    phases: list[Literal["before", "after"]]
    secret_refs: list[str] = Field(default_factory=list)

    @field_validator("phases")
    @classmethod
    def validate_phases(
        cls, value: list[Literal["before", "after"]]
    ) -> list[Literal["before", "after"]]:
        if not value:
            raise ValueError("rule_checkpoints.phases must declare at least one phase")
        if len(value) != len(set(value)):
            raise ValueError("rule_checkpoints.phases must not contain duplicates")
        return value

    @field_validator("secret_refs")
    @classmethod
    def validate_secret_refs(cls, value: list[str]) -> list[str]:
        allowed_prefixes = (
            "job.fields.",
            "case.metadata.",
            "step.payload.",
            "context.",
        )
        if len(value) != len(set(value)):
            raise ValueError("rule_checkpoints.secret_refs must not contain duplicates")
        if any(not reference.startswith(allowed_prefixes) for reference in value):
            raise ValueError("rule_checkpoints.secret_refs contains an invalid path")
        return value


class RuleCheckpointSnapshot(ContractModel):
    """Opaque frozen rule snapshot supplied by Studio for one governed job."""

    hash: str
    checkpoint_url: str
    version: Literal[1]
    checkpoint_token: str = Field(repr=False)


class RuleCheckpointRequest(ContractModel):
    occurrence_id: str
    phase: Literal["before", "after"]
    snapshot_hash: str
    job_id: str
    case_id: str
    step_id: str
    context: dict[str, Any]
    secret_refs: list[str] = Field(default_factory=list)


class RuleCheckpointResponse(ContractModel):
    checkpoint_id: str
    status: Literal["allow", "pause", "stop"]
    snapshot_hash: str
    input_hash: str


class RuleCheckpointResume(ContractModel):
    checkpoint_id: str
    job_id: str
    case_id: str
    # Set by the controller from the A2A request, like job_id and case_id.
    agent_slug: str
    occurrence_id: str
    phase: Literal["before", "after"]
    # A resume settles a paused checkpoint, so "pause" is not a decision.
    status: Literal["allow", "stop"]
    snapshot_hash: str
    input_hash: str
    decision_id: str


class ActionMethod(ContractModel):
    method: str
    params: dict[str, Any] = Field(default_factory=dict)
    description: str | None = None
    is_async: bool = False
    timeout: int | None = 600


class ActionMethods(ContractModel):
    refresh: ActionMethod | None = None
    custom: dict[str, ActionMethod] = Field(default_factory=dict)

    @field_validator("custom")
    @classmethod
    def validate_custom_method_names(
        cls, value: dict[str, ActionMethod]
    ) -> dict[str, ActionMethod]:
        for name in value:
            if not _AGENT_CUSTOM_METHOD_KEY_RE.fullmatch(name):
                raise ValueError(
                    "agent custom method keys may only contain letters, numbers, "
                    "underscores, and hyphens"
                )
        return value

    @property
    def action_ids(self) -> list[str]:
        actions: list[str] = []
        if self.refresh is not None:
            actions.append(AGENT_REFRESH_ACTION)
        actions.extend(f"{AGENT_CUSTOM_ACTION_PREFIX}{name}" for name in self.custom)
        return actions

    def method_for_action(self, action: str) -> ActionMethod | None:
        if action == AGENT_REFRESH_ACTION:
            return self.refresh
        if action.startswith(AGENT_CUSTOM_ACTION_PREFIX):
            return self.custom.get(action.removeprefix(AGENT_CUSTOM_ACTION_PREFIX))
        return None


class JobSyncPolicy(ContractModel):
    action: str = "job.sync"
    supported_statuses: list[str] = Field(default_factory=list)

    @field_validator("action")
    @classmethod
    def validate_action_is_named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("job sync policy action must be a non-empty action id")
        return value


class JobSetupPolicy(ContractModel):
    """Generic agent-declared job setup actions."""

    preview_action: str = "job.start.preview"
    start_action: str = "job.start"
    submit_action: str = "step.awaiting.submit"
    action_scopes: list[Literal["workspace", "job", "case", "step"]] = Field(
        default_factory=list
    )
    # dict first, left to right: a dict passes through untouched (compat); a
    # SetupPlan instance is kept typed. Smart-mode unions would coerce dicts.
    plan: dict[str, Any] | SetupPlan | None = Field(
        default=None, union_mode="left_to_right"
    )

    @field_validator("preview_action", "start_action", "submit_action")
    @classmethod
    def validate_action_is_named(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("job setup policy actions must be non-empty action ids")
        return value


class JobPolicy(ContractModel):
    default_timeout_seconds: int | None = None
    offline_start_policy: Literal["block"] = "block"
    offline_running_policy: Literal["fail_in_studio"] = "fail_in_studio"
    sync: JobSyncPolicy | None = None
    setup: JobSetupPolicy | None = None


class ResourceDisplayDefinition(ContractModel):
    title_field: str | None = None
    columns: list[str] = Field(default_factory=list)
    search_fields: list[str] = Field(default_factory=list)


class ResourceFieldOptionsSource(ContractModel):
    type: Literal["resource"] = "resource"
    resource: str
    value_field: str = "id"
    label_field: str | None = None


class FieldOption(ContractModel):
    """One selectable choice. Bare strings are rejected so labels stay explicit."""

    value: str
    label: str


class FieldDependsOn(ContractModel):
    """Activate a field only while a parent field holds one of the listed values."""

    model_config = {
        "validate_by_name": True,
        "validate_by_alias": True,
        "serialize_by_alias": True,
    }

    field: str = Field(description="Parent field id; parents may chain.")
    in_: list[str] = Field(
        alias="in",
        description="Stringified parent values that activate this field.",
    )


class FieldValidation(ContractModel):
    """Rules a consumer enforces before submit. Each rule must fit the field type."""

    min_length: int | None = Field(default=None, ge=0, exclude_if=_is_none)
    max_length: int | None = Field(default=None, ge=0, exclude_if=_is_none)
    pattern: str | None = Field(
        default=None,
        exclude_if=_is_none,
        description="Regular expression, ECMAScript-safe subset.",
    )
    min: float | None = Field(default=None, exclude_if=_is_none)
    max: float | None = Field(default=None, exclude_if=_is_none)
    min_items: int | None = Field(default=None, ge=0, exclude_if=_is_none)
    max_items: int | None = Field(default=None, ge=0, exclude_if=_is_none)
    message: str | None = Field(
        default=None,
        exclude_if=_is_none,
        description="Shown instead of the generic validation error.",
    )


_STRING_FIELD_RULES = frozenset({"min_length", "max_length", "pattern"})
_NUMBER_FIELD_RULES = frozenset({"min", "max"})
_LIST_FIELD_RULES = frozenset({"min_items", "max_items"})
_FIELD_TYPE_RULES: dict[str, frozenset[str]] = {
    "string": _STRING_FIELD_RULES,
    "text": _STRING_FIELD_RULES,
    "integer": _NUMBER_FIELD_RULES,
    "number": _NUMBER_FIELD_RULES,
    "multi_select": _LIST_FIELD_RULES,
    "list": _LIST_FIELD_RULES,
    "boolean": frozenset(),
    "date": frozenset(),
    "select": frozenset(),
    "resource_ref": frozenset(),
    "file": frozenset(),
}


def _reject_bare_string_options(value: Any) -> Any:
    if isinstance(value, list) and any(isinstance(item, str) for item in value):
        raise ValueError("options must be {value, label} objects, not bare strings")
    return value


_FieldOptions = Annotated[
    list[FieldOption] | None, BeforeValidator(_reject_bare_string_options)
]


def _validate_field_rules(field: Any) -> None:
    """Shared checks for setup, awaiting and resource field definitions."""
    _validate_field_layout(field)
    _validate_field_validation(field)


def _validate_field_layout(field: Any) -> None:
    """Validate multiline and list-field shape requirements."""
    if field.min_rows is not None and not field.multiline:
        raise ValueError(f"field {field.id!r} sets min_rows without multiline")
    if field.type == "list":
        if not field.item_fields:
            raise ValueError(f"field {field.id!r} of type 'list' requires item_fields")
        nested = [item.id for item in field.item_fields if item.type == "list"]
        if nested:
            raise ValueError(
                f"field {field.id!r}: item fields {nested} cannot be of type 'list'"
            )
    elif field.item_fields is not None:
        raise ValueError(
            f"field {field.id!r} declares item_fields but is not of type 'list'"
        )


def _validate_field_validation(field: Any) -> None:
    """Validate rule compatibility with the rendered field type."""
    if field.validation is None:
        return
    # Unknown types render as string, so they take the string rules.
    allowed = _FIELD_TYPE_RULES.get(field.type, _STRING_FIELD_RULES)
    unfit = sorted(
        name
        for name in FieldValidation.model_fields
        if name != "message"
        and getattr(field.validation, name) is not None
        and name not in allowed
    )
    if unfit:
        raise ValueError(
            f"field {field.id!r} of type {field.type!r} does not accept "
            f"validation rules {unfit}"
        )


class SetupFieldDefinition(ContractModel):
    """One input a consumer renders during guided setup.

    Known types: string, text, boolean, integer, number, date, select,
    multi_select, resource_ref, file, list. Unknown types render as string.
    A `list` field declares `item_fields` (one nesting level) and its value is
    a list of dicts keyed by item field id, never free text.
    """

    id: str
    label: str
    type: str = "string"
    item_fields: list[SetupFieldDefinition] | None = Field(
        default=None, exclude_if=_is_none
    )
    required: bool = False
    default: Any | None = Field(default=None, exclude_if=_is_none)
    description: str | None = Field(
        default=None, max_length=DISPLAY_TEXT_MAX_LENGTH, exclude_if=_is_none
    )
    placeholder: str | None = Field(default=None, exclude_if=_is_none)
    multiline: bool = Field(default=False, exclude_if=_is_empty)
    min_rows: int | None = Field(default=None, ge=1, exclude_if=_is_none)
    options: _FieldOptions = Field(default=None, exclude_if=_is_none)
    options_source: ResourceFieldOptionsSource | None = Field(
        default=None, exclude_if=_is_none
    )
    depends_on: FieldDependsOn | None = Field(default=None, exclude_if=_is_none)
    validation: FieldValidation | None = Field(default=None, exclude_if=_is_none)

    @model_validator(mode="after")
    def validate_rules(self) -> SetupFieldDefinition:
        _validate_field_rules(self)
        return self


class CostEstimate(ContractModel):
    """A cost range or an explicit unknown, never a single number."""

    status: Literal["estimated", "unknown"]
    unit: str | None = Field(
        default=None,
        exclude_if=_is_none,
        description="Free label shown verbatim, such as USD, tokens or credits.",
    )
    min: float | None = Field(default=None, ge=0, exclude_if=_is_none)
    max: float | None = Field(default=None, ge=0, exclude_if=_is_none)
    basis: str | None = Field(
        default=None,
        max_length=DISPLAY_TEXT_MAX_LENGTH,
        exclude_if=_is_none,
        description="Plain text, for example 'for 50 responses'.",
    )

    @model_validator(mode="after")
    def validate_range(self) -> CostEstimate:
        if self.status == "unknown":
            if (self.unit, self.min, self.max) != (None, None, None):
                raise ValueError(
                    "cost estimate with status 'unknown' must not set unit, min or max"
                )
            return self
        if self.unit is None or self.min is None or self.max is None:
            raise ValueError("estimated cost requires unit, min and max")
        if self.max < self.min:
            raise ValueError("cost estimate max must be >= min")
        return self


class SetupStep(ContractModel):
    id: str
    title: str = Field(max_length=SHORT_TEXT_MAX_LENGTH)
    description: str | None = Field(
        default=None, max_length=DISPLAY_TEXT_MAX_LENGTH, exclude_if=_is_none
    )
    status: Literal["pending", "awaiting", "done", "skipped"] = "pending"
    fields: list[SetupFieldDefinition] = Field(default_factory=list)
    help_actions: list[str] = Field(
        default_factory=list,
        exclude_if=_is_empty,
        description="Ids of actions declared with kind='help' in the registration.",
    )


class SetupPlan(ContractModel):
    """Typed setup plan; serializes to `confirmation_required` and `steps[]`."""

    confirmation_required: bool = True
    steps: list[SetupStep] = Field(default_factory=list)
    cost_estimate: CostEstimate | None = Field(default=None, exclude_if=_is_none)

    @field_validator("steps")
    @classmethod
    def validate_step_ids_unique(cls, value: list[SetupStep]) -> list[SetupStep]:
        ids = [step.id for step in value]
        duplicates = sorted({step_id for step_id in ids if ids.count(step_id) > 1})
        if duplicates:
            raise ValueError(f"setup plan step ids must be unique: {duplicates}")
        return value


class ResourceFieldDefinition(ContractModel):
    id: str
    label: str
    type: str = "string"
    required: bool = False
    read_only: bool = False
    multiline: bool = False
    options_source: ResourceFieldOptionsSource | None = None
    item_fields: list[SetupFieldDefinition] | None = Field(
        default=None, exclude_if=_is_none
    )
    default: Any | None = Field(default=None, exclude_if=_is_none)
    description: str | None = Field(
        default=None, max_length=DISPLAY_TEXT_MAX_LENGTH, exclude_if=_is_none
    )
    placeholder: str | None = Field(default=None, exclude_if=_is_none)
    min_rows: int | None = Field(default=None, ge=1, exclude_if=_is_none)
    options: _FieldOptions = Field(default=None, exclude_if=_is_none)
    depends_on: FieldDependsOn | None = Field(default=None, exclude_if=_is_none)
    validation: FieldValidation | None = Field(default=None, exclude_if=_is_none)

    @model_validator(mode="after")
    def validate_rules(self) -> ResourceFieldDefinition:
        _validate_field_rules(self)
        return self


class A2UISubmitDefinition(ContractModel):
    action: str
    label: str | None = None


class A2UIResourceImportColumn(ContractModel):
    id: str
    label: str | None = None
    type: str = "string"
    required: bool = False


def _default_resource_import_formats() -> list[Literal["csv", "xlsx"]]:
    return ["csv"]


class A2UIResourceImportDocument(ContractModel):
    """A2UI-shaped resource import surface consumed by Studio."""

    type: Literal["ResourceImport"] = "ResourceImport"
    id: str
    title: str
    resource: str
    accepted_formats: list[Literal["csv", "xlsx"]] = Field(
        default_factory=_default_resource_import_formats
    )
    fields: list[ResourceFieldDefinition] = Field(default_factory=list)
    columns: list[A2UIResourceImportColumn] = Field(default_factory=list)
    submit: A2UISubmitDefinition
    state: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_import_shape(self) -> A2UIResourceImportDocument:
        if not self.columns and "csv" in self.accepted_formats:
            raise ValueError(
                "ResourceImport documents that accept csv must declare columns"
            )
        return self


class MountedResourceViewDefinition(ContractModel):
    """Agent override that mounts an A2UI surface on a full resource view."""

    view: str = Field(
        description="Generated resource view replaced by the mount (e.g. import, edit)."
    )
    surface: str = Field(
        description="Registered A2UI surface id served for this resource view."
    )


class ResourceDefinition(ContractModel):
    id: str
    label: str
    auto_surface: bool = False
    scope: Literal["workspace", "mission", "job"] = "workspace"
    requires_context: list[str] = Field(default_factory=lambda: ["workspace.id"])
    operations: list[str] = Field(default_factory=list)
    display: ResourceDisplayDefinition | None = None
    fields: list[ResourceFieldDefinition] = Field(default_factory=list)
    mounted_views: list[MountedResourceViewDefinition] = Field(default_factory=list)


class DatasetDefinition(ContractModel):
    id: str
    label: str
    auto_surface: bool = False
    scope: Literal["workspace", "mission", "job"] = "workspace"
    display: ResourceDisplayDefinition | None = None


def _require_unique_ids(ids: Iterable[str], what: str) -> None:
    seen: set[str] = set()
    for item_id in ids:
        if item_id in seen:
            raise ValueError(f"Duplicate {what} id {item_id!r}")
        seen.add(item_id)


class DashboardWidgetDataRef(ContractModel):
    mode: Literal["ref", "action", "inline"] = "ref"
    datasetId: str | None = None
    action: str | None = None
    input: dict[str, Any] = Field(default_factory=dict)
    values: list[dict[str, Any]] | dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_ref_target(self) -> DashboardWidgetDataRef:
        if self.mode == "ref" and not self.datasetId:
            raise ValueError("Dashboard dataset refs require datasetId")
        if self.mode == "action" and not self.action:
            raise ValueError("Dashboard action data refs require action")
        if self.mode == "inline" and self.values is None:
            raise ValueError("Dashboard inline data refs require values")
        return self


class DashboardWidgetVisualization(ContractModel):
    type: Literal["table", "metric", "vega-lite", "custom"] = "table"
    spec: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_spec(self) -> DashboardWidgetVisualization:
        if self.type == "vega-lite" and self.spec is None:
            raise ValueError("Vega-Lite dashboard widgets require visualization.spec")
        return self


class DashboardWidgetDefinition(ContractModel):
    """One graph or metric an agent can send to Studio.

    Studio lists the widgets of a registration as a catalog and keeps the
    show/hide choice. ``id`` equals the id of the runtime Dashboard item and
    ``kind`` selects its namespace (chart: widgets, table: datasets, metric:
    dataset metrics). The three optional catalog fields are omitted from the
    payload when unset; Studio reads an absent ``kind`` as ``chart``.
    """

    id: str
    title: str
    description: str | None = Field(default=None, exclude_if=_is_none)
    kind: Literal["chart", "table", "metric"] | None = Field(
        default=None, exclude_if=_is_none
    )
    default_visible: bool | None = Field(default=None, exclude_if=_is_none)
    data: DashboardWidgetDataRef | None = None
    layout: dict[str, Any] = Field(default_factory=dict)
    visualization: DashboardWidgetVisualization = Field(
        default_factory=DashboardWidgetVisualization
    )


class DashboardDefinition(ContractModel):
    id: str
    label: str
    surface: str = "mission.analytics"
    widgets: list[DashboardWidgetDefinition] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_widget_ids(self) -> DashboardDefinition:
        _require_unique_ids(
            (f"{widget.kind or 'chart'}:{widget.id}" for widget in self.widgets),
            f"dashboard {self.id!r} widget",
        )
        return self


class WorkspaceBindingExistingDefinition(ContractModel):
    action: str = WORKSPACE_BINDING_OPTIONS_ACTION
    value_field: str = "agent_workspace_ref"
    label_field: str = "display_name"


class WorkspaceBindingCreateDefinition(ContractModel):
    surface: str = WORKSPACE_BINDING_CREATE_SURFACE
    action: str = WORKSPACE_BINDING_CREATE_ACTION
    fields: list[ResourceFieldDefinition] = Field(default_factory=list)


class WorkspaceBindingDefinition(ContractModel):
    required: bool = False
    modes: list[Literal["bind_existing", "create_and_bind"]] = Field(
        default_factory=list
    )
    reference_label: str = "Agent workspace reference"
    reference_help: str = (
        "Select or create the agent-side record this Studio workspace may access."
    )
    reference_placeholder: str = "Example: workspace-prod"
    existing: WorkspaceBindingExistingDefinition | None = None
    create: WorkspaceBindingCreateDefinition | None = None

    @model_validator(mode="after")
    def validate_modes(self) -> WorkspaceBindingDefinition:
        if self.required and not self.modes:
            raise ValueError("workspace_binding.required requires at least one mode")
        if "bind_existing" in self.modes and self.existing is None:
            self.existing = WorkspaceBindingExistingDefinition()
        if "create_and_bind" in self.modes and self.create is None:
            self.create = WorkspaceBindingCreateDefinition()
        return self


class AgentRegistration(ContractModel):
    supervaizer_contract_version: Literal[2] = SUPERVAIZER_CONTRACT_VERSION
    agent: AgentIdentity
    versions: ProtocolVersions
    a2a: A2AController
    capabilities: AgentCapabilities = Field(default_factory=AgentCapabilities)
    presentation: AgentPresentation | None = Field(default=None, exclude_if=_is_none)
    job_policy: JobPolicy = Field(default_factory=JobPolicy)
    resources: list[ResourceDefinition] = Field(default_factory=list)
    datasets: list[DatasetDefinition] = Field(default_factory=list)
    dashboards: list[DashboardDefinition] = Field(default_factory=list)
    workspace_binding: WorkspaceBindingDefinition | None = None

    @model_validator(mode="after")
    def validate_unique_dashboard_ids(self) -> AgentRegistration:
        _require_unique_ids(
            (dashboard.id for dashboard in self.dashboards), "dashboard"
        )
        return self

    @model_validator(mode="after")
    def validate_unique_catalog_keys(self) -> AgentRegistration:
        """Studio keys a show/hide choice on surface, kind, and widget id.

        An omitted kind is chart, the same default Studio applies. The same
        id on another surface, or the same id with another kind, is a
        different choice.
        """
        _require_unique_ids(
            (
                f"{dashboard.surface}:{widget.kind or 'chart'}:{widget.id}"
                for dashboard in self.dashboards
                for widget in dashboard.widgets
            ),
            "catalog",
        )
        return self

    @model_validator(mode="after")
    def validate_setup_plan_help_actions(
        self,
    ) -> AgentRegistration:
        """A step's help_actions must be declared actions with kind='help'.

        Checked on the assembled registration, where derived and declared
        actions are already merged, not on the step model alone.
        """
        self._validate_presentation_surfaces()
        setup = self.job_policy.setup
        if setup is None or not isinstance(setup.plan, SetupPlan):
            return self
        help_ids = {a.id for a in self.capabilities.actions if a.kind == "help"}
        for step in setup.plan.steps:
            for action_id in step.help_actions:
                if action_id not in help_ids:
                    raise ValueError(
                        f"setup step {step.id!r} references help action "
                        f"{action_id!r}, which is not declared in "
                        "capabilities.actions with kind='help'"
                    )
        return self

    def _validate_presentation_surfaces(self) -> None:
        basic = self.presentation.basic if self.presentation is not None else None
        if basic is None:
            return
        job_actions = {
            action.id for action in self.capabilities.actions if action.scope == "job"
        }
        if set(basic.row_actions) - job_actions:
            raise ValueError(
                "presentation.basic.row_actions must reference declared job-scoped actions"
            )
        declared = set(self.capabilities.surfaces)
        for surface in (
            basic.job_surface,
            basic.case_collection_surface,
            basic.case_surface,
        ):
            if surface is not None and surface not in declared:
                raise ValueError(
                    f"presentation.basic references undeclared surface {surface!r}"
                )


def build_agent_registration(
    *,
    agent_slug: str,
    display_name: str,
    a2ui_catalog_version: str,
    agent_id: str | None = None,
    agent_card_url: str | None = None,
    controller_url: str = "/a2a",
    surfaces: Iterable[str | SurfaceDefinition | dict[str, Any]] = (),
    actions: Iterable[str | ActionDefinition | dict[str, Any]] = (),
    resources: Iterable[ResourceDefinition | dict[str, Any]] = (),
    datasets: Iterable[DatasetDefinition | dict[str, Any]] = (),
    dashboards: Iterable[DashboardDefinition | dict[str, Any]] = (),
    workspace_binding: WorkspaceBindingDefinition | dict[str, Any] | None = None,
    agent_methods: ActionMethods | dict[str, Any] | None = None,
    case_lanes: Iterable[CaseLaneDefinition | dict[str, Any]] = (),
    artifact_types: Iterable[ArtifactTypeDefinition | dict[str, Any]] = (),
    rule_checkpoints: RuleCheckpointCapability | dict[str, Any] | None = None,
    scheduled_start: bool = False,
    encrypted_job_parameters: bool = False,
    job_end_report: Literal["sdk", "agent"] | None = None,
    chat: ChatCapability | dict[str, Any] | None = None,
    presentation: AgentPresentation | dict[str, Any] | None = None,
    job_policy: JobPolicy | dict[str, Any] | None = None,
    a2ui_version: str = SUPERVAIZER_A2UI_VERSION,
    a2a_version: str = SUPERVAIZER_A2A_VERSION,
    ag_ui_version: str | None = None,
    a2a_transport: A2ATransport | dict[str, Any] | None = None,
    a2a_external_interop: A2AExternalInterop | dict[str, Any] | None = None,
) -> AgentRegistration:
    """Build and validate a Supervaizer v2 registration from SDK primitives.

    ``agent_slug`` must equal ``Agent.slug``. ``agent_id`` defaults to the slug,
    ``controller_url`` to the ``/a2a`` route every controller serves, and
    ``agent_card_url`` to the unversioned Agent Card route for the slug.
    """
    if agent_id is None:
        agent_id = agent_slug
    if agent_card_url is None:
        # ponytail: unversioned card route, the builder does not know the agent
        # version; pass agent_card_url to advertise the versioned route.
        agent_card_url = f"/.well-known/agents/{agent_slug}_agent.json"
    resource_definitions = _contract_list(resources, ResourceDefinition)
    dataset_definitions = _contract_list(datasets, DatasetDefinition)
    dashboard_definitions = _contract_list(dashboards, DashboardDefinition)
    workspace_binding_definition = _workspace_binding(workspace_binding)
    agent_method_definitions = _agent_methods(agent_methods)
    job_policy_definition = _job_policy(job_policy)
    presentation_definition = _contract_or_none(presentation, AgentPresentation)
    declared_surface_ids, surface_definitions = _split_surface_declarations(surfaces)

    capability_surfaces = _unique_strings([
        *declared_surface_ids,
        *_auto_resource_surface_ids(resource_definitions),
        *_auto_dataset_surface_ids(dataset_definitions),
        *_dashboard_surface_ids(dashboard_definitions),
        *_workspace_binding_surface_ids(workspace_binding_definition),
    ])
    capability_actions = _merge_actions(
        declared=actions,
        derived=[
            *_resource_actions(resource_definitions),
            *_dataset_actions(dataset_definitions),
            *_job_sync_actions(job_policy_definition),
            *_job_setup_actions(job_policy_definition),
            *_workspace_binding_actions(workspace_binding_definition),
            *_agent_method_actions(agent_method_definitions),
        ],
    )

    return AgentRegistration(
        agent=AgentIdentity(
            id=agent_id,
            slug=agent_slug,
            display_name=display_name,
        ),
        versions=ProtocolVersions(
            a2ui_version=a2ui_version,
            a2ui_catalog_version=a2ui_catalog_version,
            a2a_version=a2a_version,
            ag_ui_version=ag_ui_version,
        ),
        a2a=A2AController(
            agent_card_url=agent_card_url,
            controller_url=controller_url,
            transport=_contract_or_default(a2a_transport, A2ATransport),
            external_interop=_contract_or_default(
                a2a_external_interop,
                A2AExternalInterop,
            ),
        ),
        capabilities=AgentCapabilities(
            surfaces=capability_surfaces,
            surface_definitions=surface_definitions,
            actions=capability_actions,
            case_lanes=_contract_list(case_lanes, CaseLaneDefinition),
            artifact_types=_contract_list(artifact_types, ArtifactTypeDefinition),
            rule_checkpoints=_contract_or_none(
                rule_checkpoints, RuleCheckpointCapability
            ),
            scheduled_start=scheduled_start,
            encrypted_job_parameters=encrypted_job_parameters,
            job_end_report=job_end_report,
            chat=_contract_or_none(chat, ChatCapability),
        ),
        presentation=presentation_definition,
        job_policy=job_policy_definition,
        resources=resource_definitions,
        datasets=dataset_definitions,
        dashboards=dashboard_definitions,
        workspace_binding=workspace_binding_definition,
    )


def _contract_list[ContractModelT: ContractModel](
    values: Iterable[ContractModelT | dict[str, Any]],
    model: type[ContractModelT],
) -> list[ContractModelT]:
    return [
        value if isinstance(value, model) else model.model_validate(value)
        for value in values
    ]


def _contract_or_default[ContractModelT: ContractModel](
    value: ContractModelT | dict[str, Any] | None,
    model: type[ContractModelT],
) -> ContractModelT:
    if value is None:
        return model()
    return value if isinstance(value, model) else model.model_validate(value)


def _contract_or_none[ContractModelT: ContractModel](
    value: ContractModelT | dict[str, Any] | None,
    model: type[ContractModelT],
) -> ContractModelT | None:
    if value is None:
        return None
    return value if isinstance(value, model) else model.model_validate(value)


def _job_policy(value: JobPolicy | dict[str, Any] | None) -> JobPolicy:
    return _contract_or_default(value, JobPolicy)


def _workspace_binding(
    value: WorkspaceBindingDefinition | dict[str, Any] | None,
) -> WorkspaceBindingDefinition | None:
    return _contract_or_none(value, WorkspaceBindingDefinition)


def _agent_methods(
    value: ActionMethods | dict[str, Any] | None,
) -> ActionMethods | None:
    return _contract_or_none(value, ActionMethods)


def _unique_strings(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _split_surface_declarations(
    declared: Iterable[str | SurfaceDefinition | dict[str, Any]],
) -> tuple[list[str], list[SurfaceDefinition]]:
    """Split declared surfaces into ids and the definitions that carry display text.

    A bare id string declares no text and passes through unchanged, so a
    string-only declaration serializes exactly as before. The first definition
    with text for an id wins.
    """
    ids: list[str] = []
    definitions: dict[str, SurfaceDefinition] = {}
    for entry in declared:
        if isinstance(entry, str):
            ids.append(entry)
            continue
        definition = (
            entry
            if isinstance(entry, SurfaceDefinition)
            else SurfaceDefinition.model_validate(entry)
        )
        ids.append(definition.id)
        has_text = definition.label is not None or definition.description is not None
        if has_text:
            definitions.setdefault(definition.id, definition)
    return ids, list(definitions.values())


def _auto_resource_surface_ids(resources: Iterable[ResourceDefinition]) -> list[str]:
    return [
        f"mission.agent.resource.{resource.id}"
        for resource in resources
        if resource.auto_surface
    ]


def _auto_dataset_surface_ids(datasets: Iterable[DatasetDefinition]) -> list[str]:
    return [
        f"mission.agent.dataset.{dataset.id}"
        for dataset in datasets
        if dataset.auto_surface
    ]


def _dashboard_surface_ids(dashboards: Iterable[DashboardDefinition]) -> list[str]:
    return [dashboard.surface for dashboard in dashboards]


def _resource_actions(
    resources: Iterable[ResourceDefinition],
) -> list[ActionDefinition]:
    # Resource operations are freeform ids, so mutability cannot be derived from
    # them: declare the action explicitly in `actions` to mark one read-only.
    return [
        ActionDefinition(
            id=f"resource.{resource.id}.{operation}",
            mutating=True,
            scope=resource.scope,
        )
        for resource in resources
        for operation in resource.operations
    ]


def _dataset_actions(
    datasets: Iterable[DatasetDefinition],
) -> list[ActionDefinition]:
    return [
        ActionDefinition(
            id=f"dataset.{dataset.id}.query",
            mutating=False,
            scope=dataset.scope,
        )
        for dataset in datasets
    ]


def _job_sync_actions(job_policy: JobPolicy) -> list[ActionDefinition]:
    if job_policy.sync is None:
        return []
    return [ActionDefinition(id=job_policy.sync.action, mutating=True, scope="job")]


def _job_setup_actions(job_policy: JobPolicy) -> list[ActionDefinition]:
    setup = job_policy.setup
    if setup is None:
        return []
    return [
        ActionDefinition(id=setup.preview_action, mutating=False, scope="job"),
        ActionDefinition(id=setup.start_action, mutating=True, scope="job"),
        ActionDefinition(id=setup.submit_action, mutating=True, scope="job"),
    ]


def _agent_method_actions(
    agent_methods: ActionMethods | None,
) -> list[ActionDefinition]:
    if agent_methods is None:
        return []
    return [
        ActionDefinition(id=action_id, mutating=True, scope="job")
        for action_id in agent_methods.action_ids
    ]


def _workspace_binding_actions(
    workspace_binding: WorkspaceBindingDefinition | None,
) -> list[ActionDefinition]:
    if workspace_binding is None:
        return []
    bindings = [workspace_binding.existing, workspace_binding.create]
    return [
        ActionDefinition(id=binding.action, mutating=True, scope="workspace")
        for binding in bindings
        if binding is not None
    ]


def _merge_actions(
    declared: Iterable[str | ActionDefinition | dict[str, Any]],
    derived: Iterable[ActionDefinition],
) -> list[ActionDefinition]:
    """Merge explicitly declared actions with the ones derived from definitions.

    First mention fixes the order. A bare id string in ``actions`` declares no
    metadata, so it defers to the definition it was derived from; an explicit
    ``ActionDefinition`` overrides the derived one. Precedence is about
    metadata, not position: an id declared both ways within ``actions`` keeps the
    explicit metadata wherever the two appear, and the earlier mention still
    fixes the order.
    """
    resolved, bare_ids = _resolve_declared_actions(declared)
    _merge_derived_actions(resolved, bare_ids, derived)
    return list(resolved.values())


def _resolve_declared_actions(
    declared: Iterable[str | ActionDefinition | dict[str, Any]],
) -> tuple[dict[str, ActionDefinition], set[str]]:
    """Resolve declared actions while retaining bare-id precedence."""
    resolved: dict[str, ActionDefinition] = {}
    bare_ids: set[str] = set()
    for entry in declared:
        is_bare = isinstance(entry, str)
        action = ActionDefinition.model_validate({"id": entry} if is_bare else entry)
        if action.id not in resolved:
            resolved[action.id] = action
            if is_bare:
                bare_ids.add(action.id)
        elif not is_bare and action.id in bare_ids:
            resolved[action.id] = action
            bare_ids.discard(action.id)
    return resolved, bare_ids


def _merge_derived_actions(
    resolved: dict[str, ActionDefinition],
    bare_ids: set[str],
    derived: Iterable[ActionDefinition],
) -> None:
    """Apply derived metadata only where explicit metadata is absent."""
    for action in derived:
        if action.id not in resolved:
            resolved[action.id] = action
        elif action.id in bare_ids:
            resolved[action.id] = action
            bare_ids.discard(action.id)


def _workspace_binding_surface_ids(
    workspace_binding: WorkspaceBindingDefinition | None,
) -> list[str]:
    if workspace_binding is None or workspace_binding.create is None:
        return []
    return [workspace_binding.create.surface]


class ActorContext(ContractModel):
    user_id: str


class WorkspaceContext(ContractModel):
    id: str
    slug: str | None = None


class VerifiedWorkspaceContext(ContractModel):
    grant_id: str
    workspace_id: str
    workspace_slug: str | None = None
    agent_id: str
    agent_slug: str
    server_id: str
    scopes: list[str] = Field(default_factory=list)
    agent_workspace_ref: str | None = None


class WorkspaceAuthorizationSettings(ContractModel):
    enabled: bool = False
    issuer: str | None = None
    audience: str | None = None
    public_key_pem: str | None = None
    jwks_url: str | None = None
    leeway_seconds: int = 30


class ActionRequest(ContractModel):
    request_id: str
    actor: ActorContext
    workspace: WorkspaceContext
    mission_id: str
    agent_slug: str
    surface: str
    action: str
    input: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None
    draft_session_id: str | None = None
    job_id: str | None = None
    case_id: str | None = None
    step_id: str | None = None
    job_run: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Run number of the job on `job.start`, `job.stop` and `job.complete`: "
            "a start names the run it starts, a stop or complete the run it closes."
        ),
    )
    mission: MissionContext | None = None
    workspace_authorization: VerifiedWorkspaceContext | None = None
    encrypted_agent_parameters: str | None = Field(
        default=None, exclude_if=_is_none, repr=False
    )
    _agent_parameters: dict[str, SecretStr] = PrivateAttr(default_factory=dict)
    # True when start_job_run took this call: its run reports the end.
    _reports_run: bool = PrivateAttr(default=False)

    @property
    def agent_parameters(self) -> Mapping[str, SecretStr]:
        """Return this handler invocation's Studio-supplied parameters."""
        return MappingProxyType(self._agent_parameters)

    @model_validator(mode="before")
    @classmethod
    def _reject_runtime_parameters_in_input(cls, data: Any) -> Any:
        if isinstance(data, dict) and (
            "agent_parameters" in data or "_agent_parameters" in data
        ):
            raise ValueError("agent_parameters are only available to the handler")
        return data

    @model_validator(mode="after")
    def _require_mission_matches(self) -> ActionRequest:
        _require_mission_matches_mission_id(self.mission, self.mission_id)
        return self


ACTION_CONTEXT_ASSIGN = "context.assign"


class ContextAssignmentItem(ContractModel):
    ref: str  # Studio ContextItem ref, e.g. "supervaize.context.mission.january-brief"
    version: int  # ContextItem version at selection time
    scope: Literal["workspace", "mission"]
    title: str


class ContextAssignment(ContractModel):
    items: list[ContextAssignmentItem]  # empty list = explicit "no context"
    mission_id: str | None = None
    job_id: str
    assigned_at: str  # ISO-8601, stamped by Studio

    @model_validator(mode="after")
    def _require_mission_id_for_mission_items(self) -> ContextAssignment:
        if (
            any(item.scope == "mission" for item in self.items)
            and not (self.mission_id or "").strip()
        ):
            raise ValueError(
                "mission_id is required when the assignment contains mission-scoped items"
            )
        return self


class SurfaceRequest(ContractModel):
    request_id: str
    actor: ActorContext
    workspace: WorkspaceContext
    mission_id: str
    agent_slug: str
    surface: str
    input: dict[str, Any] = Field(default_factory=dict)
    draft_session_id: str | None = None
    job_id: str | None = None
    case_id: str | None = None
    step_id: str | None = None
    mission: MissionContext | None = None
    workspace_authorization: VerifiedWorkspaceContext | None = None

    @model_validator(mode="after")
    def _require_mission_matches(self) -> SurfaceRequest:
        _require_mission_matches_mission_id(self.mission, self.mission_id)
        return self


class Effect(ContractModel):
    type: str
    job_id: str | None = None
    case_id: str | None = None
    step_id: str | None = None
    resource: str | None = None
    dataset: str | None = None
    artifact_id: str | None = None
    status: str | None = None
    message: str | None = None
    count: int | None = None
    item: dict[str, Any] | None = None
    items: list[dict[str, Any]] | None = None
    rows: list[dict[str, Any]] | None = None
    errors: list[dict[str, Any]] | None = None
    gaps: list[dict[str, Any]] | None = None
    summary: dict[str, Any] | None = None
    case: dict[str, Any] | None = None
    data: dict[str, Any] | None = None


class ReplaySafetyMetadata(ContractModel):
    dedupe_keys: list[str] = Field(default_factory=list)
    stable_external_ids_required: bool = True
    strictly_idempotent_response: bool = False
    convergent: bool = True


class Suggestion(ContractModel):
    message: str
    severity: Literal["info", "warning", "error"]
    field: str | None = Field(default=None, exclude_if=_is_none)
    proposed_value: Any | None = Field(default=None, exclude_if=_is_none)


class FieldDraft(ContractModel):
    """Help-action output: a proposed value for one setup field, never auto-applied."""

    field: str = Field(description="Target setup field id.")
    value: Any | None = Field(
        default=None,
        exclude_if=_is_none,
        description="Proposed value; None for a validate-only result.",
    )
    suggestions: list[Suggestion] = Field(default_factory=list, exclude_if=_is_empty)


class DryRunOutcome(ContractModel):
    """What a dry-run action left behind."""

    expires_at: datetime | None = Field(default=None, exclude_if=_is_none)
    deletable: bool
    cost_incurred: CostEstimate | None = Field(default=None, exclude_if=_is_none)


def job_run_is_stale(
    action: str,
    job_run: int | None,
    last_started: int | None,
    highest_stopped: int | None,
) -> bool:
    """Whether a job call belongs to a run that is over, so it must change nothing.

    ``last_started`` is the ``job_run`` of the last accepted start of the job and
    ``highest_stopped`` the highest ``job_run`` that was stopped or completed. The
    caller keeps both; ``None`` means not known.
    """
    if job_run is None:
        return False
    older_than_start = last_started is not None and job_run < last_started
    if action in ("job.stop", "job.complete"):
        return older_than_start
    if action == "job.start":
        return older_than_start or (
            highest_stopped is not None and job_run <= highest_stopped
        )
    return False


class ActionResult(ContractModel):
    status: Literal["ok", "error"]
    effects: list[Effect] = Field(default_factory=list)
    job_state: JobStateSnapshot | None = None
    errors: list[Any] = Field(
        default_factory=list,
        exclude_if=_is_empty,
        description=(
            "Why a `status: error` answer failed: objects with `code` and "
            "`message`. For example `chat.busy`, or `idempotency_conflict` of a "
            "`job.start`. Omitted when empty. Not typed per item: agents sent "
            "this field before it was declared."
        ),
    )
    replay_safety: ReplaySafetyMetadata | None = None
    # dict first, left to right: see JobSetupPolicy.plan.
    setup_plan: dict[str, Any] | SetupPlan | None = Field(
        default=None, union_mode="left_to_right"
    )
    draft: FieldDraft | None = Field(default=None, exclude_if=_is_none)
    dry_run: DryRunOutcome | None = Field(default=None, exclude_if=_is_none)
    stale_run: bool | None = Field(
        default=None,
        exclude_if=_is_none,
        description=(
            "True when the call belongs to a run of the job that is over, so the "
            "controller changed nothing."
        ),
    )

    @classmethod
    def stale(cls) -> ActionResult:
        """The answer to a call of a run that is over: ok, with no effects."""
        return cls(status="ok", stale_run=True)


class SurfaceResult(ContractModel):
    surface: str
    a2ui_version: str | None = None
    a2ui_catalog_version: str | None = None
    document: dict[str, Any] = Field(default_factory=dict)


class ArtifactRef(ContractModel):
    id: str
    type: str
    title: str | None = None
    external_id: str | None = None
    media_type: str | None = None


class AwaitingFieldDefinition(ContractModel):
    id: str
    label: str
    type: str = "boolean"
    required: bool = False
    item_fields: list[SetupFieldDefinition] | None = Field(
        default=None, exclude_if=_is_none
    )
    default: Any | None = Field(default=None, exclude_if=_is_none)
    description: str | None = Field(
        default=None, max_length=DISPLAY_TEXT_MAX_LENGTH, exclude_if=_is_none
    )
    placeholder: str | None = Field(default=None, exclude_if=_is_none)
    multiline: bool = Field(default=False, exclude_if=_is_empty)
    min_rows: int | None = Field(default=None, ge=1, exclude_if=_is_none)
    options: _FieldOptions = Field(default=None, exclude_if=_is_none)
    options_source: ResourceFieldOptionsSource | None = Field(
        default=None, exclude_if=_is_none
    )
    depends_on: FieldDependsOn | None = Field(default=None, exclude_if=_is_none)
    validation: FieldValidation | None = Field(default=None, exclude_if=_is_none)

    @model_validator(mode="after")
    def validate_rules(self) -> AwaitingFieldDefinition:
        _validate_field_rules(self)
        return self


class AwaitingState(ContractModel):
    reason: str
    surface: str
    action: str
    fields: list[AwaitingFieldDefinition] = Field(default_factory=list)
    reopenable: bool = Field(
        default=False,
        description=(
            "Whether an already-answered step may be reopened and resubmitted "
            "with edited values."
        ),
    )


class StepSnapshot(ContractModel):
    id: str
    activity: Literal["operation", "delegation"]
    status: str
    title: str | None = None
    external_id: str | None = None
    # Optional; not sent when unset. Studio reads both.
    cost: float | None = Field(default=None, exclude_if=_is_none)
    is_final: bool | None = Field(default=None, exclude_if=_is_none)
    awaiting: AwaitingState | None = None
    outputs: list[ArtifactRef] = Field(default_factory=list)
    tags: list[str] | None = Field(default=None, exclude_if=_is_none)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        return _validated_tags(value)


class CaseSnapshot(ContractModel):
    id: str
    lane: str = "work"
    title: str | None = None
    status: str | None = None
    external_id: str | None = None
    # Optional; not sent when unset. Studio reads both.
    started_at: datetime | None = Field(default=None, exclude_if=_is_none)
    finished_at: datetime | None = Field(default=None, exclude_if=_is_none)
    metadata: dict[str, Any] = Field(default_factory=dict)
    steps: list[StepSnapshot] = Field(default_factory=list)
    tags: list[str] | None = Field(default=None, exclude_if=_is_none)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        return _validated_tags(value)


def _validated_tags(value: list[str] | None) -> list[str] | None:
    if value is None:
        return None
    normalized = [tag.strip() for tag in value]
    if any(not tag for tag in normalized):
        raise ValueError("tags must not contain blank values")
    if len(set(normalized)) != len(normalized):
        raise ValueError("tags must not contain duplicates")
    return normalized


class JobSource(ContractModel):
    type: Literal["fresh_start", "external"]
    external_ref: str | None = None
    previous_job_id: str | None = None
    target_type: str | None = Field(
        default=None,
        description=(
            "Agent-declared business object type for external sources (e.g. project). "
            "Open vocabulary unlike protocol-fixed fields such as step activity."
        ),
    )


class JobSnapshot(ContractModel):
    id: str
    agent_slug: str
    mission_id: str
    status: str
    source: JobSource


class JobStateSnapshot(ContractModel):
    job: JobSnapshot
    cases: list[CaseSnapshot] = Field(default_factory=list)


class JobSyncResult(ActionResult):
    external_ref: str | None = None
    external_version: str | None = None
    sync_cursor: str | None = None
    observed_at: str | None = None


def _endpoint_key(endpoint: ControllerEndpoint | str) -> str:
    return endpoint.value if isinstance(endpoint, ControllerEndpoint) else endpoint


def resolve_controller_endpoint(
    contract: ControllerContract | dict[str, Any],
    endpoint: ControllerEndpoint | str,
    **params: Any,
) -> str:
    """Resolve a controller endpoint from a registered contract."""
    parsed = (
        contract
        if isinstance(contract, ControllerContract)
        else ControllerContract.model_validate(contract)
    )
    endpoint_key = _endpoint_key(endpoint)
    template = parsed.endpoints.get(endpoint_key)
    if not template:
        raise KeyError(
            f"Controller endpoint {endpoint_key!r} is not advertised by the registered contract"
        )
    try:
        return template.format(**params)
    except KeyError as exc:
        missing = exc.args[0]
        raise KeyError(
            f"Missing parameter {missing!r} for controller endpoint {endpoint_key!r}"
        ) from exc


def build_data_resource_context_headers(
    *,
    workspace_id: str | None = None,
    workspace_slug: str | None = None,
    mission_id: str | None = None,
    agent_slug: str | None = None,
    request_id: str | None = None,
    mission_metadata: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Build Supervaize context headers for Studio DataResource proxy calls."""
    headers: dict[str, str] = {}
    if workspace_id:
        headers["X-Supervaize-Workspace-Id"] = str(workspace_id)
    if workspace_slug:
        headers["X-Supervaize-Workspace-Slug"] = str(workspace_slug)
    if mission_id:
        headers[MISSION_ID_HEADER] = str(mission_id)
    if mission_metadata is not None:
        if mission_id is None or not mission_id.strip():
            raise ValueError(f"{MISSION_METADATA_HEADER} requires mission_id")
        headers[MISSION_METADATA_HEADER] = encode_mission_metadata_header(
            mission_metadata
        )
    if agent_slug:
        headers["X-Supervaize-Agent-Slug"] = str(agent_slug)
    if request_id:
        headers["X-Supervaize-Request-Id"] = str(request_id)
    return headers


def encode_mission_metadata_header(metadata: dict[str, Any]) -> str:
    """Encode mission metadata as base64url UTF-8 JSON for ``X-Supervaize-Mission-Metadata``."""
    if not isinstance(metadata, dict):
        raise ValueError(f"{MISSION_METADATA_HEADER} must encode a JSON object")
    try:
        raw = json.dumps(
            metadata, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except ValueError as exc:
        raise ValueError(
            f"{MISSION_METADATA_HEADER} must encode JSON values only (no NaN or Infinity)"
        ) from exc
    encoded = base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")
    if len(encoded) > MISSION_METADATA_HEADER_MAX_LENGTH:
        raise ValueError(
            f"{MISSION_METADATA_HEADER} is {len(encoded)} bytes; "
            f"the limit is {MISSION_METADATA_HEADER_MAX_LENGTH}"
        )
    return encoded


def _reject_json_constant(constant: str) -> Any:
    raise ValueError(f"{constant} is not valid JSON")


def decode_mission_metadata_header(value: str) -> dict[str, Any]:
    """Decode ``X-Supervaize-Mission-Metadata``; raise ``ValueError`` on a bad value."""
    if len(value) > MISSION_METADATA_HEADER_MAX_LENGTH:
        raise ValueError(
            f"{MISSION_METADATA_HEADER} is {len(value)} bytes; "
            f"the limit is {MISSION_METADATA_HEADER_MAX_LENGTH}"
        )
    if not _BASE64URL_RE.fullmatch(value):
        raise ValueError(
            f"{MISSION_METADATA_HEADER} is not base64url-encoded UTF-8 JSON"
        )
    padded = value + "=" * (-len(value) % 4)
    try:
        raw = base64.b64decode(padded, altchars=b"-_", validate=True)
        metadata = json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise ValueError(
            f"{MISSION_METADATA_HEADER} is not base64url-encoded UTF-8 JSON"
        ) from exc
    if not isinstance(metadata, dict):
        raise ValueError(f"{MISSION_METADATA_HEADER} must decode to a JSON object")
    return metadata


def controller_contract_info() -> dict[str, Any]:
    """Return the JSON-serializable controller contract."""
    return ControllerContract().model_dump(mode="json")
