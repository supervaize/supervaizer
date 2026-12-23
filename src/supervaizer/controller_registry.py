# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The controller registry: what an A2A dispatch needs, with no web framework.

``Controller`` holds the agents, the account, the action and surface handlers,
the keys and the workspace authorization settings that ``dispatch_json_rpc``
reads. ``Server`` owns one and delegates to it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any, Protocol

from .common import log
from .contracts import (
    ActionRequest,
    ActionResult,
    SurfaceRequest,
    SurfaceResult,
    WorkspaceAuthorizationSettings,
)
from .workspace_authorization import validate_workspace_authorization_settings

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

    from .account import Account
    from .protocol.a2a.job_report import JobOrder
    from .protocol.a2a.job_run import JobRun
    from .server import Server

ActionHandler = Callable[
    [ActionRequest],
    ActionResult | dict[str, Any] | Awaitable[ActionResult | dict[str, Any]],
]
SurfaceHandler = Callable[
    [SurfaceRequest],
    SurfaceResult | dict[str, Any] | Awaitable[SurfaceResult | dict[str, Any]],
]
ActionHandlerKey = tuple[str, str]
SurfaceHandlerKey = tuple[str, str]


class ControllerAgent(Protocol):
    """The part of an agent that a dispatch reads. ``supervaizer.Agent`` fits."""

    @property
    def slug(self) -> str: ...

    @property
    def id(self) -> Any: ...

    @property
    def server_agent_id(self) -> Any: ...

    @property
    def registration(self) -> Any: ...

    @property
    def parameters_setup(self) -> Any: ...


class EventSink(Protocol):
    """Receives the events that a dispatch publishes, such as effect events."""

    def publish(self, event: str, data: dict[str, Any]) -> None: ...


# Where a warning about the end of a run sends the reader.
JOB_END_REPORT_DOC = (
    "https://github.com/supervaize/supervaizer/blob/main/docs/"
    "2026_05_SUPERVAIZER.md#report-the-end-of-a-run"
)


def agent_capabilities(agent: ControllerAgent) -> Any:
    """The declared capabilities of an agent, or None."""
    return getattr(getattr(agent, "registration", None), "capabilities", None)


def _warn_undeclared_job_end_report(agents: Sequence[ControllerAgent]) -> None:
    for agent in agents:
        capabilities = agent_capabilities(agent)
        if getattr(capabilities, "job_end_report", None):
            continue
        actions = getattr(capabilities, "actions", ())
        if any(action.id == "job.start" for action in actions):
            log.warning(
                f"[Controller] Agent '{agent.slug}' declares job.start without "
                "capabilities.job_end_report. It starts now. Supervaizer 3.0.0 "
                "will refuse it. Set 'sdk' or 'agent': "
                f"{JOB_END_REPORT_DOC}"
            )


class Controller:
    """Registry of agents and handlers that dispatches A2A requests.

    Build one without FastAPI, register handlers, and pass it to
    ``dispatch_json_rpc``::

        controller = Controller(agents=[agent], account=account)

        @controller.action("job.start", agent_slug=agent.slug)
        async def start(request: ActionRequest) -> ActionResult: ...

    Args:
        agents: The agents that the controller serves. It keeps this object, not
            a copy.
        account: The Studio account. Its presence turns the local-mode bypass
            of workspace authorization off.
        server_id: Stable id of the controller. Workspace authorization needs
            it to build the default audience (``supervaizer-server:<id>``) and
            for local-mode contexts. Dispatch raises an explicit error when
            authorization needs it and it is not set.
        private_key: RSA private key that decrypts job parameters. Encrypted
            parameters fail with a logged error when it is not set.
        workspace_authorization: Settings that verify Studio-signed workspace
            tokens. Invalid settings raise ``ValueError`` here.
        event_sink: Receives the events that dispatch publishes. With no sink,
            an event is dropped, counted in ``dropped_event_count`` and logged
            once at WARNING. The action result still carries its effects.
    """

    def __init__(
        self,
        agents: Sequence[ControllerAgent],
        account: Account | None = None,
        *,
        server_id: str | None = None,
        private_key: RSAPrivateKey | None = None,
        workspace_authorization: WorkspaceAuthorizationSettings
        | dict[str, Any]
        | None = None,
        event_sink: EventSink | None = None,
    ) -> None:
        settings = WorkspaceAuthorizationSettings.model_validate(
            workspace_authorization or {}
        )
        validate_workspace_authorization_settings(settings)
        self.agents = agents
        self.account = account
        self.server_id = server_id
        self.private_key = private_key
        self.workspace_authorization = settings
        self.event_sink = event_sink
        self.action_handlers: dict[ActionHandlerKey, ActionHandler] = {}
        self.surface_handlers: dict[SurfaceHandlerKey, SurfaceHandler] = {}
        self.dropped_event_count = 0
        # Runs of ``start_job_run`` that have not ended: (agent slug, job id) -> run.
        self.job_runs: dict[tuple[str, str], JobRun] = {}
        self.job_tasks: set[asyncio.Task[None]] = set()
        self.job_pushes: set[asyncio.Task[None]] = set()
        # Order of the calls of each job: (agent slug, job id) -> order.
        self.job_orders: dict[tuple[str, str], JobOrder] = {}
        # (agent slug, kind) of the end-of-run warnings that are already logged.
        self.job_report_warnings: set[tuple[str, str]] = set()
        _warn_undeclared_job_end_report(agents)

    @property
    def supervisor_account(self) -> Account | None:
        """Alias of ``account``: the name that the workspace authorization helpers read."""
        return self.account

    def register_action(
        self, action: str, handler: ActionHandler, *, agent_slug: str | None = None
    ) -> ActionHandler:
        """Register an action handler for one agent."""
        key = (self._resolve_agent_slug(agent_slug), action)
        self.action_handlers[key] = handler
        return handler

    def action(
        self, action: str, *, agent_slug: str | None = None
    ) -> Callable[[ActionHandler], ActionHandler]:
        """Decorator form of ``register_action``."""

        def decorator(handler: ActionHandler) -> ActionHandler:
            return self.register_action(action, handler, agent_slug=agent_slug)

        return decorator

    def register_surface(
        self, surface: str, handler: SurfaceHandler, *, agent_slug: str | None = None
    ) -> SurfaceHandler:
        """Register an A2UI surface handler for one agent."""
        key = (self._resolve_agent_slug(agent_slug), surface)
        self.surface_handlers[key] = handler
        return handler

    def surface(
        self, surface: str, *, agent_slug: str | None = None
    ) -> Callable[[SurfaceHandler], SurfaceHandler]:
        """Decorator form of ``register_surface``."""

        def decorator(handler: SurfaceHandler) -> SurfaceHandler:
            return self.register_surface(surface, handler, agent_slug=agent_slug)

        return decorator

    def publish_event(self, event: str, data: dict[str, Any]) -> None:
        """Send an event to the sink, or count and report the drop when there is none."""
        if self.event_sink is not None:
            self.event_sink.publish(event, data)
            return
        self.dropped_event_count += 1
        if self.dropped_event_count == 1:
            log.warning(
                "[Controller] No event sink is configured: event '{}' is dropped, "
                "and so are later events. Pass event_sink= to Controller to "
                "receive them. Action results still carry their effects.",
                event,
            )

    def _resolve_agent_slug(self, agent_slug: str | None) -> str:
        agent_slugs = {agent.slug for agent in self.agents}
        if agent_slug:
            if agent_slug not in agent_slugs:
                raise ValueError(
                    f"Unknown agent_slug for v2 action handler: {agent_slug}"
                )
            return agent_slug
        if len(agent_slugs) == 1:
            return next(iter(agent_slugs))
        raise ValueError("agent_slug is required for multi-agent v2 action handlers")


def resolve_controller(target: Controller | Server) -> Controller:
    """Return the controller of ``target``: itself, or the one a ``Server`` owns."""
    if isinstance(target, Controller):
        return target
    controller = getattr(target, "controller", None)
    if not isinstance(controller, Controller):
        raise TypeError(
            f"Expected a Controller or a Server that owns one, got {type(target).__name__}"
        )
    return controller
