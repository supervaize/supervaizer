# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Public Supervaizer SDK surface.

Exports are resolved lazily so contract-only consumers such as Studio can import
``supervaizer.contracts`` without loading the controller runtime.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str | None]] = {
    "protocol": ("supervaizer.protocol", None),
    "Account": ("supervaizer.account", "Account"),
    "Agent": ("supervaizer.agent", "Agent"),
    "AgentCustomMethodParams": ("supervaizer.agent", "AgentCustomMethodParams"),
    "AgentMethod": ("supervaizer.agent", "AgentMethod"),
    "AgentMethodField": ("supervaizer.agent", "AgentMethodField"),
    "AgentMethodParams": ("supervaizer.agent", "AgentMethodParams"),
    "AgentMethods": ("supervaizer.agent", "AgentMethods"),
    "AgentResponse": ("supervaizer.agent", "AgentResponse"),
    "FieldTypeEnum": ("supervaizer.agent", "FieldTypeEnum"),
    "ApiError": ("supervaizer.common", "ApiError"),
    "ApiResult": ("supervaizer.common", "ApiResult"),
    "ApiSuccess": ("supervaizer.common", "ApiSuccess"),
    "Case": ("supervaizer.case", "Case"),
    "CaseNode": ("supervaizer.case", "CaseNode"),
    "CaseNodes": ("supervaizer.case", "CaseNodes"),
    "CaseNodeType": ("supervaizer.case", "CaseNodeType"),
    "CaseNodeUpdate": ("supervaizer.case", "CaseNodeUpdate"),
    "RuleCheckpointBlocked": ("supervaizer.rule_controls", "RuleCheckpointBlocked"),
    "RuleCheckpointRecoveryRequired": (
        "supervaizer.rule_controls",
        "RuleCheckpointRecoveryRequired",
    ),
    "RuleCheckpointGate": ("supervaizer.rule_controls", "RuleCheckpointGate"),
    "run_guarded_step": ("supervaizer.rule_controls", "run_guarded_step"),
    "resume_rule_checkpoint": ("supervaizer.rule_controls", "resume_rule_checkpoint"),
    "recover_guarded_step": ("supervaizer.rule_controls", "recover_guarded_step"),
    "Cases": ("supervaizer.case", "Cases"),
    "context": ("supervaizer.context", None),
    "ContextCitation": ("supervaizer.context", "ContextCitation"),
    "ContextClient": ("supervaizer.context", "ContextClient"),
    "ContextOpenResponse": ("supervaizer.context", "ContextOpenResponse"),
    "ContextSearchResponse": ("supervaizer.context", "ContextSearchResponse"),
    "ContextSearchResult": ("supervaizer.context", "ContextSearchResult"),
    "ContextScope": ("supervaizer.context", "ContextScope"),
    "DataResource": ("supervaizer.data_resource", "DataResource"),
    "DataResourceContext": ("supervaizer.data_resource", "DataResourceContext"),
    "DataResourceField": ("supervaizer.data_resource", "DataResourceField"),
    "Editable": ("supervaizer.data_resource", "Editable"),
    "FieldType": ("supervaizer.data_resource", "FieldType"),
    "AgentRegisterEvent": ("supervaizer.event", "AgentRegisterEvent"),
    "CaseStartEvent": ("supervaizer.event", "CaseStartEvent"),
    "CaseUpdateEvent": ("supervaizer.event", "CaseUpdateEvent"),
    "Event": ("supervaizer.event", "Event"),
    "JobFinishedEvent": ("supervaizer.event", "JobFinishedEvent"),
    "JobStartConfirmationEvent": ("supervaizer.event", "JobStartConfirmationEvent"),
    "ServerRegisterEvent": ("supervaizer.event", "ServerRegisterEvent"),
    "EntityEvents": ("supervaizer.lifecycle", "EntityEvents"),
    "EntityLifecycle": ("supervaizer.lifecycle", "EntityLifecycle"),
    "EntityStatus": ("supervaizer.lifecycle", "EntityStatus"),
    "Job": ("supervaizer.job", "Job"),
    "JobContext": ("supervaizer.job", "JobContext"),
    "JobInstructions": ("supervaizer.job", "JobInstructions"),
    "JobResponse": ("supervaizer.job", "JobResponse"),
    "Jobs": ("supervaizer.job", "Jobs"),
    "Parameter": ("supervaizer.parameter", "Parameter"),
    "ParametersSetup": ("supervaizer.parameter", "ParametersSetup"),
    "Server": ("supervaizer.server", "Server"),
    "create_error_response": ("supervaizer.server_utils", "create_error_response"),
    "ErrorResponse": ("supervaizer.server_utils", "ErrorResponse"),
    "ErrorType": ("supervaizer.server_utils", "ErrorType"),
    "Telemetry": ("supervaizer.telemetry", "Telemetry"),
    "TelemetryCategory": ("supervaizer.telemetry", "TelemetryCategory"),
    "TelemetrySeverity": ("supervaizer.telemetry", "TelemetrySeverity"),
    "TelemetryType": ("supervaizer.telemetry", "TelemetryType"),
    "API_VERSION": ("supervaizer.contracts", "API_VERSION"),
    "SUPERVAIZER_V2_A2A_VERSION": (
        "supervaizer.contracts",
        "SUPERVAIZER_V2_A2A_VERSION",
    ),
    "SUPERVAIZER_V2_A2UI_VERSION": (
        "supervaizer.contracts",
        "SUPERVAIZER_V2_A2UI_VERSION",
    ),
    "SUPERVAIZER_V2_CONTRACT_VERSION": (
        "supervaizer.contracts",
        "SUPERVAIZER_V2_CONTRACT_VERSION",
    ),
    "AGENT_CUSTOM_ACTION_PREFIX": (
        "supervaizer.contracts",
        "AGENT_CUSTOM_ACTION_PREFIX",
    ),
    "AGENT_REFRESH_ACTION": ("supervaizer.contracts", "AGENT_REFRESH_ACTION"),
    "AGENT_REFRESH_EFFECT": ("supervaizer.contracts", "AGENT_REFRESH_EFFECT"),
    "WORKSPACE_BINDING_CREATE_ACTION": (
        "supervaizer.contracts",
        "WORKSPACE_BINDING_CREATE_ACTION",
    ),
    "WORKSPACE_BINDING_CREATE_SURFACE": (
        "supervaizer.contracts",
        "WORKSPACE_BINDING_CREATE_SURFACE",
    ),
    "WORKSPACE_BINDING_OPTIONS_ACTION": (
        "supervaizer.contracts",
        "WORKSPACE_BINDING_OPTIONS_ACTION",
    ),
    "V2_ACTION_CONTEXT_ASSIGN": (
        "supervaizer.contracts",
        "V2_ACTION_CONTEXT_ASSIGN",
    ),
    "AgentMethodContract": ("supervaizer.contracts", "AgentMethodContract"),
    "AgentMethodsContract": ("supervaizer.contracts", "AgentMethodsContract"),
    "AgentRegistrationContract": ("supervaizer.contracts", "AgentRegistrationContract"),
    "ControllerContract": ("supervaizer.contracts", "ControllerContract"),
    "ControllerEndpoint": ("supervaizer.contracts", "ControllerEndpoint"),
    "DataResourceContract": ("supervaizer.contracts", "DataResourceContract"),
    "DataResourceFieldContract": ("supervaizer.contracts", "DataResourceFieldContract"),
    "EventType": ("supervaizer.contracts", "EventType"),
    "JobStartRequest": ("supervaizer.contracts", "JobStartRequest"),
    "ServerRegistrationContract": (
        "supervaizer.contracts",
        "ServerRegistrationContract",
    ),
    "SupervaizerV2AgentRegistrationContract": (
        "supervaizer.contracts",
        "SupervaizerV2AgentRegistrationContract",
    ),
    "V2A2AController": ("supervaizer.contracts", "V2A2AController"),
    "V2A2AExternalInterop": ("supervaizer.contracts", "V2A2AExternalInterop"),
    "V2A2ATransport": ("supervaizer.contracts", "V2A2ATransport"),
    "V2ActionRequest": ("supervaizer.contracts", "V2ActionRequest"),
    "V2ActionResult": ("supervaizer.contracts", "V2ActionResult"),
    "V2A2UIResourceImportColumn": (
        "supervaizer.contracts",
        "V2A2UIResourceImportColumn",
    ),
    "V2A2UIResourceImportDocument": (
        "supervaizer.contracts",
        "V2A2UIResourceImportDocument",
    ),
    "V2A2UISubmitDefinition": ("supervaizer.contracts", "V2A2UISubmitDefinition"),
    "V2ActionDefinition": ("supervaizer.contracts", "V2ActionDefinition"),
    "V2AgentCapabilities": ("supervaizer.contracts", "V2AgentCapabilities"),
    "V2AgentPresentation": ("supervaizer.contracts", "V2AgentPresentation"),
    "V2AgentPresentationLabels": (
        "supervaizer.contracts",
        "V2AgentPresentationLabels",
    ),
    "V2BasicPresentation": ("supervaizer.contracts", "V2BasicPresentation"),
    "V2CollectionPresentation": (
        "supervaizer.contracts",
        "V2CollectionPresentation",
    ),
    "V2PresentationLabel": ("supervaizer.contracts", "V2PresentationLabel"),
    "V2RuleCheckpointCapability": (
        "supervaizer.contracts",
        "V2RuleCheckpointCapability",
    ),
    "RuleCheckpointRequest": ("supervaizer.contracts", "RuleCheckpointRequest"),
    "RuleCheckpointResponse": ("supervaizer.contracts", "RuleCheckpointResponse"),
    "RuleCheckpointResume": ("supervaizer.contracts", "RuleCheckpointResume"),
    "RULE_CHECKPOINT_RESUME_ACTION": (
        "supervaizer.contracts",
        "RULE_CHECKPOINT_RESUME_ACTION",
    ),
    "RuleCheckpointSnapshot": ("supervaizer.contracts", "RuleCheckpointSnapshot"),
    "V2AgentIdentity": ("supervaizer.contracts", "V2AgentIdentity"),
    "V2AgentMethod": ("supervaizer.contracts", "V2AgentMethod"),
    "V2AgentMethods": ("supervaizer.contracts", "V2AgentMethods"),
    "V2ArtifactRef": ("supervaizer.contracts", "V2ArtifactRef"),
    "V2ArtifactTypeDefinition": (
        "supervaizer.contracts",
        "V2ArtifactTypeDefinition",
    ),
    "V2AwaitingFieldDefinition": (
        "supervaizer.contracts",
        "V2AwaitingFieldDefinition",
    ),
    "V2AwaitingState": ("supervaizer.contracts", "V2AwaitingState"),
    "V2CaseLaneDefinition": ("supervaizer.contracts", "V2CaseLaneDefinition"),
    "V2CaseSnapshot": ("supervaizer.contracts", "V2CaseSnapshot"),
    "V2ContextAssignment": ("supervaizer.contracts", "V2ContextAssignment"),
    "V2MissionContext": ("supervaizer.contracts", "V2MissionContext"),
    "V2ContextAssignmentItem": (
        "supervaizer.contracts",
        "V2ContextAssignmentItem",
    ),
    "V2DashboardDefinition": ("supervaizer.contracts", "V2DashboardDefinition"),
    "V2DashboardWidgetDataRef": (
        "supervaizer.contracts",
        "V2DashboardWidgetDataRef",
    ),
    "V2DashboardWidgetDefinition": (
        "supervaizer.contracts",
        "V2DashboardWidgetDefinition",
    ),
    "V2DashboardWidgetVisualization": (
        "supervaizer.contracts",
        "V2DashboardWidgetVisualization",
    ),
    "V2DatasetDefinition": ("supervaizer.contracts", "V2DatasetDefinition"),
    "V2Effect": ("supervaizer.contracts", "V2Effect"),
    "V2JobPolicy": ("supervaizer.contracts", "V2JobPolicy"),
    "V2JobSetupPolicy": ("supervaizer.contracts", "V2JobSetupPolicy"),
    "V2JobSyncPolicy": ("supervaizer.contracts", "V2JobSyncPolicy"),
    "V2JobSnapshot": ("supervaizer.contracts", "V2JobSnapshot"),
    "V2JobRefreshRequestedEvent": (
        "supervaizer.event",
        "V2JobRefreshRequestedEvent",
    ),
    "V2JobSource": ("supervaizer.contracts", "V2JobSource"),
    "V2JobStateSnapshot": ("supervaizer.contracts", "V2JobStateSnapshot"),
    "V2JobSyncResult": ("supervaizer.contracts", "V2JobSyncResult"),
    "V2JobUpdatedEvent": ("supervaizer.event", "V2JobUpdatedEvent"),
    "V2MountedResourceViewDefinition": (
        "supervaizer.contracts",
        "V2MountedResourceViewDefinition",
    ),
    "V2ProtocolVersions": ("supervaizer.contracts", "V2ProtocolVersions"),
    "V2ReplaySafetyMetadata": (
        "supervaizer.contracts",
        "V2ReplaySafetyMetadata",
    ),
    "V2ResourceDefinition": ("supervaizer.contracts", "V2ResourceDefinition"),
    "V2ResourceDisplayDefinition": (
        "supervaizer.contracts",
        "V2ResourceDisplayDefinition",
    ),
    "V2ResourceFieldDefinition": (
        "supervaizer.contracts",
        "V2ResourceFieldDefinition",
    ),
    "V2ResourceFieldOptionsSource": (
        "supervaizer.contracts",
        "V2ResourceFieldOptionsSource",
    ),
    "V2StepSnapshot": ("supervaizer.contracts", "V2StepSnapshot"),
    "V2SurfaceDefinition": ("supervaizer.contracts", "V2SurfaceDefinition"),
    "V2SurfaceRequest": ("supervaizer.contracts", "V2SurfaceRequest"),
    "V2SurfaceResult": ("supervaizer.contracts", "V2SurfaceResult"),
    "V2VerifiedWorkspaceContext": (
        "supervaizer.contracts",
        "V2VerifiedWorkspaceContext",
    ),
    "V2WorkspaceAuthorizationSettings": (
        "supervaizer.contracts",
        "V2WorkspaceAuthorizationSettings",
    ),
    "V2WorkspaceBindingExistingDefinition": (
        "supervaizer.contracts",
        "V2WorkspaceBindingExistingDefinition",
    ),
    "V2WorkspaceBindingCreateDefinition": (
        "supervaizer.contracts",
        "V2WorkspaceBindingCreateDefinition",
    ),
    "V2WorkspaceBindingDefinition": (
        "supervaizer.contracts",
        "V2WorkspaceBindingDefinition",
    ),
    "V2WorkspaceContext": ("supervaizer.contracts", "V2WorkspaceContext"),
    "WORKSPACE_AUTHORIZATION_HEADER": (
        "supervaizer.workspace_authorization",
        "WORKSPACE_AUTHORIZATION_HEADER",
    ),
    "WorkspaceAuthorizationError": (
        "supervaizer.workspace_authorization",
        "WorkspaceAuthorizationError",
    ),
    "extract_workspace_authorization_token": (
        "supervaizer.workspace_authorization",
        "extract_workspace_authorization_token",
    ),
    "verify_workspace_authorization_for_request": (
        "supervaizer.workspace_authorization",
        "verify_workspace_authorization_for_request",
    ),
    "build_data_resource_context_headers": (
        "supervaizer.contracts",
        "build_data_resource_context_headers",
    ),
    "encode_mission_metadata_header": (
        "supervaizer.contracts",
        "encode_mission_metadata_header",
    ),
    "decode_mission_metadata_header": (
        "supervaizer.contracts",
        "decode_mission_metadata_header",
    ),
    "build_v2_agent_registration": (
        "supervaizer.contracts",
        "build_v2_agent_registration",
    ),
    "V2AgentIntroduction": ("supervaizer.contracts", "V2AgentIntroduction"),
    "V2AgentFullDescription": ("supervaizer.contracts", "V2AgentFullDescription"),
    "BillingCatalogItem": ("supervaizer.contracts", "BillingCatalogItem"),
    "BillableConsumption": ("supervaizer.contracts", "BillableConsumption"),
    "ConsumptionReceipt": ("supervaizer.contracts", "ConsumptionReceipt"),
    "ConsumptionReport": ("supervaizer.contracts", "ConsumptionReport"),
    "ConsumptionReportResponse": ("supervaizer.contracts", "ConsumptionReportResponse"),
    "V2SetupFieldDefinition": ("supervaizer.contracts", "V2SetupFieldDefinition"),
    "V2FieldOption": ("supervaizer.contracts", "V2FieldOption"),
    "V2FieldDependsOn": ("supervaizer.contracts", "V2FieldDependsOn"),
    "V2FieldValidation": ("supervaizer.contracts", "V2FieldValidation"),
    "V2SetupPlan": ("supervaizer.contracts", "V2SetupPlan"),
    "V2SetupStep": ("supervaizer.contracts", "V2SetupStep"),
    "V2CostEstimate": ("supervaizer.contracts", "V2CostEstimate"),
    "V2FieldDraft": ("supervaizer.contracts", "V2FieldDraft"),
    "V2Suggestion": ("supervaizer.contracts", "V2Suggestion"),
    "V2DryRunOutcome": ("supervaizer.contracts", "V2DryRunOutcome"),
    "assert_confirm_idempotent": (
        "supervaizer.testing",
        "assert_confirm_idempotent",
    ),
    "controller_contract_info": ("supervaizer.contracts", "controller_contract_info"),
    "resolve_controller_endpoint": (
        "supervaizer.contracts",
        "resolve_controller_endpoint",
    ),
}

__all__ = sorted(_EXPORTS)


def _rebuild_forward_refs() -> None:
    """Resolve forward refs for models that depend on the public import order."""
    try:
        case_module = import_module("supervaizer.case")
        agent_module = import_module("supervaizer.agent")
        case_module.Case.model_rebuild()
        agent_module.AgentResponse.model_rebuild()
    except Exception:
        pass


def __getattr__(name: str) -> Any:
    if name not in _EXPORTS:
        raise AttributeError(f"module 'supervaizer' has no attribute {name!r}")
    module_name, attr_name = _EXPORTS[name]
    module = import_module(module_name)
    value = module if attr_name is None else getattr(module, attr_name)
    globals()[name] = value
    if module_name in {"supervaizer.agent", "supervaizer.case"}:
        _rebuild_forward_refs()
    return value
