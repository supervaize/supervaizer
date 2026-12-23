# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from supervaizer.migrate import RewriteHit, main, migrate_paths, rewrite_source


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


def test_rewrite_records_identifier_rename_location() -> None:
    path = Path("sample.py")
    source = (
        "# Keep this import available to callers.\n"
        "\n"
        "request = V2ActionRequest\n"
        "next_request = request\n"
    )

    result = rewrite_source(path, source)

    assert result.rewritten == (
        "# Keep this import available to callers.\n"
        "\n"
        "request = ActionRequest\n"
        "next_request = request\n"
    )
    assert result.hits == (
        RewriteHit(
            path=path,
            line=3,
            kind="rename",
            old="V2ActionRequest",
            new="ActionRequest",
            text="request = V2ActionRequest",
        ),
    )


def test_rewrite_records_identifier_location_after_leading_blank_line() -> None:
    source = "\nrequest = V2ActionRequest\n"

    result = rewrite_source(Path("sample.py"), source)

    assert result.hits[0].line == 2


def test_rewrite_preserves_original_source() -> None:
    source = "request = V2ActionRequest\n"

    result = rewrite_source(Path("sample.py"), source)

    assert result.original == source


def test_rewrite_updates_event_string_literals() -> None:
    source = 'EVENT = "supervaizer.v2.job.updated"\n'
    result = rewrite_source(Path("sample.py"), source)
    assert result.rewritten == 'EVENT = "supervaizer.job.updated"\n'


def test_rewrite_records_event_string_literal_location() -> None:
    path = Path("sample.py")
    source = (
        "# Keep this event type stable for Studio.\n"
        "\n"
        'EVENT_TYPE = "supervaizer.v2.job.updated"\n'
    )

    result = rewrite_source(path, source)

    assert result.rewritten == (
        "# Keep this event type stable for Studio.\n"
        "\n"
        'EVENT_TYPE = "supervaizer.job.updated"\n'
    )
    assert result.hits == (
        RewriteHit(
            path=path,
            line=3,
            kind="string",
            old="supervaizer.v2.job.updated",
            new="supervaizer.job.updated",
            text='EVENT_TYPE = "supervaizer.v2.job.updated"',
        ),
    )


def test_rewrite_records_string_location_after_leading_blank_line() -> None:
    source = '\nEVENT = "supervaizer.v2.job.updated"\n'

    result = rewrite_source(Path("sample.py"), source)

    assert result.hits[0].line == 2


def test_rewrite_reports_removed_agent_method() -> None:
    path = Path("sample.py")
    source = "import supervaizer\nmethod = supervaizer.AgentMethod\n"

    result = rewrite_source(path, source)

    assert result.removed == (
        RewriteHit(
            path=path,
            line=2,
            kind="removed",
            old="AgentMethod",
            new=None,
            text="method = supervaizer.AgentMethod",
        ),
    )


def test_rewrite_reports_removed_symbols_in_malformed_source() -> None:
    path = Path("broken.py")
    source = "value = 1\nmethod = AgentMethod\nbroken = (\n"

    result = rewrite_source(path, source)

    assert result.removed == (
        RewriteHit(
            path=path,
            line=2,
            kind="removed",
            old="AgentMethod",
            new=None,
            text="method = AgentMethod",
        ),
    )


def test_rewrite_flags_agent_methods_kwarg_only() -> None:
    path = Path("sample.py")
    source = (
        "import supervaizer\n"
        "from supervaizer import Agent\n"
        'qualified = supervaizer.Agent(name="A", methods={})\n'
        'direct = Agent(name="B", methods={})\n'
        'router.add_api_route("/x", lambda: None, methods=["GET"])\n'
        'subscript = registry["Agent"](methods={})\n'
    )

    result = rewrite_source(path, source)

    assert result.removed == (
        RewriteHit(
            path=path,
            line=3,
            kind="removed",
            old="methods=",
            new=None,
            text='qualified = supervaizer.Agent(name="A", methods={})',
        ),
        RewriteHit(
            path=path,
            line=4,
            kind="removed",
            old="methods=",
            new=None,
            text='direct = Agent(name="B", methods={})',
        ),
    )


def test_rewrite_reports_methods_without_other_agent_keywords() -> None:
    path = Path("sample.py")
    source = "agent = Agent(methods={})\n"

    result = rewrite_source(path, source)

    assert result.removed == (
        RewriteHit(
            path=path,
            line=1,
            kind="removed",
            old="methods=",
            new=None,
            text="agent = Agent(methods={})",
        ),
    )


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
    assert target.read_text(encoding="utf-8") == (
        "from supervaizer import ActionRequest\n"
    )


def test_migrate_main_diff_shows_original_and_rewritten_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    source = "request = V2ActionRequest\n"
    target.write_text(source, encoding="utf-8")

    assert main([str(target)]) == 0

    output = capsys.readouterr().out
    assert "- request = V2ActionRequest\n" in output
    assert "+ request = ActionRequest\n" in output
    assert target.read_text(encoding="utf-8") == source


def test_migrate_main_succeeds_when_no_changes_are_needed(tmp_path: Path) -> None:
    target = tmp_path / "agent.py"
    target.write_text("value = 1\n", encoding="utf-8")

    assert main([str(target)]) == 0


def test_migrate_paths_writes_python_sources_only(tmp_path: Path) -> None:
    root = tmp_path / "agent"
    nested = root / "package" / "nested.py"
    changed = root / "z_agent.py"
    unchanged = root / "0_unchanged.py"
    request_source = "from supervaizer import V2ActionRequest\n"
    sources = {
        changed: request_source,
        nested: "from supervaizer import V2ActionResult\n",
        unchanged: "VALUE = 'unchanged'\n",
        root / ".venv" / "ignored.py": request_source,
        root / "venv" / "ignored.py": request_source,
        root / ".git" / "ignored.py": request_source,
        root / "__pycache__" / "ignored.py": request_source,
        root / "node_modules" / "ignored.py": request_source,
        root / "notes.txt": request_source,
    }
    for path, source in sources.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")

    results, exit_code = migrate_paths([root], write=True)

    assert exit_code == 0
    assert [result.path.relative_to(root) for result in results] == [
        Path("package/nested.py"),
        Path("z_agent.py"),
    ]
    expected_sources = {
        **sources,
        changed: "from supervaizer import ActionRequest\n",
        nested: "from supervaizer import ActionResult\n",
    }
    for path, expected_source in expected_sources.items():
        assert path.read_text(encoding="utf-8") == expected_source


def test_migrate_paths_reports_removed_api_after_writing_renames(
    tmp_path: Path,
) -> None:
    target = tmp_path / "agent.py"
    removed_only = tmp_path / "removed_only.py"
    target.write_text(
        "from supervaizer import AgentMethod, V2ActionRequest\nmethod = AgentMethod\n",
        encoding="utf-8",
    )
    removed_only.write_text("method = AgentMethod\n", encoding="utf-8")

    results, exit_code = migrate_paths([removed_only, target], write=True)

    assert exit_code == 1
    assert [result.path for result in results] == [removed_only, target]
    assert [(hit.line, hit.old) for hit in results[0].removed] == [(1, "AgentMethod")]
    assert [(hit.line, hit.old) for hit in results[1].removed] == [
        (1, "AgentMethod"),
        (2, "AgentMethod"),
    ]
    assert removed_only.read_text(encoding="utf-8") == "method = AgentMethod\n"
    assert target.read_text(encoding="utf-8") == (
        "from supervaizer import AgentMethod, ActionRequest\nmethod = AgentMethod\n"
    )


def test_rewrite_reports_removed_import_with_source_location() -> None:
    path = Path("agent.py")
    source = "# Agent setup\nfrom supervaizer.agent import AgentMethod as Legacy\n"

    result = rewrite_source(path, source)

    assert result.removed == (
        RewriteHit(
            path=path,
            line=2,
            kind="removed",
            old="AgentMethod",
            new=None,
            text="from supervaizer.agent import AgentMethod as Legacy",
        ),
    )


def test_rewrite_reports_removed_symbol_after_leading_blank_line_in_broken_source() -> (
    None
):
    path = Path("broken.py")
    source = "\nmethod = AgentMethod\nbroken = (\n"

    result = rewrite_source(path, source)

    assert result.removed == (
        RewriteHit(
            path=path,
            line=2,
            kind="removed",
            old="AgentMethod",
            new=None,
            text="method = AgentMethod",
        ),
    )


def test_migrate_paths_defaults_to_dry_run(tmp_path: Path) -> None:
    target = tmp_path / "agent.py"
    source = "request = V2ActionRequest\n"
    target.write_text(source, encoding="utf-8")

    results, exit_code = migrate_paths([target])

    assert exit_code == 0
    assert results[0].rewritten == "request = ActionRequest\n"
    assert target.read_text(encoding="utf-8") == source


def test_migrate_main_reports_empty_scan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    target.write_text("value = 1\n", encoding="utf-8")

    assert main([str(target)]) == 0
    assert capsys.readouterr().out == "No V2-prefixed symbols found.\n"


def test_migrate_main_reports_written_and_removed_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    target.write_text(
        "request = V2ActionRequest\nmethod = AgentMethod\n", encoding="utf-8"
    )

    assert main(["--write", str(target)]) == 1

    output = capsys.readouterr().out
    assert "Wrote 1 symbol(s) across 1 file(s)." in output
    assert "1 removed-API hit(s) need a manual delete" in output


def test_migrate_main_diff_shows_all_replacements_on_a_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    target.write_text("pair = (V2ActionRequest, V2ActionRequest)\n", encoding="utf-8")

    assert main([str(target)]) == 0

    output = capsys.readouterr().out
    assert output.count("+ pair = (ActionRequest, ActionRequest)\n") == 2


def test_migrate_main_explains_removed_api_replacement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    target.write_text("method = AgentMethod\n", encoding="utf-8")

    assert main([str(target)]) == 1

    assert (
        "@@ line 1 @@ REMOVED AgentMethod: delete and use registration + action/surface\n"
        "! method = AgentMethod\n"
    ) in capsys.readouterr().out


def test_migrate_main_reads_process_arguments_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "agent.py"
    target.write_text("request = V2ActionRequest\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["supervaizer migrate", "--write", str(target)])

    assert main() == 0
    assert target.read_text(encoding="utf-8") == "request = ActionRequest\n"


def test_migrate_main_labels_dry_run_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    source = "request = V2ActionRequest\n"
    target.write_text(source, encoding="utf-8")

    assert main([str(target)]) == 0
    assert "Would rewrite 1 symbol(s) across 1 file(s)." in capsys.readouterr().out
    assert target.read_text(encoding="utf-8") == source


def test_migrate_main_diff_uses_the_rewritten_line_after_a_header(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    target.write_text("# Header\nrequest = V2ActionRequest\n", encoding="utf-8")

    assert main([str(target)]) == 0

    output = capsys.readouterr().out
    assert "@@ line 2 @@ V2ActionRequest -> ActionRequest\n" in output
    assert "- request = V2ActionRequest\n+ request = ActionRequest\n" in output


def test_migrate_help_explains_dry_run_and_write(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])

    assert exc.value.code == 0
    output = " ".join(capsys.readouterr().out.split())
    assert "usage: supervaizer migrate" in output
    assert "Default is a dry-run diff; pass --write to apply." in output
    assert "Files or directories to scan" in output
    assert "Apply rewrites in place" in output


def test_migrate_removed_api_summary_names_replacement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "agent.py"
    target.write_text("method = AgentMethod\n", encoding="utf-8")

    assert main([str(target)]) == 1
    assert (
        "1 removed-API hit(s) need a manual delete "
        "(AgentMethod / methods=). Use registration + action/surface."
    ) in capsys.readouterr().out


_REGISTRATION = """
registration = build_agent_registration(
    agent_slug="a",
    display_name="A",
    a2ui_catalog_version="1",
    actions=["job.start", "job.stop"],{extra}
)
"""


@pytest.mark.parametrize(
    ("extra", "advised"), [("", True), ("\n    job_end_report='sdk',", False)]
)
def test_migrate_main_advises_job_end_report_without_failing(
    extra: str, advised: bool, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _REGISTRATION.replace("{extra}", extra)
    (tmp_path / "agent.py").write_text(source)

    assert main([str(tmp_path), "--write"]) == 0

    assert ("job_end_report" in capsys.readouterr().out) is advised
    assert (tmp_path / "agent.py").read_text() == source
