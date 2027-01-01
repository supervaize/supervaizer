# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The links of the changelog must also work on the GitHub release page."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "release_notes.py"
SCRIPT = ROOT / "tools" / "reconcile-release-after-ship.sh"
BLOB = "https://github.com/supervaize/supervaizer/blob/v9.8.7"
CHANGELOG = "docs/CHANGELOG.md"


def _load_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_notes", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load_tool()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[a](GUIDE.md)", f"[a]({BLOB}/docs/GUIDE.md)"),
        ("[a](rfc/x.md)", f"[a]({BLOB}/docs/rfc/x.md)"),
        ("[a](GUIDE.md#part-1)", f"[a]({BLOB}/docs/GUIDE.md#part-1)"),
        ("[a](../SECURITY.md)", f"[a]({BLOB}/SECURITY.md)"),
        ("[a](../skills/x/)", f"[a]({BLOB}/skills/x/)"),
        ("[a](#part-1)", f"[a]({BLOB}/docs/CHANGELOG.md#part-1)"),
        ("[`code` a](GUIDE.md)", f"[`code` a]({BLOB}/docs/GUIDE.md)"),
        ('[a](GUIDE.md "Title")', f'[a]({BLOB}/docs/GUIDE.md "Title")'),
        ("[a](<GUIDE.md>)", f"[a](<{BLOB}/docs/GUIDE.md>)"),
        ("[a](x_(y).md), b", f"[a]({BLOB}/docs/x_(y).md), b"),
        ("[a](A.md) [b](B.md)", f"[a]({BLOB}/docs/A.md) [b]({BLOB}/docs/B.md)"),
        ("[a]: GUIDE.md", f"[a]: {BLOB}/docs/GUIDE.md"),
        # Text after code is not code.
        ("`x` [a](GUIDE.md) `y`", f"`x` [a]({BLOB}/docs/GUIDE.md) `y`"),
        ("```\nx\n```\n[a](GUIDE.md)", f"```\nx\n```\n[a]({BLOB}/docs/GUIDE.md)"),
        # A lone backtick opens no code span across paragraphs or list items.
        ("a ` b\n\n[a](A.md) ` c", f"a ` b\n\n[a]({BLOB}/docs/A.md) ` c"),
        ("- a ` b\n- [a](A.md) ` c", f"- a ` b\n- [a]({BLOB}/docs/A.md) ` c"),
    ],
)
def test_relative_link_becomes_absolute_at_the_tag(text: str, expected: str) -> None:
    assert tool.absolute_links(text, CHANGELOG, "v9.8.7") == expected


@pytest.mark.parametrize(
    "text",
    [
        "[a](https://example.com/GUIDE.md#x)",
        "[a](http://example.com)",
        "[a](//example.com/x)",
        "[a](mailto:security@example.com)",
        "`[a](GUIDE.md)`",
        "``[a](GUIDE.md) ` [b](#x)``",
        "`x\n[a](GUIDE.md)`",
        "```md\n[a](GUIDE.md)\n```",
        "~~~\n[a](GUIDE.md)\n```\n[b](#x)\n~~~",
        "````\n```\n[a](GUIDE.md)\n```\n[b](#x)\n````",
        "- item\n\n  ```\n  [a](GUIDE.md)\n  ```",
        "```\n[a](GUIDE.md)",
        r"\[a\](GUIDE.md)",
        "[^1]: GUIDE.md",
        "[note]: two words",
        "[a]()",
    ],
)
def test_other_text_does_not_change(text: str) -> None:
    assert tool.absolute_links(text, CHANGELOG, "v9.8.7") == text


@pytest.mark.parametrize("dest", ["../../issues", "/SECURITY.md"])
def test_link_outside_the_repository_is_refused(dest: str) -> None:
    with pytest.raises(ValueError, match=f"{CHANGELOG}: {dest}"):
        tool.absolute_links(f"[a]({dest})", CHANGELOG, "v9.8.7")


def test_notes_put_the_release_file_first_and_keep_the_anchors_of_each_file(
    tmp_path: Path,
) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    changelog = docs / "CHANGELOG.md"
    source = (
        "# Log\n\n## [Unreleased]\n\nnew\n\n## [9.8.7] - 2027-01-01\n\n"
        "[c](#x)\n\n### Fixed\n\n## [9.8.6] - 2026-12-31\n\nold\n"
    )
    changelog.write_text(source, encoding="utf-8")
    section = f"## [9.8.7] - 2027-01-01\n\n[c]({BLOB}/docs/CHANGELOG.md#x)\n\n### Fixed"
    assert tool.release_notes("9.8.7", tmp_path) == section

    notes_file = docs / "release_notes_v9_8_7.md"
    notes_file.write_text("# New\n\n[n](#y)\n", encoding="utf-8")
    intro = f"# New\n\n[n]({BLOB}/docs/release_notes_v9_8_7.md#y)"
    assert tool.release_notes("9.8.7", tmp_path) == f"{intro}\n\n{section}"
    assert changelog.read_text(encoding="utf-8") == source


def test_last_section_ends_with_the_file() -> None:
    text = "## [1.0.0]\n\nfirst\n"
    assert tool.changelog_section(text, "1.0.0") == "## [1.0.0]\n\nfirst"


def test_links_of_the_real_documents_are_accepted() -> None:
    """A link that the release script refuses must fail here, before the release."""
    for path in [ROOT / CHANGELOG, *ROOT.glob("docs/release_notes_v*.md")]:
        source = path.relative_to(ROOT).as_posix()
        tool.absolute_links(path.read_text(encoding="utf-8"), source, "v9.8.7")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_command_prints_the_notes_of_a_release() -> None:
    result = _run("2.2.2")

    assert result.returncode == 0
    assert result.stdout == tool.release_notes("2.2.2") + "\n"
    assert (
        "(https://github.com/supervaize/supervaizer/blob/v2.2.2/docs/"
        "2026_05_SUPERVAIZER.md#preview-input-and-start-input)"
    ) in result.stdout


def test_command_refuses_an_unknown_version_and_a_missing_argument() -> None:
    unknown = _run("0.0.0")
    assert (unknown.returncode, unknown.stdout) == (1, "")
    assert "version=0.0.0" in unknown.stderr

    assert _run().returncode == 2


def test_release_script_uses_the_command() -> None:
    script = SCRIPT.read_text(encoding="utf-8")
    assert 'NOTES="$(python tools/release_notes.py "${VERSION}")"' in script
