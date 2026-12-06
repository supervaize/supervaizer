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
from importlib import import_module
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    TypeVar,
    cast,
)

import shortuuid
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)
from slugify import slugify

from supervaizer.__version__ import VERSION
from supervaizer.common import ApiSuccess, SvBaseModel, log
from supervaizer.contracts import (
    BillingCatalogItem,
    AgentRegistration,
    ActionDefinition,
    ActionRequest,
    AgentFullDescription,
    AgentIntroduction,
    ActionMethod,
    ActionMethods,
    validate_billing_catalog,
)
from supervaizer.data_resource import DataResource
from supervaizer.event import JobStartConfirmationEvent
from supervaizer.job import Job, JobContext, JobResponse
from supervaizer.job_service import service_job_finished
from supervaizer.lifecycle import EntityStatus
from supervaizer.parameter import ParametersSetup

if TYPE_CHECKING:
    from supervaizer.server import Server

T = TypeVar("T")


def _agent_detail_from_server_response(detail: Any) -> dict[str, Any]:
    if not isinstance(detail, dict):
        raise ValueError(
            "Agent update from Studio failed: response body must be an object"
        )
    nested_detail = detail.get("object") or detail.get("agent") or detail.get("data")
    if isinstance(nested_detail, dict):
        return nested_detail
    return detail


def _agent_id_from_server_detail(agent_detail: dict[str, Any]) -> str | None:
    value = agent_detail.get("id")
    if value is None:
        return None
    return str(value)


class AgentAbstract(SvBaseModel):
    """Agent model for the Supervaize Control API.

    Agents declare a Supervaizer v2 ``registration`` contract for A2A/A2UI
    Studio integrations. All job/case operations use POST /a2a with an action
    surface.

    The agent ID is deterministically derived from ``name`` via
    ``shortuuid.uuid(name=name)``. Renaming an agent changes its ID.

    Example:
        ```python
        Agent(
            name="Email AI Agent",
            version="1.0.0",
            description="AI-powered email processing agent",
            registration=build_agent_registration(
                agent_slug="email-ai-agent",
                display_name="Email AI Agent",
                a2ui_catalog_version="v1.0",
                surfaces=["job.start"],
                actions=["job.start"],
            ),
        )
        ```
    """

    supervaizer_VERSION: ClassVar[str] = VERSION
    name: str = Field(description="Display name of the agent")
    id: str = Field(
        description=(
            "Stable ID derived from name via shortuuid.uuid(name=...). "
            "Renaming the agent changes this value."
        )
    )
    author: str | None = Field(default=None, description="Author of the agent")
    developer: str | None = Field(
        default=None, description="Developer of the controller integration"
    )
    maintainer: str | None = Field(
        default=None, description="Maintainer of the integration"
    )
    editor: str | None = Field(default=None, description="Editor (usually a company)")
    version: str = Field(default="", description="Version string")
    release_notes_url: str | None = Field(
        default=None,
        description="URL for release notes matching this agent version",
    )
    description: str = Field(
        default="", description="Description of what the agent does"
    )
    introduction: AgentIntroduction | None = Field(
        default=None,
        description="Optional roster block (tagline, summary, example goals, avatar)",
    )
    full_description: AgentFullDescription | None = Field(
        default=None,
        description=(
            "Optional long-form markdown or HTML for the agent detail page. "
            "The SDK only types and bounds it; Studio sanitizes it."
        ),
    )
    billing_catalog: list[BillingCatalogItem] | None = Field(
        default=None,
        description=(
            "Optional billable SKUs (sku, unit, description) the agent reports "
            "consumption for. No prices; Studio prices them per workspace."
        ),
    )
    tags: list[str] | None = Field(
        default=None, description="Tags for categorizing the agent"
    )
    parameters_setup: ParametersSetup | None = Field(
        default=None, description="Parameter configuration"
    )
    server_agent_id: str | None = Field(
        default=None, description="ID assigned by server - Do not set this manually"
    )
    server_agent_status: str | None = Field(
        default=None, description="Current status on server - Do not set this manually"
    )
    server_agent_onboarding_status: str | None = Field(
        default=None, description="Onboarding status - Do not set this manually"
    )
    max_execution_time: int = Field(
        default=60 * 60,
        description="Maximum execution time in seconds, defaults to 1 hour",
    )
    supervaize_instructions_template_path: str | None = Field(
        default=None,
        description="Optional path to a custom template file for supervaize_instructions.html page",
    )
    instructions_path: str = Field(
        default="supervaize_instructions.html",
        description="Path where the supervaize instructions page is served (relative to agent path)",
    )
    custom_routes: Any | None = Field(
        default=None,
        description="Optional FastAPI APIRouter; mounted on the API app at /api/agents/{slug}/...",
        exclude=True,
    )
    data_resources: list[DataResource] = Field(
        default_factory=list,
        description="Data resources this agent exposes for Studio CRUD access",
        exclude=True,
    )
    registration: AgentRegistration = Field(
        description="Supervaizer v2 registration contract for A2A/A2UI Studio integrations"
    )
    action_methods: ActionMethods | None = Field(
        default=None,
        description="Optional agent-level Supervaizer v2 method declarations",
        exclude=True,
    )

    model_config = cast(
        ConfigDict, {"reference_group": "Core", "arbitrary_types_allowed": True}
    )

    @field_validator("billing_catalog")
    @classmethod
    def check_billing_catalog(
        cls, value: list[BillingCatalogItem] | None
    ) -> list[BillingCatalogItem] | None:
        return validate_billing_catalog(value)


def _validate_agent_constructor_kwargs(kwargs: dict[str, Any]) -> None:
    """Reject constructor options removed by the v2 contract."""
    if "dynamic_choices_callback" in kwargs:
        raise ValueError(
            "dynamic_choices_callback was removed in Supervaizer v2. "
            "Use v2 resource option_sources or typed A2A actions for dynamic options."
        )


def _agent_constructor_id(name: str, supplied_id: str | None) -> str:
    """Return the deterministic identifier after validating an optional override."""
    expected_id = shortuuid.uuid(name=name)
    if supplied_id is not None and supplied_id != expected_id:
        raise ValueError(
            f"Agent id {supplied_id!r} does not match deterministic id for name {name!r} "
            f"({expected_id!r}); omit id or use the expected value"
        )
    return supplied_id or expected_id


def _agent_registration_constructor_values(
    registration: AgentRegistration | dict[str, Any] | None,
    action_methods: ActionMethods | dict[str, Any] | None,
    introduction: AgentIntroduction | dict[str, Any] | None,
    full_description: AgentFullDescription | dict[str, Any] | None,
    billing_catalog: list[BillingCatalogItem | dict[str, Any]] | None,
) -> tuple[
    AgentRegistration | None,
    ActionMethods | None,
    AgentIntroduction | None,
    AgentFullDescription | None,
    list[BillingCatalogItem] | None,
]:
    """Normalize registration constructor values before Pydantic receives them."""
    normalized_registration = (
        AgentRegistration.model_validate(registration)
        if isinstance(registration, dict)
        else registration
    )
    normalized_methods = (
        ActionMethods.model_validate(action_methods)
        if isinstance(action_methods, dict)
        else action_methods
    )
    normalized_introduction = (
        AgentIntroduction.model_validate(introduction)
        if isinstance(introduction, dict)
        else introduction
    )
    normalized_full_description = (
        AgentFullDescription.model_validate(full_description)
        if isinstance(full_description, dict)
        else full_description
    )
    normalized_catalog = (
        None
        if billing_catalog is None
        else [BillingCatalogItem.model_validate(item) for item in billing_catalog]
    )
    return (
        normalized_registration,
        normalized_methods,
        normalized_introduction,
        normalized_full_description,
        normalized_catalog,
    )


def _validate_unique_data_resource_names(
    resources: list["DataResource"], agent_name: str
) -> None:
    """Require each resource name to be unique within its agent."""
    seen_resource_names: set[str] = set()
    for resource in resources:
        if resource.name in seen_resource_names:
            raise ValueError(
                f"Duplicate DataResource name {resource.name!r} on agent {agent_name!r}; "
                "each data resource must have a unique name per agent."
            )
        seen_resource_names.add(resource.name)


def _get_agent_update_response(agent: "Agent", account: Any) -> Any:
    """Look up an agent by its Studio id, or its stable slug."""
    if agent.server_agent_id:
        return account.get_agent_by(agent_id=agent.server_agent_id)
    return account.get_agent_by(agent_slug=agent.slug)


def _agent_detail_from_update_response(
    response: Any, slug: str, server_agent_id: str | None
) -> dict[str, Any]:
    """Return a Studio agent detail or preserve the launch-stopping error."""
    if isinstance(response, ApiSuccess):
        return _agent_detail_from_server_response(response.detail)
    error_response = getattr(response.exception, "response", None)
    status = error_response.status_code if error_response is not None else "no response"
    raise RuntimeError(
        f"Agent update from Studio failed for slug={slug} "
        f"server_agent_id={server_agent_id}: GET {response.url} "
        f"returned {status} ({response.exception})"
    )


def _validated_server_agent_id(
    current_id: str | None, agent_detail: dict[str, Any], slug: str
) -> str | None:
    """Return the Studio id after enforcing stable agent identity."""
    returned_id = _agent_id_from_server_detail(agent_detail)
    if current_id and returned_id and current_id != returned_id:
        raise ValueError(f"Agent ID mismatch: {current_id} != {returned_id}")
    if not current_id and not returned_id:
        response_keys = sorted(str(key) for key in agent_detail)
        raise ValueError(
            "Agent update from Studio failed: response did not include agent id "
            f"for slug={slug}. response_keys={response_keys}"
        )
    return returned_id or current_id


class Agent(AgentAbstract):
    _server_encrypted_parameters: str | None = PrivateAttr(default=None)

    def __init__(
        self,
        name: str,
        *,
        registration: AgentRegistration | dict[str, Any],
        id: str | None = None,
        author: str | None = None,
        developer: str | None = None,
        maintainer: str | None = None,
        editor: str | None = None,
        version: str = "",
        release_notes_url: str | None = None,
        description: str = "",
        tags: list[str] | None = None,
        parameters_setup: ParametersSetup | None = None,
        server_agent_id: str | None = None,
        server_agent_status: str | None = None,
        server_agent_onboarding_status: str | None = None,
        max_execution_time: int = 60 * 60,  # 1 hour (in seconds)
        custom_routes: Any | None = None,
        data_resources: list["DataResource"] | None = None,
        action_methods: ActionMethods | dict[str, Any] | None = None,
        introduction: AgentIntroduction | dict[str, Any] | None = None,
        full_description: AgentFullDescription | dict[str, Any] | None = None,
        billing_catalog: list[BillingCatalogItem | dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> None:
        """Create an agent with a Supervaizer v2 registration contract.

        The agent ID is deterministically derived from ``name`` via
        ``shortuuid.uuid(name=name)``. Pass ``id`` only when it matches that
        derivation; renaming changes the ID.

        Args:
            name: Display name of the agent
            registration: Required Supervaizer v2 registration contract
            id: Stable ID derived from name; omit to auto-generate
            author: Original author
            developer: Current developer
            maintainer: Current maintainer
            editor: Current editor
            version: Version string
            release_notes_url: URL for this version's release notes
            description: Description of what the agent does
            tags: Tags for categorizing the agent
            parameters_setup: Parameter configuration
            server_agent_id: ID assigned by server
            server_agent_status: Current status on server
            server_agent_onboarding_status: Onboarding status
            max_execution_time: Maximum execution time in seconds (default 1 hour)
            introduction: Roster block Studio shows before any job exists
            full_description: Long-form markdown/HTML Studio shows on detail page
            billing_catalog: Billable SKUs the agent reports consumption for

        Tested in tests/test_agent.py
        """
        _validate_agent_constructor_kwargs(kwargs)
        agent_id = _agent_constructor_id(name, id)
        (
            registration_value,
            action_method_declarations,
            introduction_value,
            full_description_value,
            catalog,
        ) = _agent_registration_constructor_values(
            registration,
            action_methods,
            introduction,
            full_description,
            billing_catalog,
        )

        if registration_value is None:
            raise ValueError(
                f"Agent {name!r} requires registration; use build_agent_registration()"
            )

        # Initialize using Pydantic's mechanism
        super().__init__(
            name=name,
            id=agent_id,
            author=author,
            developer=developer,
            maintainer=maintainer,
            editor=editor,
            version=version,
            release_notes_url=release_notes_url,
            description=description,
            tags=tags,
            parameters_setup=parameters_setup,
            server_agent_id=server_agent_id,
            server_agent_status=server_agent_status,
            server_agent_onboarding_status=server_agent_onboarding_status,
            max_execution_time=max_execution_time,
            custom_routes=custom_routes,
            data_resources=data_resources or [],
            registration=registration_value,
            action_methods=action_method_declarations,
            introduction=introduction_value,
            full_description=full_description_value,
            billing_catalog=catalog,
            **kwargs,
        )

        self._validate_registration_identity()
        self._apply_action_method_capabilities()

        _validate_unique_data_resource_names(self.data_resources, self.name)

    def __str__(self) -> str:
        return f"{self.name} ({self.id})"

    def _validate_registration_identity(self) -> None:
        declared_slug = self.registration.agent.slug
        if declared_slug != self.slug:
            raise ValueError(
                "Supervaizer v2 registration agent.slug must match Agent.slug: "
                f"{declared_slug!r} != {self.slug!r}"
            )

    def _apply_action_method_capabilities(self) -> None:
        if self.action_methods is None:
            return
        declared = self.registration.capabilities.actions
        known_ids = {action.id for action in declared}
        self.registration.capabilities.actions = [
            *declared,
            *(
                ActionDefinition(id=action_id, mutating=True, scope="job")
                for action_id in dict.fromkeys(self.action_methods.action_ids)
                if action_id not in known_ids
            ),
        ]

    @property
    def slug(self) -> str:
        return slugify(self.name)

    @property
    def path(self) -> str:
        return f"/agents/{self.slug}"

    @property
    def registration_info(self) -> dict[str, Any]:
        """Returns registration info for the agent.

        ``introduction``, ``full_description`` and ``billing_catalog`` are added
        only when set, so agents without them send exactly the keys they sent
        before.
        """
        info: dict[str, Any] = {
            "name": self.name,
            "id": f"{self.id}",
            "author": self.author,
            "developer": self.developer,
            "maintainer": self.maintainer,
            "editor": self.editor,
            "version": self.version,
            "release_notes_url": self.release_notes_url,
            "description": self.description,
            "api_path": self.path,
            "slug": self.slug,
            "tags": self.tags,
            "parameters_setup": self.parameters_setup.registration_info
            if self.parameters_setup
            else [],
            "server_agent_id": f"{self.server_agent_id}",
            "server_agent_status": self.server_agent_status,
            "server_agent_onboarding_status": self.server_agent_onboarding_status,
            "max_execution_time": self.max_execution_time,
            "instructions_path": self.instructions_path,
            "data_resources": [r.registration_info for r in self.data_resources],
            "registration": self.registration.model_dump(mode="json"),
        }
        if self.introduction is not None:
            info["introduction"] = self.introduction.model_dump(mode="json")
        if self.full_description is not None:
            info["full_description"] = self.full_description.model_dump(mode="json")
        if self.billing_catalog is not None:
            info["billing_catalog"] = [
                item.model_dump(mode="json") for item in self.billing_catalog
            ]
        return info

    def update_agent_from_server(self, server: "Server") -> "Agent | None":
        """
        Update agent attributes and parameters from server registration information.
        Example of agent_registration data is available in mock_api_responses.py

        Server is used to decrypt parameters if needed
        Returns None without a Studio account; raises if the Studio lookup fails.
        Tested in tests/test_agent.py/test_agent_update_agent_from_server
        """
        supervisor_account = server.supervisor_account
        if not supervisor_account:
            return None
        from_server = _get_agent_update_response(self, supervisor_account)
        agent_from_server = _agent_detail_from_update_response(
            from_server, self.slug, self.server_agent_id
        )
        server_agent_id = _validated_server_agent_id(
            self.server_agent_id, agent_from_server, self.slug
        )

        # Update agent attributes
        self.server_agent_id = server_agent_id or self.server_agent_id
        self.server_agent_status = (
            agent_from_server.get("status") if agent_from_server else None
        )
        self.server_agent_onboarding_status = (
            agent_from_server.get("onboarding_status") if agent_from_server else None
        )

        # If agent is configured, get encrypted parameters
        if self.server_agent_onboarding_status == "configured":
            log.debug(
                f"[Agent configured] getting encrypted parameters for {self.name}"
            )
            server_encrypted_parameters = (
                agent_from_server.get("parameters_encrypted")
                if agent_from_server
                else None
            )
            self.update_parameters_from_server(server, server_encrypted_parameters)
        else:
            log.debug("[Agent not onboarded] skipping encrypted parameters")

        return self

    def update_parameters_from_server(
        self, server: "Server", server_encrypted_parameters: str | None
    ) -> None:
        if server_encrypted_parameters and self.parameters_setup:
            self._server_encrypted_parameters = server_encrypted_parameters
            decrypted = server.decrypt(server_encrypted_parameters)
            self.parameters_setup.update_values_from_server(json.loads(decrypted))
        else:
            log.debug("[No encrypted parameters] for {self.name}")

    @property
    def action_ids(self) -> list[str]:
        if self.action_methods is None:
            return []
        return self.action_methods.action_ids

    def action_method_for_action(self, action: str) -> ActionMethod | None:
        if self.action_methods is None:
            return None
        return self.action_methods.method_for_action(action)

    def _declared_action_method_paths(self) -> set[str]:
        if self.action_methods is None:
            return set()
        methods = [self.action_methods.refresh, *self.action_methods.custom.values()]
        return {method.method for method in methods if method is not None}

    def execute_action_method(self, action: str, request: ActionRequest) -> Any:
        agent_method = self.action_method_for_action(action)
        if agent_method is None:
            raise ValueError(f"Agent v2 action is not declared on agent: {action}")
        if agent_method.method not in self._declared_action_method_paths():
            raise ValueError(
                f"Agent v2 method path is not declared on agent: {agent_method.method}"
            )

        module_name, func_name = agent_method.method.rsplit(".", 1)
        module = import_module(module_name)
        action_method = getattr(module, func_name)
        return action_method(request=request, **agent_method.params)



class AgentResponse(BaseModel):
    """Response model for agent endpoints - values provided by Agent.registration_info"""

    name: str
    id: str
    author: str | None = None
    developer: str | None = None
    maintainer: str | None = None
    editor: str | None = None
    version: str
    release_notes_url: str | None = None
    api_path: str
    description: str
    tags: list[str] | None = None
    parameters_setup: list[dict[str, Any]] | None = None
    server_agent_id: str | None = None
    server_agent_status: str | None = None
    server_agent_onboarding_status: str | None = None
