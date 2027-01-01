# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.


from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any, TypeVar

import shortuuid
from pydantic import (
    ConfigDict,
    Field,
    ModelWrapValidatorHandler,
    field_validator,
    model_validator,
)

from supervaizer.common import (
    ApiResult,
    SvBaseModel,
    log,
    payload_bytes,
    restore_list,
    restore_model,
    singleton,
)
from supervaizer.job_push import StaleRevisionResult, refuse_workspace_number
from supervaizer.lifecycle import EntityEvents, EntityStatus
from supervaizer.rule_controls import RuleCheckpointGate, run_guarded_step
from supervaizer.storage import PersistentEntityLifecycle, StorageManager

if TYPE_CHECKING:
    from supervaizer.account import Account


T = TypeVar("T")


class CaseNodeUpdate(SvBaseModel):
    """An update to a case node."""

    index: int | None = None  # added in Case.update
    cost: float | None = None
    name: str | None = None
    # Todo: test with non-serializable objects. Make sure it works.
    payload: dict[str, Any] | None = None
    is_final: bool = False
    upsert: bool = False  # if True, Studio updates the existing step at the same index instead of creating a new one
    error: str | None = None
    scheduled_at: datetime | None = None  # When to execute (UTC)
    scheduled_method: str | None = None  # Agent method dotted path
    scheduled_params: dict[str, Any] | None = None  # Params for the method
    scheduled_status: str | None = (
        None  # pending, executing, completed, failed, cancelled
    )
    awaiting_input: bool = False  # set by Case.request_human_input
    # The storage mark of a scheduled step: True when each change of its status is
    # stored. A stored step without it comes from 2.2.2 or earlier and can show
    # ``pending`` after it ran. Not sent to Studio. False is not written: 2.2.2
    # cannot build a ``CaseNodeUpdate`` from a record with this field.
    schedule_tracked: bool = Field(default=False, exclude_if=lambda mark: not mark)

    @model_validator(mode="wrap")
    @classmethod
    def _read_stored_mark(
        cls, value: Any, handler: ModelWrapValidatorHandler["CaseNodeUpdate"]
    ) -> "CaseNodeUpdate":
        """Read a stored step without the mark as not marked."""
        if isinstance(value, dict):
            value = {"schedule_tracked": False, **value}
        return handler(value)

    def __setattr__(self, name: str, value: Any) -> None:
        """Mark a step that gets its first time after its creation."""
        if (
            name == "scheduled_at"
            and value is not None
            and self.__dict__.get("scheduled_at") is None
        ):
            super().__setattr__("schedule_tracked", True)
        super().__setattr__(name, value)

    def __init__(
        self,
        cost: float | None = None,
        name: str | None = None,
        payload: dict[str, Any] | None = None,
        is_final: bool = False,
        upsert: bool = False,
        index: int | None = None,
        error: str | None = None,
        scheduled_at: datetime | None = None,
        scheduled_method: str | None = None,
        scheduled_params: dict[str, Any] | None = None,
        scheduled_status: str | None = None,
        awaiting_input: bool = False,
        schedule_tracked: bool | None = None,
    ) -> None:
        """Initialize a CaseNodeUpdate.

        Args:
            cost (float): Cost of the update
            name (str): Name of the update
            payload (Dict[str, Any]): Additional data for the update - when a question is requested to the user, the payload is the question
            is_final (bool): Whether this is the final update. Default to False
            index (int): Index of the node to update. This is set by Case.update()
            error (Optional[str]): Error message if any. Default to None
            schedule_tracked (Optional[bool]): Set by the SDK, do not pass it. None marks a new scheduled step

        When payload contains a question (supervaizer_form):
            payload = {
                "supervaizer_form": {
                    "question": str,  # The question to ask
                    "answer": {
                        "fields": [
                            {
                                "name": str,        # Field name
                                "description": str, # Field description
                                "type": type,      # Field type (e.g. bool)
                                "field_type": str, # Field type name (e.g. "BooleanField")
                                "required": bool   # Whether field is required
                            },
                            # ... additional fields
                        ]
                    }
                }
            }
        """
        # Use model_construct rather than passing arguments to __init__
        values = {
            "cost": cost,
            "name": name,
            "payload": payload,
            "is_final": is_final,
            "upsert": upsert,
            "index": index,
            "error": error,
            "scheduled_at": scheduled_at,
            "scheduled_method": scheduled_method,
            "scheduled_params": scheduled_params,
            "scheduled_status": scheduled_status,
            "awaiting_input": awaiting_input,
            "schedule_tracked": scheduled_at is not None
            if schedule_tracked is None
            else schedule_tracked,
        }
        object.__setattr__(self, "__dict__", {})
        object.__setattr__(self, "__pydantic_fields_set__", set())
        object.__setattr__(self, "__pydantic_extra__", None)
        object.__setattr__(self, "__pydantic_private__", None)

        # Update the model fields without calling the SvBaseModel.__init__
        for key, value in values.items():
            setattr(self, key, value)

    @classmethod
    def restore(cls, stored: dict[str, Any]) -> "CaseNodeUpdate":
        """Rebuild a stored step with validation, which ``__init__`` skips.

        Raises:
            RestoreError: when the record does not validate.
        """
        return restore_model(cls, stored)

    def settle_after_restart(self) -> bool:
        """Close a scheduled step that can have run before the restart.

        Returns:
            True when the step changed and its case must be stored.
        """
        if self.scheduled_at is None:
            return False
        if self.scheduled_status == "executing":
            self.scheduled_status = "failed"
            self.error = (
                "The controller stopped during this step. Its action can have "
                "run, so it was not run again."
            )
            return True
        if self.scheduled_status != "pending" or self.schedule_tracked:
            return False
        if not self.has_usable_time:
            return False  # the scheduler fails it, with the reason
        if self.scheduled_at <= datetime.now(UTC):
            self.scheduled_status = "failed"
            self.error = (
                "supervaizer 2.2.2 or earlier stored this step, and did not store "
                "if it ran. Its action can have run, so it was not run again."
            )
        self.schedule_tracked = True
        return True

    @property
    def is_scheduled(self) -> bool:
        return self.scheduled_at is not None

    @property
    def has_usable_time(self) -> bool:
        """``scheduled_at`` is a datetime with a time zone. ``__init__`` checks no type."""
        return (
            isinstance(self.scheduled_at, datetime)
            and self.scheduled_at.utcoffset() is not None
        )

    def is_due(self, now: datetime) -> bool:
        """The step waits and its time has passed."""
        return (
            self.scheduled_at is not None
            and self.scheduled_status == "pending"
            and self.has_usable_time
            and self.scheduled_at <= now
        )

    @property
    def registration_info(self) -> dict[str, Any]:
        """Returns registration info for the case node update"""
        # Serialize payload to convert type objects to strings for JSON serialization
        serialized_payload = (
            self.serialize_value(self.payload) if self.payload else None
        )
        info = {
            "index": self.index,
            "name": self.name,
            "error": self.error,
            "cost": self.cost,
            "payload": serialized_payload,
            "is_final": self.is_final,
            "upsert": self.upsert,
        }
        if self.scheduled_at:
            info["scheduled_at"] = self.scheduled_at.isoformat()
        if self.scheduled_method:
            info["scheduled_method"] = self.scheduled_method
        if self.scheduled_status:
            info["scheduled_status"] = self.scheduled_status
        return info


class CaseNodeType(Enum):
    """
    CaseNodeType is an enum that represents the type of a case note.
    """

    CHAT = "chat"
    TRIGGER = "trigger"
    NOTIFICATION = "notification"
    STATUS_UPDATE = "status_update"
    INTERMEDIARY_DELIVERY = "intermediary_delivery"
    HITL = "human_in_the_loop"
    DELIVERABLE = "deliverable"
    VALIDATION = "validation"
    DELIVERY = "delivery"
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class CaseNode(SvBaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str
    type: CaseNodeType
    # Runtime type is ``Callable[..., CaseNodeUpdate] | None``. Declared as ``Any`` so Pydantic JSON
    # Schema / FastAPI OpenAPI never emit ``CallableSchema`` (SkipJsonSchema on Callable is not
    # enough for $ref / definitions generation in Pydantic 2.12+).
    factory: Any = None
    description: str = ""
    can_be_confirmed: bool = False

    def __call__(self, *args: Any, **kwargs: Any) -> CaseNodeUpdate:
        """Make it callable directly."""
        if self.factory is None:
            raise ValueError("CaseNode factory is not set")
        return self.factory(*args, **kwargs)

    @property
    def registration_info(self) -> dict[str, Any]:
        """Returns registration info for the case node"""
        return {
            "name": self.name,
            "type": self.type.value,
            "description": self.description,
            "can_be_confirmed": self.can_be_confirmed,
        }


class CaseNodes(SvBaseModel):
    nodes: list[CaseNode] = []

    def get(self, name: str) -> CaseNode | None:
        return next((node for node in self.nodes if node.name == name), None)

    def node_index(self, name: str, *, start: int = 1) -> int:
        """Return the stable 1-based index for a named case node."""
        for offset, node in enumerate(self.nodes):
            if node.name == name:
                return start + offset
        raise ValueError(f"Case node {name!r} not found")

    def make_update(
        self,
        name: str,
        *,
        payload: dict[str, Any] | None = None,
        cost: float = 0.0,
        is_final: bool = False,
        upsert_to: str | None = None,
    ) -> CaseNodeUpdate:
        """Build a CaseNodeUpdate with an index derived from this node set."""
        target_name = upsert_to or name
        return CaseNodeUpdate(
            name=name,
            cost=cost,
            payload=payload or {},
            is_final=is_final,
            index=self.node_index(target_name),
            upsert=upsert_to is not None,
        )

    @property
    def registration_info(self) -> dict[str, Any]:
        """Returns registration info for the case nodes"""
        return {
            "nodes": [node.registration_info for node in self.nodes],
        }


class CaseAbstractModel(SvBaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    id: str
    job_id: str
    name: str
    account: "Account"
    description: str
    status: EntityStatus
    updates: list[CaseNodeUpdate] = []
    total_cost: float = 0.0
    final_delivery: dict[str, Any] | None = None
    started_at: datetime | None = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Agent-provided domain metadata (e.g. contact context)",
    )
    workspace: str | None = Field(
        default=None,
        description=(
            "Slug of the workspace of the job, from account.job_workspace(request). "
            "The case posts go there. None: they go to the workspace of the "
            "account (an HTTP controller with a request that names no workspace)."
        ),
    )

    @field_validator("workspace", mode="before")
    @classmethod
    def _refuse_an_integer(cls, value: Any) -> Any:
        """An integer is never a slug. Each post checks the text of a slug."""
        if isinstance(value, int):
            refuse_workspace_number("Case", value)
        return value


def _same_studio(one: "Account", other: "Account") -> bool:
    return (one.workspace_id, one.api_url.rstrip("/")) == (
        other.workspace_id,
        other.api_url.rstrip("/"),
    )


class Case(CaseAbstractModel):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        Cases().add_case(self)
        self._persist()

    @classmethod
    def restore(cls, stored: dict[str, Any], account: "Account | None") -> "Case":
        """Rebuild a stored case. It is not registered and not saved.

        ``account`` is the live account of the controller. A case of the same
        workspace and Studio address uses it: the stored copy can have an old API
        key, and it does not know that the controller dials out.

        Raises:
            RestoreError: when the record does not validate.
        """
        steps = restore_list(
            CaseNodeUpdate.restore, "updates", stored.get("updates", [])
        )
        case = restore_model(cls, {**stored, "updates": steps})
        if account is not None and _same_studio(case.account, account):
            case.account = account
        return case

    @property
    def uri(self) -> str:
        return f"case:{self.id}"

    @property
    def case_ref(self) -> str:
        return f"{self.job_id}-{self.id}"

    @property
    def calculated_cost(self) -> float:
        return sum(update.cost or 0.0 for update in self.updates)

    def _prepare_update(self, update: CaseNodeUpdate) -> None:
        update.index = len(self.updates) + 1
        if update.error:
            _success, _error = PersistentEntityLifecycle.handle_event(
                self, EntityEvents.ERROR_ENCOUNTERED
            )
            log.warning(
                f"[Case update] CaseRef {self.case_ref} has an error: "
                f"error_bytes={payload_bytes(update.error)}"
            )
            assert self.status == EntityStatus.FAILED

    def _persist(self) -> None:
        storage = StorageManager()
        storage.save_object("Case", self.to_dict)

    def _persist_steps(self) -> None:
        """Store the steps only: a full save undoes a change from an admin page.

        Raises:
            LookupError: when the case is not in storage. It is not added again.
        """
        steps = SvBaseModel.serialize_value(self.model_dump(include={"updates"}))
        if not StorageManager().update_object("Case", self.id, steps):
            raise LookupError(f"Case {self.id} is not in storage: it was deleted")

    def change_scheduled_step(self, update: CaseNodeUpdate, **changes: Any) -> None:
        """Change fields of a scheduled step and store them, or change nothing.

        Raises:
            LookupError: when the case is not in storage, or no longer has the step.
            Exception: the error of the store, when it refuses the change.
        """
        if not any(step is update for step in self.updates):
            raise LookupError(f"Case {self.id} no longer has the step {update.name}")
        previous = {name: getattr(update, name) for name in changes}
        try:
            for name, value in changes.items():
                setattr(update, name, value)
            self._persist_steps()
        except Exception:
            for name, value in previous.items():
                setattr(update, name, value)
            raise

    def finish_scheduled_step(
        self, update: CaseNodeUpdate, status: str, error: str | None = None
    ) -> None:
        """Set the final status of a scheduled step, and ``error`` if given. Store it.

        The step keeps this status when the store refuses it: the action is over.
        """
        update.scheduled_status = status
        if error is not None:
            update.error = error
        try:
            self._persist_steps()
        except Exception as exc:
            log.error(
                f"[Scheduled step] Status {status!r} of {update.name} in case "
                f"{self.id} was not stored: {exc}"
            )

    async def update(self, updateCaseNode: CaseNodeUpdate, **kwargs: Any) -> None:
        self._prepare_update(updateCaseNode)
        await self.account.send_update_case(self, updateCaseNode)
        self.updates.append(updateCaseNode)
        self._persist()

    async def run_guarded_step(
        self,
        *,
        gate: RuleCheckpointGate,
        step_id: str,
        occurrence_id: str,
        before_context: dict[str, Any],
        effect: Callable[[], Awaitable[T]],
        after_context: Callable[[T], dict[str, Any]],
        advance: Callable[[T], Awaitable[Any]] | None = None,
    ) -> T:
        """Explicitly gate an effect and its subsequent case advancement."""
        await self.sync_rule_checkpoint_case()
        return await run_guarded_step(
            gate=gate,
            case=self,
            step_id=step_id,
            occurrence_id=occurrence_id,
            before_context=before_context,
            effect=effect,
            after_context=after_context,
            advance=advance,
        )

    async def sync_rule_checkpoint_case(self) -> None:
        """Ensure Studio has the case row required by a rule checkpoint."""
        if self.metadata.get("_rule_checkpoint_case_registered"):
            return
        result = await self.account.send_start_case(self)
        if result is None or isinstance(result, StaleRevisionResult):
            raise RuntimeError(
                "Studio did not confirm rule checkpoint case registration"
            )
        self.metadata["_rule_checkpoint_case_registered"] = True
        self._persist()

    def update_sync(self, updateCaseNode: CaseNodeUpdate, **kwargs: Any) -> None:
        self._prepare_update(updateCaseNode)
        self.account.send_update_case_sync(self, updateCaseNode)
        self.updates.append(updateCaseNode)
        self._persist()

    async def patch_step(self, index: int, updateCaseNode: CaseNodeUpdate) -> None:
        """Update an existing step at the given index instead of appending a new one.

        Sets upsert=True so Studio performs an update_or_create on the step at that index.
        Use this when a later event should enrich or complete a previously sent step
        (e.g. adding completion metadata to a previously started step).
        """
        updateCaseNode.index = index
        updateCaseNode.upsert = True
        await self.account.send_update_case(self, updateCaseNode)
        # Update the matching entry in the in-memory registry
        for i, existing in enumerate(self.updates):
            if existing.index == index:
                self.updates[i] = updateCaseNode
                break
        else:
            # Studio now holds this step: later pushes must send it too.
            self.updates.append(updateCaseNode)
        self._persist()

    def patch_step_sync(self, index: int, updateCaseNode: CaseNodeUpdate) -> None:
        """Sync entry point for updating an existing step."""
        updateCaseNode.index = index
        updateCaseNode.upsert = True
        self.account.send_update_case_sync(self, updateCaseNode)
        for i, existing in enumerate(self.updates):
            if existing.index == index:
                self.updates[i] = updateCaseNode
                break
        else:
            # Studio now holds this step: later pushes must send it too.
            self.updates.append(updateCaseNode)
        self._persist()

    async def request_human_input(
        self, updateCaseNode: CaseNodeUpdate, message: str, **kwargs: Any
    ) -> None:
        updateCaseNode.index = len(self.updates) + 1
        updateCaseNode.awaiting_input = True
        log.debug(
            f"[Update case human_input] CaseRef {self.case_ref} "
            f"index={updateCaseNode.index} "
            f"payload_bytes={payload_bytes(updateCaseNode.payload)}"
        )
        await self.account.send_update_case(self, updateCaseNode)
        PersistentEntityLifecycle.handle_event(self, EntityEvents.AWAITING_ON_INPUT)
        self.updates.append(updateCaseNode)
        self._persist()

    def request_human_input_sync(
        self, updateCaseNode: CaseNodeUpdate, message: str, **kwargs: Any
    ) -> None:
        updateCaseNode.index = len(self.updates) + 1
        updateCaseNode.awaiting_input = True
        log.debug(
            f"[Update case human_input] CaseRef {self.case_ref} "
            f"index={updateCaseNode.index} "
            f"payload_bytes={payload_bytes(updateCaseNode.payload)}"
        )
        self.account.send_update_case_sync(self, updateCaseNode)
        PersistentEntityLifecycle.handle_event(self, EntityEvents.AWAITING_ON_INPUT)
        self.updates.append(updateCaseNode)
        self._persist()

    async def receive_human_input(
        self, updateCaseNode: CaseNodeUpdate, **kwargs: Any
    ) -> None:
        # Add the update to the case (this handles index, send_update_case, and persistence)
        await self.update(updateCaseNode)
        # Transition from AWAITING to IN_PROGRESS
        PersistentEntityLifecycle.handle_event(self, EntityEvents.INPUT_RECEIVED)

    def receive_human_input_sync(
        self, updateCaseNode: CaseNodeUpdate, **kwargs: Any
    ) -> None:
        self.update_sync(updateCaseNode)
        PersistentEntityLifecycle.handle_event(self, EntityEvents.INPUT_RECEIVED)

    def _prepare_close(
        self,
        case_result: dict[str, Any],
        final_cost: float | None = None,
    ) -> CaseNodeUpdate:
        if any(
            state.get("status") != "allow"
            for state in self.metadata.get("_rule_checkpoints", {}).values()
        ):
            raise RuntimeError("Cannot close a case before rule checkpoints allow it")
        earlier_cost = self.calculated_cost
        self.total_cost = final_cost or earlier_cost
        log.info(
            f"[Close case] CaseRef {self.case_ref} "
            f"result_bytes={payload_bytes(case_result)} - Case cost is {self.total_cost}"
        )
        # Transition from IN_PROGRESS to COMPLETED
        if self.status == EntityStatus.AWAITING:
            # Closing ends the wait: an awaiting case cannot complete directly.
            PersistentEntityLifecycle.handle_event(self, EntityEvents.INPUT_RECEIVED)
        PersistentEntityLifecycle.handle_event(self, EntityEvents.SUCCESSFULLY_DONE)

        # Studio adds up the step costs: the final step carries the rest.
        rest = self.total_cost - earlier_cost
        update = CaseNodeUpdate(
            payload=case_result,
            is_final=True,
            cost=rest if rest > 0 else None,
        )
        update.index = len(self.updates) + 1

        self.final_delivery = case_result
        self.finished_at = datetime.now(UTC)
        return update

    async def close(
        self,
        case_result: dict[str, Any],
        final_cost: float | None = None,
        **kwargs: Any,
    ) -> None:
        """
        Close the case and send the final update to the account.
        """
        update = self._prepare_close(case_result, final_cost)
        await self.account.send_update_case(self, update)
        self.updates.append(update)
        self._persist()

    def close_sync(
        self,
        case_result: dict[str, Any],
        final_cost: float | None = None,
        **kwargs: Any,
    ) -> None:
        update = self._prepare_close(case_result, final_cost)
        self.account.send_update_case_sync(self, update)
        self.updates.append(update)
        self._persist()

    def cancel_scheduled_steps(self) -> None:
        """Cancel all pending scheduled steps for this case, and store that.

        When the store refuses it, the error is raised and the steps stay
        cancelled in memory. Call this again to store them.
        """
        scheduled = [update for update in self.updates if update.is_scheduled]
        if not scheduled:
            return
        for update in scheduled:
            if update.scheduled_status == "pending":
                update.scheduled_status = "cancelled"
        try:
            self._persist_steps()
        except LookupError as exc:
            log.warning(f"[Scheduled step] Cancellation not stored: {exc}")

    @property
    def registration_info(self) -> dict[str, Any]:
        """Returns registration info for the case"""
        return {
            "case_id": self.id,
            "job_id": self.job_id,
            "case_ref": self.case_ref,
            "name": self.name,
            "description": self.description,
            "status": self.status.value,
            "updates": [update.registration_info for update in self.updates],
            "total_cost": self.total_cost,
            "final_delivery": self.final_delivery,
            "metadata": SvBaseModel.serialize_value(self.metadata),
        }

    @classmethod
    def _create_started_case(
        cls,
        job_id: str,
        name: str,
        account: "Account",
        description: str,
        case_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        *,
        workspace: str | None = None,
    ) -> "Case":
        case = cls(
            id=case_id or shortuuid.uuid(),
            job_id=job_id,
            account=account,
            name=name,
            description=description,
            status=EntityStatus.STOPPED,
            metadata=metadata or {},
            workspace=workspace,
        )
        log.info(f"[Case created] {case.id}")

        from supervaizer.job import Jobs

        job = Jobs().get_job(job_id)
        if job:
            job.add_case_id(case.id)

        # Transition from STOPPED to IN_PROGRESS

        PersistentEntityLifecycle.handle_event(case, EntityEvents.START_WORK)
        return case

    @staticmethod
    def _log_start_result(case: "Case", result: ApiResult | None) -> None:
        if result:
            log.debug(
                f"[Case start] Case {case.id} send to Supervaize with result "
                f"{type(result).__name__} code={result.code}"
            )
        else:
            log.error(
                f"[Case start] §SCCS01 Case {case.id} failed to send to Supervaize"
            )

    @classmethod
    async def start(
        cls,
        job_id: str,
        name: str,
        account: "Account",
        description: str,
        case_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        *,
        workspace: str | None = None,
    ) -> "Case":
        """
        Start a new case.

        ``workspace`` is the slug of the workspace of the job
        (``account.job_workspace(request)``). An outbound controller needs it.

        Raises:
            JobWorkspaceError: when the workspace is missing on an outbound
                account, blank or not a slug. It is checked before the case is
                created, so no case is left behind and a retry with the same
                ``case_id`` works.
        """
        # Before the case exists: a refusal must not leave it registered.
        workspace = account._job_workspace("send_start_case", job_id, workspace)
        case = cls._create_started_case(
            job_id=job_id,
            name=name,
            account=account,
            description=description,
            case_id=case_id,
            metadata=metadata,
            workspace=workspace,
        )
        result = await account.send_start_case(case=case)
        cls._log_start_result(case, result)

        return case

    @classmethod
    def start_sync(
        cls,
        job_id: str,
        name: str,
        account: "Account",
        description: str,
        case_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        *,
        workspace: str | None = None,
    ) -> "Case":
        """Start a new case from sync-only contexts. See ``start``."""
        workspace = account._job_workspace("send_start_case_sync", job_id, workspace)
        case = cls._create_started_case(
            job_id=job_id,
            name=name,
            account=account,
            description=description,
            case_id=case_id,
            metadata=metadata,
            workspace=workspace,
        )
        result = account.send_start_case_sync(case=case)
        cls._log_start_result(case, result)
        return case


@singleton
class Cases:
    """Global registry for all cases, organized by job."""

    def __init__(self) -> None:
        # Structure: {job_id: {case_id: Case}}
        self.cases_by_job: dict[str, dict[str, Case]] = {}

    def reset(self) -> None:
        self.cases_by_job.clear()

    def add_case(self, case: "Case") -> None:
        """Add a case to the registry under its job

        Raises:
            ValueError: If case with same ID already exists for this job
        """
        job_id = case.job_id

        if job_id not in self.cases_by_job:
            self.cases_by_job[job_id] = {}

        if case.id in self.cases_by_job[job_id]:
            raise ValueError(f"Case ID '{case.id}' already exists for job {job_id}")

        self.cases_by_job[job_id][case.id] = case

    def get_case(self, case_id: str, job_id: str | None = None) -> "Case | None":
        """Get a case by its ID. Without ``job_id``, searches all jobs."""
        if job_id:
            return self.cases_by_job.get(job_id, {}).get(case_id)

        for job_cases in self.cases_by_job.values():
            if case_id in job_cases:
                return job_cases[case_id]
        return None

    def get_job_cases(self, job_id: str) -> dict[str, "Case"]:
        """Get all cases for a specific job"""
        return self.cases_by_job.get(job_id, {})

    def get_due_scheduled_steps(self) -> list[tuple]:
        """Return all steps where scheduled_at <= now() and status == 'pending'.

        A time without a time zone is never due: see ``get_steps_without_usable_time``.

        Returns list of (case, step_index, update) tuples.
        """
        now = datetime.now(UTC)
        due = []
        for job_cases in self.cases_by_job.values():
            for case in job_cases.values():
                for i, update in enumerate(case.updates):
                    if update.is_due(now):
                        due.append((case, i, update))
        return due

    def get_steps_without_usable_time(self) -> list[tuple[Case, CaseNodeUpdate]]:
        """Return the waiting steps that no time can start, with their cases."""
        return [
            (case, update)
            for job_cases in self.cases_by_job.values()
            for case in job_cases.values()
            for update in case.updates
            if update.scheduled_status == "pending"
            and update.is_scheduled
            and not update.has_usable_time
        ]

    def __contains__(self, case_id: str) -> bool:
        """Check if case exists in any job's registry"""
        return any(case_id in cases for cases in self.cases_by_job.values())


def rebuild_case_model_forward_refs() -> None:
    """Resolve runtime-only forward references used by Case models."""
    from supervaizer.account import Account

    Case.model_rebuild(_types_namespace={"Account": Account})


rebuild_case_model_forward_refs()
