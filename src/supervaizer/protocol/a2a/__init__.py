# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""A2A protocol implementation for SUPERVAIZER.

Names are resolved lazily, so importing a submodule such as
``supervaizer.protocol.a2a.controller`` does not load the FastAPI routes or the
agent and job models.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .model import create_agent_card, create_agents_list, create_health_data
    from .routes import create_controller_routes, create_routes

_EXPORTS: dict[str, str] = {
    "create_agent_card": "model",
    "create_agents_list": "model",
    "create_health_data": "model",
    "create_controller_routes": "routes",
    "create_routes": "routes",
}

__all__ = [
    "create_agent_card",
    "create_agents_list",
    "create_controller_routes",
    "create_health_data",
    "create_routes",
]


def __getattr__(name: str) -> Any:
    submodule = _EXPORTS.get(name)
    if submodule is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    try:
        module = import_module(f".{submodule}", __name__)
    except ModuleNotFoundError as error:
        if error.name != f"{__name__}.{submodule}":
            raise
        raise ModuleNotFoundError(
            f"{name} needs the module {error.name}, which is not part of the "
            "embeddable core. Use a full `supervaizer` install.",
            name=error.name,
        ) from error
    value = getattr(module, name)
    globals()[name] = value
    return value
