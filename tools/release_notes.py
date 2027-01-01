# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""
Print the GitHub release notes of a version: `python tools/release_notes.py 2.3.0`.

The notes are `docs/release_notes_v2_3_0.md`, when it exists, then the section of
`docs/CHANGELOG.md`. Their relative links work in `docs/`, not on a release page,
so this prints them as absolute links at the tag of the version. It changes no file.

Used by `tools/reconcile-release-after-ship.sh`. Standard library only.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlsplit

REPO_URL = "https://github.com/supervaize/supervaizer"
REPO_ROOT = Path(__file__).resolve().parents[1]

# The first three alternatives (fenced block, escape, code span) consume text that holds
# no link, so that `dest` cannot match in it. Code blocks made by indentation only are not
# recognized: use a fence.
_LINK_RE = re.compile(
    r"""
      ^[ \t>]*(?:[-*+][ ]+)?(?P<fence>`{3,}(?=[^`\n]*$)|~{3,})
        .*?(?:^[ \t>]*(?P=fence)[`~]*[ \t]*$|\Z)
    | \\.
    | (?<!`)(?P<ticks>`+)(?!`)(?:(?!\n[ \t]*(?:\n|[-*+][ ])).)+?(?<!`)(?P=ticks)(?!`)
    | (?P<before>
          \]\(\s*<?
        | ^[ ]{0,3}\[(?!\^)[^\]\n]+\]:[ \t]*(?=\S+[ \t]*(?:["'(]|$))<?
      )
      (?P<dest>(?:[^\s()<>]|\([^\s()<>]*\))+)
    """,
    re.VERBOSE | re.MULTILINE | re.DOTALL,
)


def absolute_links(markdown: str, source: str, tag: str) -> str:
    """Make the relative links of `source` (a path from the repository root) absolute at `tag`."""
    root = f"{REPO_URL}/blob/{tag}/"

    def replace(match: re.Match[str]) -> str:
        dest = match["dest"]
        if dest is None or urlsplit(dest).scheme or dest.startswith("//"):
            return match[0]
        url = urljoin(root + source, dest)
        if not url.startswith(root):
            raise ValueError(f"Link outside the repository in {source}: {dest}")
        return match["before"] + url

    return _LINK_RE.sub(replace, markdown)


def changelog_section(changelog: str, version: str) -> str:
    """Return the section of `version`, with its header."""
    match = re.search(
        rf"^## \[{re.escape(version)}\](?:\s*-\s*[^\n]*)?\s*$.*?(?=^## \[|\Z)",
        changelog,
        re.MULTILINE | re.DOTALL,
    )
    if match is None:
        raise ValueError(
            f"Could not find changelog section header for version={version}"
        )
    return match[0].strip()


def release_notes(version: str, root: Path = REPO_ROOT) -> str:
    """Return the text of the GitHub release page of `version`."""
    tag = f"v{version}"
    changelog = "docs/CHANGELOG.md"
    section = changelog_section((root / changelog).read_text(encoding="utf-8"), version)
    blocks = [absolute_links(section, changelog, tag)]

    # An anchor-only link points into its own file, so each text keeps its own source.
    intro = f"docs/release_notes_v{version.replace('.', '_')}.md"
    if (root / intro).exists():
        text = (root / intro).read_text(encoding="utf-8").strip()
        blocks.insert(0, absolute_links(text, intro, tag))
    return "\n\n".join(blocks)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Usage: python tools/release_notes.py X.Y.Z", file=sys.stderr)
        return 2
    try:
        print(release_notes(argv[0]))
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
