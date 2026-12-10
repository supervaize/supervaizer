# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Check environment file syntax used by CLI startup."""

import os
from pathlib import Path
from unittest.mock import patch

from supervaizer.cli import _load_environment_file


def test_environment_file_accepts_export_prefix(tmp_path: Path) -> None:
    env_file = tmp_path / "controller.env"
    env_file.write_text("export B203_CLI_VALUE = configured\n")
    with patch.dict(os.environ):
        os.environ.pop("B203_CLI_VALUE", None)
        os.environ.pop("export B203_CLI_VALUE", None)
        _load_environment_file(str(env_file))

        assert os.environ["B203_CLI_VALUE"] == "configured"
        assert "export B203_CLI_VALUE" not in os.environ
