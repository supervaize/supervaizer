# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A2A JSON-RPC controller methods for Supervaizer v2."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from inspect import isawaitable
from typing import TYPE_CHECKING, Any, Literal

from cryptography.exceptions import InvalidTag
from pydantic import Field, SecretStr, ValidationError

from supervaizer.common import log
from supervaizer.contracts import (
    WORKSPACE_BINDING_CREATE_ACTION,
    WORKSPACE_BINDING_CREATE_SURFACE,
    WORKSPACE_BINDING_OPTIONS_ACTION,
    ContractModel,
    V2ActionRequest,
    V2ActionResult,
    V2SurfaceRequest,
    V2SurfaceResult,
    V2VerifiedWorkspaceContext,
    V2WorkspaceContext,
)
from supervaizer.protocol.a2a.events import A2A_EFFECT_EVENT, publish_v2_event
from supervaizer.protocol.a2a.job_parameters import decrypt_job_parameters
from supervaizer.workspace_authorization import (
    LOCAL_MODE_WORKSPACE_GRANT_ID,
    WorkspaceAuthorizationError,
    build_local_mode_workspace_context,
    local_mode_workspace_authorization_bypassed,
    verify_workspace_authorization_for_request_async,
)

if TYPE_CHECKING:
    from supervaizer.server import Server

SUPERVAIZER_ACTION_INVOKE_METHOD = "supervaizer/action.invoke"
SUPERVAIZER_SURFACE_LOAD_METHOD = "supervaizer/surface.load"
WORKSPACE_BINDING_BOOTSTRAP_ACTIONS = frozenset({
    WORKSPACE_BINDING_OPTIONS_ACTION,
    WORKSPACE_BINDING_CREATE_ACTION,
})
WORKSPACE_BINDING_BOOTSTRAP_SURFACES = frozenset({WORKSPACE_BINDING_CREATE_SURFACE})

JSON_RPC_METHOD_NOT_FOUND = -32601
JSON_RPC_INVALID_PARAMS = -32602
JSON_RPC_ACTION_NOT_REGISTERED = -32010
JSON_RPC_SURFACE_NOT_REGISTERED = -32011
JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED = -32030
JSON_RPC_INTERNAL_ERROR = -32603
_JOB_PARAMETER_FIELDS = frozenset({
    "encrypted_agent_parameters",
    "agent_parameters",
    "_agent_parameters",
})

ActionHandler = Callable[
    [V2ActionRequest],
    V2ActionResult | dict[str, Any] | Awaitable[V2ActionResult | dict[str, Any]],
]
SurfaceHandler = Callable[
    [V2SurfaceRequest],
    V2SurfaceResult | dict[str, Any] | Awaitable[V2SurfaceResult | dict[str, Any]],
]
ActionHandlerKey = tuple[str, str]
SurfaceHandlerKey = tuple[str, str]


class JsonRpcRequest(ContractModel):
    jsonrpc: Literal["2.0"] = "2.0"
    id: str | int | None = None
    method: str
    params: dict[str, Any] = Field(default_factory=dict)


class JsonRpcError(ContractModel):
    code: int
    message: str
    data: dict[str, Any] | None = None


class JsonRpcResponse(ContractModel):
    jsonrpc: Literal["2.0"] = "2.0"
    id: str | int | None = None
    result: dict[str, Any] | None = None
    error: JsonRpcError | None = None


def register_v2_action_handler(
    server: Server,
    action: str,
    handler: ActionHandler,
    *,
    agent_slug: str | None = None,
) -> None:
    """Register a Supervaizer v2 action handler for the current server process."""
    handlers = _get_action_handlers(server)
    handlers[_action_handler_key(_resolve_agent_slug(server, agent_slug), action)] = (
        handler
    )


def register_v2_surface_handler(
    server: Server,
    surface: str,
    handler: SurfaceHandler,
    *,
    agent_slug: str | None = None,
) -> None:
    """Register a Supervaizer v2 A2UI surface handler for the current server process."""
    handlers = _get_surface_handlers(server)
    handlers[_surface_handler_key(_resolve_agent_slug(server, agent_slug), surface)] = (
        handler
    )


async def dispatch_json_rpc(
    server: Server,
    body: dict[str, Any],
    *,
    workspace_authorization_token: str | None = None,
) -> JsonRpcResponse:
    """Dispatch one A2A JSON-RPC request."""
    try:
        request = JsonRpcRequest.model_validate(body)
    except ValidationError as exc:
        return _json_rpc_error(
            request_id=body.get("id"),
            code=JSON_RPC_INVALID_PARAMS,
            message="Invalid JSON-RPC request",
            data={"errors": exc.errors(include_context=False, include_input=False)},
        )

    if request.method == SUPERVAIZER_ACTION_INVOKE_METHOD:
        return await _dispatch_action(
            server,
            request,
            workspace_authorization_token=workspace_authorization_token,
        )
    if any(
        isinstance(payload, dict) and _JOB_PARAMETER_FIELDS.intersection(payload)
        for payload in (
            request.params,
            request.params.get("action_request"),
            request.params.get("surface_request"),
        )
    ):
        return _invalid_encrypted_agent_parameters(request.id)
    if request.method == SUPERVAIZER_SURFACE_LOAD_METHOD:
        return await _dispatch_surface(
            server,
            request,
            workspace_authorization_token=workspace_authorization_token,
        )

    return _json_rpc_error(
        request_id=request.id,
        code=JSON_RPC_METHOD_NOT_FOUND,
        message=f"Method not found: {request.method}",
    )


async def _dispatch_action(
    server: Server,
    request: JsonRpcRequest,
    *,
    workspace_authorization_token: str | None = None,
) -> JsonRpcResponse:
    try:
        action_request = _validate_action_request(request.params)
    except ValidationError as exc:
        return _json_rpc_error(
            request_id=request.id,
            code=JSON_RPC_INVALID_PARAMS,
            message="Invalid Supervaizer v2 action request",
            data={"errors": exc.errors(include_context=False, include_input=False)},
        )

    action_request = action_request.model_copy(update={"workspace_authorization": None})
    verified_workspace = None
    if _action_requires_workspace_authorization(action_request.action):
        try:
            verified_workspace = await _authorize_workspace(
                server,
                token=workspace_authorization_token,
                required_scopes=[
                    SUPERVAIZER_ACTION_INVOKE_METHOD,
                    action_request.action,
                ],
                request_workspace=action_request.workspace,
                agent_slug=action_request.agent_slug,
            )
        except WorkspaceAuthorizationError as exc:
            return _json_rpc_error(
                request_id=request.id,
                code=JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED,
                message=exc.message,
                data={"code": exc.code},
            )
    action_request = action_request.model_copy(
        update={"workspace_authorization": verified_workspace}
    )
    envelope = action_request.encrypted_agent_parameters
    if envelope is not None:
        try:
            action_request._agent_parameters = _load_job_parameters(
                server, action_request, verified_workspace, envelope
            )
        except (InvalidTag, ValueError):
            return _invalid_encrypted_agent_parameters(request.id)
        action_request.encrypted_agent_parameters = None

    handler = _get_action_handlers(server).get(
        _action_handler_key(action_request.agent_slug, action_request.action)
    )
    if handler is None:
        return _json_rpc_error(
            request_id=request.id,
            code=JSON_RPC_ACTION_NOT_REGISTERED,
            message=f"Action handler not registered: {action_request.action}",
            data={
                "agent_slug": action_request.agent_slug,
                "action": action_request.action,
            },
        )

    try:
        handler_result = handler(action_request)
        if isawaitable(handler_result):
            handler_result = await handler_result
        result = V2ActionResult.model_validate(handler_result)
        publish_v2_event(
            server,
            A2A_EFFECT_EVENT,
            {
                "agent_slug": action_request.agent_slug,
                "action": action_request.action,
                "request_id": action_request.request_id,
                "effects": [
                    effect.model_dump(mode="json", exclude_none=True)
                    for effect in result.effects
                ],
            },
        )
    except Exception:
        # Handler exceptions can contain values supplied to provider SDKs.
        log.opt(exception=envelope is None).error(
            "[A2A] Supervaizer v2 action handler failed: agent_slug={} action={}",
            action_request.agent_slug,
            action_request.action,
        )
        return _json_rpc_error(
            request_id=request.id,
            code=JSON_RPC_INTERNAL_ERROR,
            message="Action handler failed",
            data={
                "agent_slug": action_request.agent_slug,
                "action": action_request.action,
            },
        )

    return JsonRpcResponse(
        id=request.id,
        result=result.model_dump(mode="json", exclude_none=True),
    )


def _load_job_parameters(
    server: Server,
    request: V2ActionRequest,
    workspace: V2VerifiedWorkspaceContext | None,
    envelope: str,
) -> dict[str, SecretStr]:
    if (
        request.action != "job.start"
        or not request.job_id
        or workspace is None
        or workspace.grant_id == LOCAL_MODE_WORKSPACE_GRANT_ID
    ):
        raise ValueError("Encrypted job parameters require an authorized job.start")
    agent = next(
        (agent for agent in server.agents if agent.slug == request.agent_slug), None
    )
    if (
        agent is None
        or agent.supervaizer_v2_registration is None
        or not agent.supervaizer_v2_registration.capabilities.encrypted_job_parameters
        or agent.parameters_setup is None
    ):
        raise ValueError("The agent has not enabled encrypted job parameters")
    return decrypt_job_parameters(
        envelope,
        server.private_key,
        workspace_id=workspace.workspace_id,
        agent_slug=request.agent_slug,
        job_id=request.job_id,
        declared_names=agent.parameters_setup.definitions,
    )


def _invalid_encrypted_agent_parameters(
    request_id: str | int | None,
) -> JsonRpcResponse:
    return _json_rpc_error(
        request_id=request_id,
        code=JSON_RPC_INVALID_PARAMS,
        message="Could not validate encrypted job parameters",
        data={"code": "invalid_encrypted_agent_parameters"},
    )


async def _dispatch_surface(
    server: Server,
    request: JsonRpcRequest,
    *,
    workspace_authorization_token: str | None = None,
) -> JsonRpcResponse:
    try:
        surface_request = _validate_surface_request(request.params)
    except ValidationError as exc:
        return _json_rpc_error(
            request_id=request.id,
            code=JSON_RPC_INVALID_PARAMS,
            message="Invalid Supervaizer v2 surface request",
            data={"errors": exc.errors(include_context=False)},
        )

    surface_request = surface_request.model_copy(
        update={"workspace_authorization": None}
    )
    verified_workspace = None
    if _surface_requires_workspace_authorization(surface_request.surface):
        try:
            verified_workspace = await _authorize_workspace(
                server,
                token=workspace_authorization_token,
                required_scopes=[
                    SUPERVAIZER_SURFACE_LOAD_METHOD,
                    surface_request.surface,
                ],
                request_workspace=surface_request.workspace,
                agent_slug=surface_request.agent_slug,
            )
        except WorkspaceAuthorizationError as exc:
            return _json_rpc_error(
                request_id=request.id,
                code=JSON_RPC_WORKSPACE_AUTHORIZATION_FAILED,
                message=exc.message,
                data={"code": exc.code},
            )
    surface_request = surface_request.model_copy(
        update={"workspace_authorization": verified_workspace}
    )

    handler = _get_surface_handlers(server).get(
        _surface_handler_key(surface_request.agent_slug, surface_request.surface)
    )
    if handler is None:
        return _json_rpc_error(
            request_id=request.id,
            code=JSON_RPC_SURFACE_NOT_REGISTERED,
            message=f"Surface handler not registered: {surface_request.surface}",
            data={
                "agent_slug": surface_request.agent_slug,
                "surface": surface_request.surface,
            },
        )

    try:
        handler_result = handler(surface_request)
        if isawaitable(handler_result):
            handler_result = await handler_result
        result = V2SurfaceResult.model_validate(handler_result)
    except Exception:
        log.exception(
            "[A2A] Supervaizer v2 surface handler failed: agent_slug={} surface={}",
            surface_request.agent_slug,
            surface_request.surface,
        )
        return _json_rpc_error(
            request_id=request.id,
            code=JSON_RPC_INTERNAL_ERROR,
            message="Surface handler failed",
            data={
                "agent_slug": surface_request.agent_slug,
                "surface": surface_request.surface,
            },
        )

    return JsonRpcResponse(id=request.id, result=result.model_dump(mode="json"))


async def _authorize_workspace(
    server: Server,
    *,
    token: str | None,
    required_scopes: list[str],
    request_workspace: V2WorkspaceContext,
    agent_slug: str,
) -> V2VerifiedWorkspaceContext | None:
    # Local mode replaces only the "not configured" failure; any configured
    # verifier or Studio account keeps the fail-closed token check.
    if local_mode_workspace_authorization_bypassed(server):
        return build_local_mode_workspace_context(
            server=server,
            required_scopes=required_scopes,
            request_workspace=request_workspace,
            agent_slug=agent_slug,
        )
    return await verify_workspace_authorization_for_request_async(
        server=server,
        token=token,
        required_scopes=required_scopes,
        request_workspace=request_workspace,
        agent_slug=agent_slug,
        require_configured=True,
    )


def _validate_action_request(params: dict[str, Any]) -> V2ActionRequest:
    action_payload = params.get("action_request", params)
    return V2ActionRequest.model_validate(action_payload)


def _validate_surface_request(params: dict[str, Any]) -> V2SurfaceRequest:
    surface_payload = params.get("surface_request", params)
    return V2SurfaceRequest.model_validate(surface_payload)


def _action_requires_workspace_authorization(action: str) -> bool:
    return action not in WORKSPACE_BINDING_BOOTSTRAP_ACTIONS


def _surface_requires_workspace_authorization(surface: str) -> bool:
    return surface not in WORKSPACE_BINDING_BOOTSTRAP_SURFACES


def _get_action_handlers(server: Server) -> dict[ActionHandlerKey, ActionHandler]:
    state = server.app.state
    handlers = getattr(state, "supervaizer_v2_action_handlers", None)
    if handlers is None:
        handlers = {}
        state.supervaizer_v2_action_handlers = handlers
    return handlers


def _get_surface_handlers(
    server: Server,
) -> dict[SurfaceHandlerKey, SurfaceHandler]:
    state = server.app.state
    handlers = getattr(state, "supervaizer_v2_surface_handlers", None)
    if handlers is None:
        handlers = {}
        state.supervaizer_v2_surface_handlers = handlers
    return handlers


def _resolve_agent_slug(server: Server, agent_slug: str | None) -> str:
    agent_slugs = {agent.slug for agent in server.agents}
    if agent_slug:
        if agent_slug not in agent_slugs:
            raise ValueError(f"Unknown agent_slug for v2 action handler: {agent_slug}")
        return agent_slug
    if len(agent_slugs) == 1:
        return next(iter(agent_slugs))
    raise ValueError("agent_slug is required for multi-agent v2 action handlers")


def _action_handler_key(agent_slug: str, action: str) -> ActionHandlerKey:
    return (agent_slug, action)


def _surface_handler_key(agent_slug: str, surface: str) -> SurfaceHandlerKey:
    return (agent_slug, surface)


def _json_rpc_error(
    *,
    request_id: str | int | None,
    code: int,
    message: str,
    data: dict[str, Any] | None = None,
) -> JsonRpcResponse:
    return JsonRpcResponse(
        id=request_id,
        error=JsonRpcError(code=code, message=message, data=data),
    )
