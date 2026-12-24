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

from supervaizer.logging_loguru import install_loguru_backend

# Server installs log through loguru; the embeddable core defaults to stdlib logging.
install_loguru_backend()

_EXPORTS: dict[str, tuple[str, str | None]] = {
    "protocol": ("supervaizer.protocol", None),
    "Account": ("supervaizer.account", "Account"),
    "Controller": ("supervaizer.controller_registry", "Controller"),
    "OutboundChannel": ("supervaizer.channel", "OutboundChannel"),
    "ChannelStopReason": ("supervaizer.channel", "ChannelStopReason"),
    "DedupeStore": ("supervaizer.channel", "DedupeStore"),
    "MemoryDedupeStore": ("supervaizer.channel", "MemoryDedupeStore"),
    "ChannelError": ("supervaizer.channel", "ChannelError"),
    "ChannelCredentialRejected": ("supervaizer.channel", "ChannelCredentialRejected"),
    "ChannelDependencyError": ("supervaizer.channel", "ChannelDependencyError"),
    "ChannelRegistrationError": ("supervaizer.channel", "ChannelRegistrationError"),
    "ChannelVersionRejected": ("supervaizer.channel", "ChannelVersionRejected"),
    "StudioEventSink": ("supervaizer.channel", "StudioEventSink"),
    "PairingError": ("supervaizer.channel", "PairingError"),
    "PairingResult": ("supervaizer.channel", "PairingResult"),
    "pair": ("supervaizer.channel", "pair"),
    "Agent": ("supervaizer.agent", "Agent"),
    "AgentResponse": ("supervaizer.agent", "AgentResponse"),
    "ApiError": ("supervaizer.common", "ApiError"),
    "ApiResult": ("supervaizer.common", "ApiResult"),
    "ApiSuccess": ("supervaizer.common", "ApiSuccess"),
    "JobFinalError": ("supervaizer.job_push", "JobFinalError"),
    "JobWorkspaceError": ("supervaizer.job_push", "JobWorkspaceError"),
    "start_job_run": ("supervaizer.protocol.a2a.job_run", "start_job_run"),
    "StaleRevisionResult": ("supervaizer.job_push", "StaleRevisionResult"),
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
    "SUPERVAIZER_A2A_VERSION": (
        "supervaizer.contracts",
        "SUPERVAIZER_A2A_VERSION",
    ),
    "SUPERVAIZER_A2UI_VERSION": (
        "supervaizer.contracts",
        "SUPERVAIZER_A2UI_VERSION",
    ),
    "SUPERVAIZER_CONTRACT_VERSION": (
        "supervaizer.contracts",
        "SUPERVAIZER_CONTRACT_VERSION",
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
    "ACTION_CONTEXT_ASSIGN": (
        "supervaizer.contracts",
        "ACTION_CONTEXT_ASSIGN",
    ),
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
    "AgentRegistration": (
        "supervaizer.contracts",
        "AgentRegistration",
    ),
    "A2AController": ("supervaizer.contracts", "A2AController"),
    "A2AExternalInterop": ("supervaizer.contracts", "A2AExternalInterop"),
    "A2ATransport": ("supervaizer.contracts", "A2ATransport"),
    "ActionRequest": ("supervaizer.contracts", "ActionRequest"),
    "ActionResult": ("supervaizer.contracts", "ActionResult"),
    "A2UIResourceImportColumn": (
        "supervaizer.contracts",
        "A2UIResourceImportColumn",
    ),
    "A2UIResourceImportDocument": (
        "supervaizer.contracts",
        "A2UIResourceImportDocument",
    ),
    "A2UISubmitDefinition": ("supervaizer.contracts", "A2UISubmitDefinition"),
    "ActionDefinition": ("supervaizer.contracts", "ActionDefinition"),
    "AgentCapabilities": ("supervaizer.contracts", "AgentCapabilities"),
    "AgentPresentation": ("supervaizer.contracts", "AgentPresentation"),
    "AgentPresentationLabels": (
        "supervaizer.contracts",
        "AgentPresentationLabels",
    ),
    "BasicPresentation": ("supervaizer.contracts", "BasicPresentation"),
    "CasePresentation": ("supervaizer.contracts", "CasePresentation"),
    "CollectionPresentation": (
        "supervaizer.contracts",
        "CollectionPresentation",
    ),
    "PresentationLabel": ("supervaizer.contracts", "PresentationLabel"),
    "ChatCapability": ("supervaizer.contracts", "ChatCapability"),
    "ChatMessage": ("supervaizer.chat", "ChatMessage"),
    "ChatDeltaDetails": ("supervaizer.chat", "ChatDeltaDetails"),
    "ChatMessageDetails": ("supervaizer.chat", "ChatMessageDetails"),
    "ChatModelUsage": ("supervaizer.chat", "ChatModelUsage"),
    "ChatStopInput": ("supervaizer.chat", "ChatStopInput"),
    "ChatUsage": ("supervaizer.chat", "ChatUsage"),
    "ChatReply": ("supervaizer.chat", "ChatReply"),
    "ChatDeltaEvent": ("supervaizer.event", "ChatDeltaEvent"),
    "ChatMessageEvent": ("supervaizer.event", "ChatMessageEvent"),
    "chat_busy_result": ("supervaizer.chat", "chat_busy_result"),
    "read_chat_message": ("supervaizer.chat", "read_chat_message"),
    "read_chat_stop": ("supervaizer.chat", "read_chat_stop"),
    "CHAT_MESSAGE_ACTION": ("supervaizer.contracts", "CHAT_MESSAGE_ACTION"),
    "CHAT_STOP_ACTION": ("supervaizer.contracts", "CHAT_STOP_ACTION"),
    "CHAT_BUSY_CODE": ("supervaizer.contracts", "CHAT_BUSY_CODE"),
    "RuleCheckpointCapability": (
        "supervaizer.contracts",
        "RuleCheckpointCapability",
    ),
    "RuleCheckpointRequest": ("supervaizer.contracts", "RuleCheckpointRequest"),
    "RuleCheckpointResponse": ("supervaizer.contracts", "RuleCheckpointResponse"),
    "RuleCheckpointResume": ("supervaizer.contracts", "RuleCheckpointResume"),
    "RULE_CHECKPOINT_RESUME_ACTION": (
        "supervaizer.contracts",
        "RULE_CHECKPOINT_RESUME_ACTION",
    ),
    "RuleCheckpointSnapshot": ("supervaizer.contracts", "RuleCheckpointSnapshot"),
    "AgentIdentity": ("supervaizer.contracts", "AgentIdentity"),
    "ActionMethod": ("supervaizer.contracts", "ActionMethod"),
    "ActionMethods": ("supervaizer.contracts", "ActionMethods"),
    "ArtifactRef": ("supervaizer.contracts", "ArtifactRef"),
    "ArtifactTypeDefinition": (
        "supervaizer.contracts",
        "ArtifactTypeDefinition",
    ),
    "AwaitingFieldDefinition": (
        "supervaizer.contracts",
        "AwaitingFieldDefinition",
    ),
    "AwaitingState": ("supervaizer.contracts", "AwaitingState"),
    "CaseLaneDefinition": ("supervaizer.contracts", "CaseLaneDefinition"),
    "CaseSnapshot": ("supervaizer.contracts", "CaseSnapshot"),
    "ContextAssignment": ("supervaizer.contracts", "ContextAssignment"),
    "MissionContext": ("supervaizer.contracts", "MissionContext"),
    "ContextAssignmentItem": (
        "supervaizer.contracts",
        "ContextAssignmentItem",
    ),
    "DashboardDefinition": ("supervaizer.contracts", "DashboardDefinition"),
    "DashboardWidgetDataRef": (
        "supervaizer.contracts",
        "DashboardWidgetDataRef",
    ),
    "DashboardWidgetDefinition": (
        "supervaizer.contracts",
        "DashboardWidgetDefinition",
    ),
    "DashboardWidgetVisualization": (
        "supervaizer.contracts",
        "DashboardWidgetVisualization",
    ),
    "DatasetDefinition": ("supervaizer.contracts", "DatasetDefinition"),
    "Effect": ("supervaizer.contracts", "Effect"),
    "JobPolicy": ("supervaizer.contracts", "JobPolicy"),
    "JobSetupPolicy": ("supervaizer.contracts", "JobSetupPolicy"),
    "JobSyncPolicy": ("supervaizer.contracts", "JobSyncPolicy"),
    "JobSnapshot": ("supervaizer.contracts", "JobSnapshot"),
    "JobRefreshRequestedEvent": (
        "supervaizer.event",
        "JobRefreshRequestedEvent",
    ),
    "JobSource": ("supervaizer.contracts", "JobSource"),
    "JobStateSnapshot": ("supervaizer.contracts", "JobStateSnapshot"),
    "JobSyncResult": ("supervaizer.contracts", "JobSyncResult"),
    "JobUpdatedEvent": ("supervaizer.event", "JobUpdatedEvent"),
    "MountedResourceViewDefinition": (
        "supervaizer.contracts",
        "MountedResourceViewDefinition",
    ),
    "ProtocolVersions": ("supervaizer.contracts", "ProtocolVersions"),
    "ReplaySafetyMetadata": (
        "supervaizer.contracts",
        "ReplaySafetyMetadata",
    ),
    "ResourceDefinition": ("supervaizer.contracts", "ResourceDefinition"),
    "ResourceDisplayDefinition": (
        "supervaizer.contracts",
        "ResourceDisplayDefinition",
    ),
    "ResourceFieldDefinition": (
        "supervaizer.contracts",
        "ResourceFieldDefinition",
    ),
    "ResourceFieldOptionsSource": (
        "supervaizer.contracts",
        "ResourceFieldOptionsSource",
    ),
    "StepSnapshot": ("supervaizer.contracts", "StepSnapshot"),
    "SurfaceDefinition": ("supervaizer.contracts", "SurfaceDefinition"),
    "SurfaceRequest": ("supervaizer.contracts", "SurfaceRequest"),
    "SurfaceResult": ("supervaizer.contracts", "SurfaceResult"),
    "VerifiedWorkspaceContext": (
        "supervaizer.contracts",
        "VerifiedWorkspaceContext",
    ),
    "WorkspaceAuthorizationSettings": (
        "supervaizer.contracts",
        "WorkspaceAuthorizationSettings",
    ),
    "WorkspaceBindingExistingDefinition": (
        "supervaizer.contracts",
        "WorkspaceBindingExistingDefinition",
    ),
    "WorkspaceBindingCreateDefinition": (
        "supervaizer.contracts",
        "WorkspaceBindingCreateDefinition",
    ),
    "WorkspaceBindingDefinition": (
        "supervaizer.contracts",
        "WorkspaceBindingDefinition",
    ),
    "WorkspaceContext": ("supervaizer.contracts", "WorkspaceContext"),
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
    "build_agent_registration": (
        "supervaizer.contracts",
        "build_agent_registration",
    ),
    "AgentIntroduction": ("supervaizer.contracts", "AgentIntroduction"),
    "AgentFullDescription": ("supervaizer.contracts", "AgentFullDescription"),
    "BillingCatalogItem": ("supervaizer.contracts", "BillingCatalogItem"),
    "BillableConsumption": ("supervaizer.contracts", "BillableConsumption"),
    "ConsumptionReceipt": ("supervaizer.contracts", "ConsumptionReceipt"),
    "ConsumptionReport": ("supervaizer.contracts", "ConsumptionReport"),
    "ConsumptionReportResponse": ("supervaizer.contracts", "ConsumptionReportResponse"),
    "SetupFieldDefinition": ("supervaizer.contracts", "SetupFieldDefinition"),
    "FieldOption": ("supervaizer.contracts", "FieldOption"),
    "FieldDependsOn": ("supervaizer.contracts", "FieldDependsOn"),
    "FieldValidation": ("supervaizer.contracts", "FieldValidation"),
    "SetupPlan": ("supervaizer.contracts", "SetupPlan"),
    "SetupStep": ("supervaizer.contracts", "SetupStep"),
    "CostEstimate": ("supervaizer.contracts", "CostEstimate"),
    "FieldDraft": ("supervaizer.contracts", "FieldDraft"),
    "Suggestion": ("supervaizer.contracts", "Suggestion"),
    "DryRunOutcome": ("supervaizer.contracts", "DryRunOutcome"),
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


_REMOVED_API_MESSAGES: dict[str, str] = {
    "AgentMethod": (
        "AgentMethod was removed. Declare actions with ActionMethod / "
        "build_agent_registration and register them with Server.action. "
        "Run `python -m supervaizer.migrate` on your project."
    ),
    "AgentMethods": (
        "AgentMethods was removed. Use ActionMethods on Agent(action_methods=...) "
        "with Agent(registration=...). Run `python -m supervaizer.migrate`."
    ),
    "AgentMethodField": "AgentMethodField was removed with the methods job API.",
    "AgentMethodParams": "AgentMethodParams was removed with the methods job API.",
    "AgentCustomMethodParams": (
        "AgentCustomMethodParams was removed with the methods job API."
    ),
    "AgentMethodContract": (
        "AgentMethodContract was removed with the methods job API."
    ),
    "AgentMethodsContract": (
        "AgentMethodsContract was removed with the methods job API."
    ),
    "SupervaizerV2AgentRegistrationContract": (
        "SupervaizerV2AgentRegistrationContract was renamed to AgentRegistration. "
        "Run `python -m supervaizer.migrate`."
    ),
    "build_v2_agent_registration": (
        "build_v2_agent_registration was renamed to build_agent_registration. "
        "Run `python -m supervaizer.migrate`."
    ),
    "V2ActionRequest": (
        "V2ActionRequest was renamed to ActionRequest. "
        "Run `python -m supervaizer.migrate`."
    ),
    "V2ActionResult": (
        "V2ActionResult was renamed to ActionResult. "
        "Run `python -m supervaizer.migrate`."
    ),
    "V2SurfaceRequest": (
        "V2SurfaceRequest was renamed to SurfaceRequest. "
        "Run `python -m supervaizer.migrate`."
    ),
    "SUPERVAIZER_V2_CONTRACT_VERSION": (
        "SUPERVAIZER_V2_CONTRACT_VERSION was renamed to SUPERVAIZER_CONTRACT_VERSION."
    ),
    "SUPERVAIZER_V2_A2A_VERSION": (
        "SUPERVAIZER_V2_A2A_VERSION was renamed to SUPERVAIZER_A2A_VERSION."
    ),
    "SUPERVAIZER_V2_A2UI_VERSION": (
        "SUPERVAIZER_V2_A2UI_VERSION was renamed to SUPERVAIZER_A2UI_VERSION."
    ),
}


def __getattr__(name: str) -> Any:
    if name in _REMOVED_API_MESSAGES:
        raise AttributeError(_REMOVED_API_MESSAGES[name])
    if name not in _EXPORTS:
        # Point authors at the migrate map for any leftover V2* name.
        if name.startswith(("V2", "SUPERVAIZER_V2")):
            raise AttributeError(
                f"{name!r} was removed or renamed. "
                "Run `python -m supervaizer.migrate` on your project."
            )
        raise AttributeError(f"module 'supervaizer' has no attribute {name!r}")
    module_name, attr_name = _EXPORTS[name]
    module = import_module(module_name)
    value = module if attr_name is None else getattr(module, attr_name)
    globals()[name] = value
    if module_name in {"supervaizer.agent", "supervaizer.case"}:
        _rebuild_forward_refs()
    return value
