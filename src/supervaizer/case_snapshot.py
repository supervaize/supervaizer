# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Turn a ``Case`` into the ``CaseSnapshot`` of a ``supervaizer.job.updated`` push.

Studio replaces the fields of a case with the snapshot, and matches steps by
their position in the list. So each snapshot is complete: all fields, all steps.
"""

from typing import TYPE_CHECKING, Any

from .common import SvBaseModel
from .contracts import (
    AwaitingFieldDefinition,
    AwaitingState,
    CaseSnapshot,
    FieldOption,
    StepSnapshot,
)
from .lifecycle import EntityStatus

if TYPE_CHECKING:
    from .case import Case, CaseNodeUpdate

# Field types of the ``supervaizer_form`` payload that are not plain strings.
_FIELD_TYPES = {
    "BooleanField": "boolean",
    "IntegerField": "integer",
    "ChoiceField": "select",
}
_STEP_EXTRAS = (
    "payload",
    "error",
    "scheduled_at",
    "scheduled_method",
    "scheduled_status",
)
# A scheduled step that has not run yet is not completed.
_SCHEDULED_STATUS = {"pending": "stopped", "executing": "in_progress"}


def case_snapshot(case: "Case", update: "CaseNodeUpdate | None" = None) -> CaseSnapshot:
    """Return the snapshot of ``case`` with ``update`` at its step position.

    Raises:
        ValueError: when the position of ``update`` leaves a gap in the steps.
    """
    updates = step_updates(case, update)
    # A request for input waits as long as it is the last step.
    waiting = bool(updates) and updates[-1].awaiting_input
    status = case.status.value
    if waiting and not case.status.is_stopped:
        status = EntityStatus.AWAITING.value
    elif case.status == EntityStatus.AWAITING:
        status = EntityStatus.IN_PROGRESS.value

    metadata = {
        key: SvBaseModel.serialize_value(value)
        for key, value in case.metadata.items()
        if not str(key).startswith("_")
    }
    metadata.setdefault("description", case.description)
    if case.final_delivery is not None:
        metadata["result"] = SvBaseModel.serialize_value(case.final_delivery)

    fields: dict[str, Any] = {
        "id": case.id,
        "title": case.name,
        "status": status,
        "metadata": metadata,
        "steps": [
            _step(number, step, cost, waiting=waiting and number == len(updates))
            for number, (step, cost) in enumerate(
                zip(updates, _step_costs(case, updates), strict=True), start=1
            )
        ],
    }
    if case.started_at:
        fields["started_at"] = case.started_at
    if case.finished_at:
        fields["finished_at"] = case.finished_at
    return CaseSnapshot(**fields)


def step_updates(
    case: "Case", update: "CaseNodeUpdate | None"
) -> list["CaseNodeUpdate"]:
    """Return the updates of ``case`` with ``update`` replaced or appended."""
    updates = list(case.updates)
    if update is None:
        return updates
    for position, existing in enumerate(updates):
        if existing.index == update.index:
            updates[position] = update
            return updates
    if update.index != len(updates) + 1:
        raise ValueError(
            f"Case {case.id} has {len(updates)} steps: step {update.index} "
            "cannot be sent, Studio matches steps by position."
        )
    return [*updates, update]


def _step_costs(case: "Case", updates: list["CaseNodeUpdate"]) -> list[float | None]:
    """Return the cost to send for each step.

    Studio adds up the step costs. When a closed case has a total below that sum,
    the latest steps give up the difference.
    """
    costs = [update.cost for update in updates]
    if case.finished_at is None:
        return costs
    excess = sum(cost or 0.0 for cost in costs) - case.total_cost
    for position in reversed(range(len(costs))):
        cost = costs[position]
        if excess > 0 and cost and cost > 0:
            costs[position] = cost - min(cost, excess)
            excess -= min(cost, excess)
    return costs


def _step(
    number: int, update: "CaseNodeUpdate", cost: float | None, *, waiting: bool
) -> StepSnapshot:
    info = update.registration_info
    status = "completed"
    if update.scheduled_status:
        status = _SCHEDULED_STATUS.get(update.scheduled_status, update.scheduled_status)
    if update.error:
        status = "failed"
    fields: dict[str, Any] = {
        "id": str(number),
        "activity": "operation",
        "status": "awaiting" if waiting else status,
        "title": update.name or ("Result" if update.is_final else f"Step {number}"),
        "is_final": update.is_final,
    }
    if cost is not None:
        fields["cost"] = cost
    fields |= {key: info[key] for key in _STEP_EXTRAS if info.get(key) is not None}
    if waiting and (awaiting := _awaiting_form(update)):
        fields["awaiting"] = awaiting
    return StepSnapshot(**fields)


def _awaiting_form(update: "CaseNodeUpdate") -> AwaitingState | None:
    """Map a ``supervaizer_form`` payload to the form that Studio shows.

    Raises:
        ValueError: when Studio cannot show the form. No payload text in it.
    """
    payload = update.payload or {}
    form = payload.get("supervaizer_form")
    if form is None:
        return None
    try:
        return AwaitingState(
            reason=form.get("question") or update.name or "Input required",
            surface="case.step.awaiting",
            action="step.awaiting.submit",
            fields=[_awaiting_field(field) for field in form["answer"]["fields"]],
        )
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        # The type only: the error text can quote the payload.
        raise ValueError(
            "supervaizer_form needs 'answer.fields', a list of valid fields that "
            f"each hold a 'name' ({type(error).__name__})"
        ) from None


def _awaiting_field(field: dict[str, Any]) -> AwaitingFieldDefinition:
    values: dict[str, Any] = {
        "id": field["name"],
        "label": field.get("description") or field["name"],
        "type": _FIELD_TYPES.get(field.get("field_type", ""), "string"),
        "required": bool(field.get("required", False)),
    }
    if field.get("field_type") == "TextField":
        values["multiline"] = True
    if choices := field.get("choices"):
        pairs = [c if isinstance(c, (list, tuple)) else (c, c) for c in choices]
        values["options"] = [
            FieldOption(value=str(value), label=str(label)) for value, label in pairs
        ]
    return AwaitingFieldDefinition(**values)
