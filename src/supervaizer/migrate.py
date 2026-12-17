# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Rewrite agent source from the pre-2.0 V2-prefixed API to the current names.

Default is a dry-run diff. Pass ``--write`` to apply. Symbols that were removed
(``AgentMethod``, ``AgentMethods``, ``methods=``) are reported and force a
non-zero exit; they are not rewritten to ``ActionMethod``.
"""

from __future__ import annotations

import argparse
import ast
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

# Longest-first when applying. Do not map AgentMethod / AgentMethods / methods=
# onto ActionMethod — those are removed.
RENAME_MAP: dict[str, str] = {
    "SupervaizerV2AgentRegistrationContract": "AgentRegistration",
    "SUPERVAIZER_V2_CONTRACT_VERSION": "SUPERVAIZER_CONTRACT_VERSION",
    "SUPERVAIZER_V2_A2UI_VERSION": "SUPERVAIZER_A2UI_VERSION",
    "SUPERVAIZER_V2_A2A_VERSION": "SUPERVAIZER_A2A_VERSION",
    "V2_ACTION_CONTEXT_ASSIGN": "ACTION_CONTEXT_ASSIGN",
    "V2_FULL_DESCRIPTION_MAX_LENGTH": "FULL_DESCRIPTION_MAX_LENGTH",
    "V2_DISPLAY_TEXT_MAX_LENGTH": "DISPLAY_TEXT_MAX_LENGTH",
    "V2_SHORT_TEXT_MAX_LENGTH": "SHORT_TEXT_MAX_LENGTH",
    "V2_JOB_REFRESH_REQUESTED": "JOB_REFRESH_REQUESTED",
    "V2_JOB_UPDATED": "JOB_UPDATED",
    "V2JobRefreshRequestedEvent": "JobRefreshRequestedEvent",
    "V2JobUpdatedEvent": "JobUpdatedEvent",
    "V2WorkspaceBindingExistingDefinition": "WorkspaceBindingExistingDefinition",
    "V2WorkspaceBindingCreateDefinition": "WorkspaceBindingCreateDefinition",
    "V2WorkspaceAuthorizationSettings": "WorkspaceAuthorizationSettings",
    "V2WorkspaceBindingDefinition": "WorkspaceBindingDefinition",
    "V2VerifiedWorkspaceContext": "VerifiedWorkspaceContext",
    "V2ResourceFieldOptionsSource": "ResourceFieldOptionsSource",
    "V2MountedResourceViewDefinition": "MountedResourceViewDefinition",
    "V2DashboardWidgetVisualization": "DashboardWidgetVisualization",
    "V2DashboardWidgetDefinition": "DashboardWidgetDefinition",
    "V2ResourceDisplayDefinition": "ResourceDisplayDefinition",
    "V2ResourceFieldDefinition": "ResourceFieldDefinition",
    "V2A2UIResourceImportDocument": "A2UIResourceImportDocument",
    "V2A2UIResourceImportColumn": "A2UIResourceImportColumn",
    "V2RuleCheckpointCapability": "RuleCheckpointCapability",
    "V2AgentPresentationLabels": "AgentPresentationLabels",
    "V2DashboardWidgetDataRef": "DashboardWidgetDataRef",
    "V2AwaitingFieldDefinition": "AwaitingFieldDefinition",
    "V2ArtifactTypeDefinition": "ArtifactTypeDefinition",
    "V2CollectionPresentation": "CollectionPresentation",
    "V2ContextAssignmentItem": "ContextAssignmentItem",
    "V2A2UISubmitDefinition": "A2UISubmitDefinition",
    "V2SetupFieldDefinition": "SetupFieldDefinition",
    "V2CaseLaneDefinition": "CaseLaneDefinition",
    "V2DashboardDefinition": "DashboardDefinition",
    "V2PresentationLabel": "PresentationLabel",
    "V2BasicPresentation": "BasicPresentation",
    "V2CasePresentation": "CasePresentation",
    "V2AgentPresentation": "AgentPresentation",
    "V2AgentFullDescription": "AgentFullDescription",
    "V2AgentIntroduction": "AgentIntroduction",
    "V2AgentCapabilities": "AgentCapabilities",
    "V2ActionDefinition": "ActionDefinition",
    "V2SurfaceDefinition": "SurfaceDefinition",
    "V2ResourceDefinition": "ResourceDefinition",
    "V2DatasetDefinition": "DatasetDefinition",
    "V2ProtocolVersions": "ProtocolVersions",
    "V2A2AExternalInterop": "A2AExternalInterop",
    "V2ReplaySafetyMetadata": "ReplaySafetyMetadata",
    "V2ContextAssignment": "ContextAssignment",
    "V2JobStateSnapshot": "JobStateSnapshot",
    "V2JobSyncPolicy": "JobSyncPolicy",
    "V2JobSetupPolicy": "JobSetupPolicy",
    "V2JobSyncResult": "JobSyncResult",
    "V2FieldValidation": "FieldValidation",
    "V2FieldDependsOn": "FieldDependsOn",
    "V2A2AController": "A2AController",
    "V2A2ATransport": "A2ATransport",
    "V2AgentIdentity": "AgentIdentity",
    "V2MissionContext": "MissionContext",
    "V2WorkspaceContext": "WorkspaceContext",
    "V2ActorContext": "ActorContext",
    "V2ActionRequest": "ActionRequest",
    "V2SurfaceRequest": "SurfaceRequest",
    "V2ActionResult": "ActionResult",
    "V2SurfaceResult": "SurfaceResult",
    "V2AwaitingState": "AwaitingState",
    "V2CaseSnapshot": "CaseSnapshot",
    "V2StepSnapshot": "StepSnapshot",
    "V2JobSnapshot": "JobSnapshot",
    "V2JobSource": "JobSource",
    "V2JobPolicy": "JobPolicy",
    "V2SetupPlan": "SetupPlan",
    "V2SetupStep": "SetupStep",
    "V2CostEstimate": "CostEstimate",
    "V2FieldDraft": "FieldDraft",
    "V2FieldOption": "FieldOption",
    "V2DryRunOutcome": "DryRunOutcome",
    "V2Suggestion": "Suggestion",
    "V2ArtifactRef": "ArtifactRef",
    "V2AgentMethod": "ActionMethod",
    "V2AgentMethods": "ActionMethods",
    "V2Effect": "Effect",
    "build_v2_agent_registration": "build_agent_registration",
    "register_v2_action_handler": "register_action_handler",
    "register_v2_surface_handler": "register_surface_handler",
    "register_v2_action": "register_action",
    "register_v2_surface": "register_surface",
    "execute_v2_action_method": "execute_action_method",
    "stream_v2_events": "stream_events",
    "subscribe_v2_events": "subscribe_events",
    "unsubscribe_v2_events": "unsubscribe_events",
    "publish_v2_event": "publish_event",
    "supervaizer_v2_registration": "registration",
    "supervaizer_v2_action_handlers": "action_handlers",
    "supervaizer_v2_surface_handlers": "surface_handlers",
    "supervaizer_v2_event_subscribers": "event_subscribers",
    "v2_method_declarations": "action_method_declarations",
    "v2_method_for_action": "action_method_for_action",
    "v2_action_ids": "action_ids",
    "v2_methods": "action_methods",
    "v2_action": "action",
    "v2_surface": "surface",
    # Wire strings (exact match of the quoted form is handled separately).
    "supervaizer.v2.job.refresh_requested": "supervaizer.job.refresh_requested",
    "supervaizer.v2.job.updated": "supervaizer.job.updated",
}

REMOVED_SYMBOLS: frozenset[str] = frozenset({
    "AgentMethod",
    "AgentMethods",
    "AgentMethodField",
    "AgentMethodParams",
    "AgentCustomMethodParams",
    "AgentMethodsAbstract",
    "AgentMethodAbstract",
    "AgentMethodContract",
    "AgentMethodsContract",
})

_STRING_LITERAL_MAP: dict[str, str] = {
    "supervaizer.v2.job.refresh_requested": "supervaizer.job.refresh_requested",
    "supervaizer.v2.job.updated": "supervaizer.job.updated",
    "supervaizer_v2": "registration",
}

_IDENTIFIER_PATTERN = re.compile(
    r"\b("
    + "|".join(
        re.escape(old)
        for old in sorted(
            (k for k in RENAME_MAP if "." not in k),
            key=len,
            reverse=True,
        )
    )
    + r")\b"
)


@dataclass(frozen=True)
class RewriteHit:
    path: Path
    line: int
    kind: str
    old: str
    new: str | None
    text: str


@dataclass(frozen=True)
class FileRewrite:
    path: Path
    original: str
    rewritten: str
    hits: tuple[RewriteHit, ...]
    removed: tuple[RewriteHit, ...]
    # To change by hand before 3.0.0. It never changes the exit code.
    advice: tuple[RewriteHit, ...] = ()


def _iter_python_files(root: Path) -> Iterator[Path]:
    if root.is_file():
        if root.suffix == ".py":
            yield root
        return
    skip = {".venv", "venv", "__pycache__", ".git", "node_modules"}
    for path in sorted(root.rglob("*.py")):
        if any(part in skip for part in path.parts):
            continue
        yield path


def _find_removed(path: Path, source: str) -> list[RewriteHit]:
    hits: list[RewriteHit] = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        for match in re.finditer(
            r"\b(" + "|".join(re.escape(s) for s in sorted(REMOVED_SYMBOLS)) + r")\b",
            source,
        ):
            line = source.count("\n", 0, match.start()) + 1
            hits.append(
                RewriteHit(
                    path=path,
                    line=line,
                    kind="removed",
                    old=match.group(1),
                    new=None,
                    text=source.splitlines()[line - 1] if source else "",
                )
            )
        return hits

    source_lines = source.splitlines()
    for node in ast.walk(tree):
        name: str | None = None
        if isinstance(node, ast.Name) and node.id in REMOVED_SYMBOLS:
            name = node.id
        elif isinstance(node, ast.Attribute) and node.attr in REMOVED_SYMBOLS:
            name = node.attr
        elif (
            isinstance(node, ast.ImportFrom)
            and node.level == 0
            and (node.module or "").partition(".")[0] == "supervaizer"
        ):
            hits.extend(
                RewriteHit(
                    path=path,
                    line=alias.lineno,
                    kind="removed",
                    old=alias.name,
                    new=None,
                    text=source_lines[alias.lineno - 1],
                )
                for alias in node.names
                if alias.name in REMOVED_SYMBOLS
            )
        elif isinstance(node, ast.Call) and _is_agent_constructor(node):
            for kw in node.keywords:
                if kw.arg == "methods" and hasattr(kw, "lineno"):
                    line = int(kw.lineno)
                    line_text = (
                        source.splitlines()[line - 1] if source.splitlines() else ""
                    )
                    hits.append(
                        RewriteHit(
                            path=path,
                            line=line,
                            kind="removed",
                            old="methods=",
                            new=None,
                            text=line_text,
                        )
                    )
            continue
        if name is None or not hasattr(node, "lineno"):
            continue
        line = int(node.lineno)
        line_text = source.splitlines()[line - 1] if source.splitlines() else ""
        hits.append(
            RewriteHit(
                path=path,
                line=line,
                kind="removed",
                old=name,
                new=None,
                text=line_text,
            )
        )
    return hits


def _is_agent_constructor(node: ast.Call) -> bool:
    """True when ``node`` is an ``Agent(...)`` call (name or attribute)."""
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == "Agent"
    if isinstance(func, ast.Attribute):
        return func.attr == "Agent"
    return False


_REGISTRATION_CALLS = frozenset({"build_agent_registration", "AgentCapabilities"})


def _find_undeclared_job_end_report(path: Path, source: str) -> list[RewriteHit]:
    """``job.start`` declared in a registration call without ``job_end_report``."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    lines = source.splitlines()
    hits: list[RewriteHit] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = getattr(func, "id", getattr(func, "attr", None))
        keywords = {kw.arg: kw.value for kw in node.keywords}
        if name not in _REGISTRATION_CALLS or "job_end_report" in keywords:
            continue
        actions = keywords.get("actions")
        if actions is None or not any(
            isinstance(item, ast.Constant) and item.value == "job.start"
            for item in ast.walk(actions)
        ):
            continue
        hits.append(
            RewriteHit(
                path=path,
                line=node.lineno,
                kind="advice",
                old="job_end_report",
                new=None,
                text=lines[node.lineno - 1],
            )
        )
    return hits


def rewrite_source(path: Path, source: str) -> FileRewrite:
    hits: list[RewriteHit] = []
    removed = _find_removed(path, source)

    def replace_identifier(match: re.Match[str]) -> str:
        old = match.group(1)
        new = RENAME_MAP[old]
        line = source.count("\n", 0, match.start()) + 1
        hits.append(
            RewriteHit(
                path=path,
                line=line,
                kind="rename",
                old=old,
                new=new,
                text=source.splitlines()[line - 1],
            )
        )
        return new

    rewritten = _IDENTIFIER_PATTERN.sub(replace_identifier, source)

    for old, new in sorted(_STRING_LITERAL_MAP.items(), key=lambda item: -len(item[0])):
        pattern = re.compile(rf'(["\']){re.escape(old)}\1')

        def replace_string(
            match: re.Match[str],
            *,
            _old: str = old,
            _new: str = new,
            _source: str = rewritten,
        ) -> str:
            quote = match.group(1)
            lines = _source.splitlines()
            line = _source.count("\n", 0, match.start()) + 1
            hits.append(
                RewriteHit(
                    path=path,
                    line=line,
                    kind="string",
                    old=_old,
                    new=_new,
                    text=lines[line - 1] if lines else "",
                )
            )
            return f"{quote}{_new}{quote}"

        rewritten = pattern.sub(replace_string, rewritten)

    return FileRewrite(
        path=path,
        original=source,
        rewritten=rewritten,
        hits=tuple(hits),
        removed=tuple(removed),
        advice=tuple(_find_undeclared_job_end_report(path, rewritten)),
    )


def migrate_paths(
    paths: Sequence[Path],
    *,
    write: bool = False,
) -> tuple[list[FileRewrite], int]:
    results: list[FileRewrite] = []
    exit_code = 0
    for root in paths:
        for path in _iter_python_files(root):
            source = path.read_text(encoding="utf-8")
            result = rewrite_source(path, source)
            if not (result.hits or result.removed or result.advice):
                continue
            results.append(result)
            if result.removed:
                exit_code = 1
            if write and result.rewritten != result.original:
                path.write_text(result.rewritten, encoding="utf-8")
    return results, exit_code


def _format_diff(result: FileRewrite) -> str:
    lines = [f"--- {result.path}", f"+++ {result.path}"]
    for hit in result.hits:
        lines.append(f"@@ line {hit.line} @@ {hit.old} -> {hit.new}")
        lines.append(f"- {hit.text}")
        if hit.new is not None:
            lines.append(f"+ {result.rewritten.splitlines()[hit.line - 1]}")
    for hit in result.removed:
        lines.append(
            f"@@ line {hit.line} @@ REMOVED {hit.old}: delete and use "
            "registration + action/surface"
        )
        lines.append(f"! {hit.text}")
    for hit in result.advice:
        lines.append(
            f"@@ line {hit.line} @@ ADVICE: job.start without job_end_report. Set "
            "'sdk' or 'agent'; 3.0.0 will refuse the agent without it"
        )
        lines.append(f"? {hit.text}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="supervaizer migrate",
        description=(
            "Rewrite agent source from the pre-2.0 V2-prefixed API. "
            "Default is a dry-run diff; pass --write to apply."
        ),
    )
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="Files or directories to scan",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Apply rewrites in place",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    results, exit_code = migrate_paths(args.paths, write=args.write)
    if not results:
        print("No V2-prefixed symbols found.")
        return 0

    for result in results:
        print(_format_diff(result))
        print()

    renamed = sum(len(result.hits) for result in results)
    removed = sum(len(result.removed) for result in results)
    advice = sum(len(result.advice) for result in results)
    changed = sum(1 for result in results if result.hits or result.removed)
    mode = "Wrote" if args.write else "Would rewrite"
    if changed:
        print(f"{mode} {renamed} symbol(s) across {changed} file(s).")
    else:
        print("No V2-prefixed symbols found.")
    if advice:
        print(f"{advice} advice hit(s) to change by hand before 3.0.0.")
    if removed:
        print(
            f"{removed} removed-API hit(s) need a manual delete "
            "(AgentMethod / methods=). Use registration + action/surface."
        )
        exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
