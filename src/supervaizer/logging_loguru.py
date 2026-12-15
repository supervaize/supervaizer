# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Loguru backend of the server runtime.

Not part of the embeddable core (see ``core_manifest.toml``): it imports loguru.
``supervaizer/__init__.py`` installs it, so every server install logs through
loguru exactly as before.
"""

from __future__ import annotations

from loguru import logger

from supervaizer.logging_interface import mark_server_install, set_log_backend

log = logger.bind(module="supervaize")


def install_loguru_backend() -> None:
    """Route every core module's ``log`` calls to loguru."""
    mark_server_install()
    set_log_backend(log)
