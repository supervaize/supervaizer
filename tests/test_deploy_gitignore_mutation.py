# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from pathlib import Path

from supervaizer.deploy.utils import create_deployment_directory


def test_deployment_creates_lowercase_gitignore(tmp_path: Path) -> None:
    deployment_dir = create_deployment_directory(tmp_path)

    assert deployment_dir == tmp_path / ".deployment"
    assert (deployment_dir / "logs").is_dir()
    assert {path.name for path in tmp_path.iterdir()} == {".deployment", ".gitignore"}
    assert (tmp_path / ".gitignore").read_text() == ".deployment/\n"
