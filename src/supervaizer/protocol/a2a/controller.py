# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A2A JSON-RPC controller methods for Supervaizer v2."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from inspect import isawaitable
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from cryptography.exceptions import InvalidTag
from pydantic import BaseModel, Field, SecretStr, ValidationError

from ...common import log
from ...contracts import (
    WORKSPACE_BINDING_CREATE_ACTION,
    WORKSPACE_BINDING_CREATE_SURFACE,
    WORKSPACE_BINDING_OPTIONS_ACTION,
    ActionRequest,
    ActionResult,
    ContractModel,
    SurfaceRequest,
    SurfaceResult,
    VerifiedWorkspaceContext,
    WorkspaceContext,
)
from ...controller_registry import (
    ActionHandler,
    ActionHandlerKey,  # noqa: F401 - public name of this module since 2.0
    Controller,
    SurfaceHandler,
    SurfaceHandlerKey,  # noqa: F401 - public name of this module since 2.0
    resolve_controller,
)
from ...workspace_authorization import (
    LOCAL_MODE_WORKSPACE_GRANT_ID,
    WorkspaceAuthorizationError,
    build_local_mode_workspace_context,
    local_mode_workspace_authorization_bypassed,
    verify_workspace_authorization_for_request_async,
)
from .events import A2A_EFFECT_EVENT
from .job_parameters import decrypt_job_parameters
from .job_report import reporting_job_end

_Result = TypeVar("_Result", bound=BaseModel)

if TYPE_CHECKING:
    from ...server import Server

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


@dataclass(frozen=True)
class PreparedCall:
    """A request that passed validation and the workspace check. Nothing ran yet."""

    # (method, workspace id, agent slug, action or surface)
    scope: tuple[str, str, str, str]
    run: Callable[[], Awaitable[JsonRpcResponse]]


def register_action_handler(
    server: Controller | Server,
    action: str,
    handler: ActionHandler,
    *,
    agent_slug: str | None = None,
) -> None:
    """Register a Supervaizer v2 action handler on a controller or a server.

    The first argument keeps its pre-``Controller`` name, ``server``.
    """
    resolve_controller(server).register_action(action, handler, agent_slug=agent_slug)


def register_surface_handler(
    server: Controller | Server,
    surface: str,
    handler: SurfaceHandler,
    *,
    agent_slug: str | None = None,
) -> None:
    """Register a Supervaizer v2 A2UI surface handler on a controller or a server.

    The first argument keeps its pre-``Controller`` name, ``server``.
    """
    resolve_controller(server).register_surface(surface, handler, agent_slug=agent_slug)


async def dispatch_json_rpc(
    server: Controller | Server,
    body: dict[str, Any],
    *,
    workspace_authorization_token: str | None = None,
) -> JsonRpcResponse:
    """Dispatch one A2A JSON-RPC request on a controller or a server.

    The first argument keeps its pre-``Controller`` name, ``server``.
    """
    prepared = await prepare_json_rpc(
        server, body, workspace_authorization_token=workspace_authorization_token
    )
    if isinstance(prepared, JsonRpcResponse):
        return prepared
    return await prepared.run()


async def prepare_json_rpc(
    server: Controller | Server,
    body: dict[str, Any],
    *,
    workspace_authorization_token: str | None = None,
) -> PreparedCall | JsonRpcResponse:
    """Validate and authorize one request, without running it.

    Returns the error response of a refused request. A caller that keeps answers
    calls this before it gives a kept answer back.
    """
    controller = resolve_controller(server)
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
        return await _prepare_action(
            controller,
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
        return await _prepare_surface(
            controller,
            request,
            workspace_authorization_token=workspace_authorization_token,
        )

    return _json_rpc_error(
        request_id=request.id,
        code=JSON_RPC_METHOD_NOT_FOUND,
        message=f"Method not found: {request.method}",
    )


async def _prepare_action(
    controller: Controller,
    request: JsonRpcRequest,
    *,
    workspace_authorization_token: str | None = None,
) -> PreparedCall | JsonRpcResponse:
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
                controller,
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
    return PreparedCall(
        scope=(
            request.method,
            action_request.workspace.id,
            action_request.agent_slug,
            action_request.action,
        ),
        run=partial(
            _run_action, controller, request, action_request, verified_workspace
        ),
    )


async def _run_action(
    controller: Controller,
    request: JsonRpcRequest,
    action_request: ActionRequest,
    verified_workspace: VerifiedWorkspaceContext | None,
) -> JsonRpcResponse:
    envelope = action_request.encrypted_agent_parameters
    if envelope is not None:
        try:
            action_request._agent_parameters = _load_job_parameters(
                controller, action_request, verified_workspace, envelope
            )
        except (InvalidTag, ValueError):
            return _invalid_encrypted_agent_parameters(request.id)
        action_request.encrypted_agent_parameters = None

    handler = controller.action_handlers.get((
        action_request.agent_slug,
        action_request.action,
    ))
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
        async with reporting_job_end(controller, action_request) as answered:
            handler_result = handler(action_request)
            if isawaitable(handler_result):
                handler_result = await handler_result
            result = _validated_result(ActionResult, handler_result)
            result = answered(result) or result
        controller.publish_event(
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
    controller: Controller,
    request: ActionRequest,
    workspace: VerifiedWorkspaceContext | None,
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
        (agent for agent in controller.agents if agent.slug == request.agent_slug),
        None,
    )
    if (
        agent is None
        or agent.registration is None
        or not agent.registration.capabilities.encrypted_job_parameters
        or agent.parameters_setup is None
    ):
        raise ValueError("The agent has not enabled encrypted job parameters")
    if controller.private_key is None:
        log.error(
            "[A2A] Encrypted job parameters need a private_key, but this "
            "Controller has none: pass private_key= to Controller"
        )
        raise ValueError("The controller has no private key for job parameters")
    return decrypt_job_parameters(
        envelope,
        controller.private_key,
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


async def _prepare_surface(
    controller: Controller,
    request: JsonRpcRequest,
    *,
    workspace_authorization_token: str | None = None,
) -> PreparedCall | JsonRpcResponse:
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
                controller,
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
    return PreparedCall(
        scope=(
            request.method,
            surface_request.workspace.id,
            surface_request.agent_slug,
            surface_request.surface,
        ),
        run=partial(_run_surface, controller, request, surface_request),
    )


class _InvalidHandlerResult(ValueError):
    """A handler returned a result that does not fit the contract."""


def _validated_result(model: type[_Result], value: Any) -> _Result:
    """Validate a handler result. Its error names places and types, no value.

    The handler log prints this error, and the text of a pydantic error quotes
    the values that it refused.
    """
    try:
        return model.model_validate(value)
    except ValidationError as error:
        where = [(item["type"], item["loc"]) for item in error.errors()]
        raise _InvalidHandlerResult(
            f"Invalid {model.__name__}: {str(where)[:500]}"
        ) from None


async def _run_surface(
    controller: Controller,
    request: JsonRpcRequest,
    surface_request: SurfaceRequest,
) -> JsonRpcResponse:

    handler = controller.surface_handlers.get((
        surface_request.agent_slug,
        surface_request.surface,
    ))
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
        result = _validated_result(SurfaceResult, handler_result)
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
    controller: Controller,
    *,
    token: str | None,
    required_scopes: list[str],
    request_workspace: WorkspaceContext,
    agent_slug: str,
) -> VerifiedWorkspaceContext | None:
    # Local mode replaces only the "not configured" failure; any configured
    # verifier or Studio account keeps the fail-closed token check.
    if local_mode_workspace_authorization_bypassed(controller):
        return build_local_mode_workspace_context(
            server=controller,
            required_scopes=required_scopes,
            request_workspace=request_workspace,
            agent_slug=agent_slug,
        )
    return await verify_workspace_authorization_for_request_async(
        server=controller,
        token=token,
        required_scopes=required_scopes,
        request_workspace=request_workspace,
        agent_slug=agent_slug,
        require_configured=True,
    )


def _validate_action_request(params: dict[str, Any]) -> ActionRequest:
    action_payload = params.get("action_request", params)
    return ActionRequest.model_validate(action_payload)


def _validate_surface_request(params: dict[str, Any]) -> SurfaceRequest:
    surface_payload = params.get("surface_request", params)
    return SurfaceRequest.model_validate(surface_payload)


def _action_requires_workspace_authorization(action: str) -> bool:
    return action not in WORKSPACE_BINDING_BOOTSTRAP_ACTIONS


def _surface_requires_workspace_authorization(surface: str) -> bool:
    return surface not in WORKSPACE_BINDING_BOOTSTRAP_SURFACES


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
