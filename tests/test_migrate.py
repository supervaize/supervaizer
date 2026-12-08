# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from __future__ import annotations

from pathlib import Path

import pytest

from supervaizer.migrate import main, rewrite_source


def test_rewrite_renames_v2_identifiers() -> None:
    source = (
        "from supervaizer import V2ActionRequest, build_v2_agent_registration\n"
        "registration = build_v2_agent_registration(agent_slug='a', display_name='A')\n"
        "req = V2ActionRequest\n"
    )
    result = rewrite_source(Path("sample.py"), source)
    assert "ActionRequest" in result.rewritten
    assert "build_agent_registration" in result.rewritten
    assert "V2ActionRequest" not in result.rewritten
    assert "build_v2_agent_registration" not in result.rewritten


def test_rewrite_updates_event_string_literals() -> None:
    source = 'EVENT = "supervaizer.v2.job.updated"\n'
    result = rewrite_source(Path("sample.py"), source)
    assert result.rewritten == 'EVENT = "supervaizer.job.updated"\n'


def test_rewrite_reports_removed_agent_method() -> None:
    source = "from supervaizer import AgentMethod\nmethods = AgentMethod\n"
    result = rewrite_source(Path("sample.py"), source)
    assert result.removed
    assert any(hit.old == "AgentMethod" for hit in result.removed)


def test_rewrite_flags_agent_methods_kwarg_only() -> None:
    source = (
        "from fastapi import APIRouter\n"
        "from supervaizer import Agent\n"
        "router = APIRouter()\n"
        'router.add_api_route("/x", lambda: None, methods=["GET"])\n'
        'agent = Agent(name="A", version="1", description="d", methods={})\n'
    )
    result = rewrite_source(Path("sample.py"), source)
    assert any(hit.old == "methods=" for hit in result.removed)
    assert not any("add_api_route" in hit.text for hit in result.removed)


def test_migrate_main_dry_run_exit_code(tmp_path: Path) -> None:
    target = tmp_path / "agent.py"
    target.write_text(
        "from supervaizer import V2ActionRequest\n",
        encoding="utf-8",
    )
    assert main([str(target)]) == 0
    assert "V2ActionRequest" in target.read_text(encoding="utf-8")


def test_migrate_main_reports_removed_import_alias(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    target.write_text(
        "from supervaizer.agent import AgentMethod as Legacy\n"
        "from other_sdk import AgentMethod as Other\n"
        "handler = Legacy()\n",
        encoding="utf-8",
    )

    assert main([str(target)]) == 1
    output = capsys.readouterr().out
    assert "@@ line 1 @@ REMOVED AgentMethod" in output
    assert "other_sdk" not in output


def test_migrate_main_write_applies(tmp_path: Path) -> None:
    target = tmp_path / "agent.py"
    target.write_text(
        "from supervaizer import V2ActionRequest\n",
        encoding="utf-8",
    )
    assert main(["--write", str(target)]) == 0
    assert "ActionRequest" in target.read_text(encoding="utf-8")
