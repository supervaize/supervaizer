# Embeddable core

Some programs need the SDK dispatcher, the account client and the contracts, but not the FastAPI server. This page describes the part of the SDK that you can copy into another package.

## Manifest

[`src/supervaizer/core_manifest.toml`](../src/supervaizer/core_manifest.toml) is the one list of embeddable files. A copy script reads `modules` (paths relative to `src/supervaizer/`) and `allowed_third_party`.

Every listed module follows these rules:

- It imports only the standard library, `pydantic`, `httpx`, `cryptography`, `websockets` and other listed modules.
- It uses relative imports between listed modules, so the copy works under any package name.
- It does not import `fastapi`, `loguru`, `demjson3` or any other server library at import time.

`tests/test_core_manifest.py` copies the listed files into a package with another name. It imports each module in a subprocess that blocks the server libraries. It also checks the import rules with the `ast` module.

## Logging

Core modules log through `supervaizer.logging_interface.log`. The default backend is the standard library `logging` module (logger `supervaizer`). Messages use `{}` placeholders, as with loguru.

`import supervaizer` installs the loguru backend (`supervaizer.logging_loguru`). Server installs log exactly as before. A program that embeds the core calls `set_log_backend` to use its own logger.

`configure_controller_logging` and the `log.add` and `log.remove` calls need the loguru backend.

## JSON decoding

`ApiSuccess` decodes a string `detail` with the standard library `json.loads`. The SDK no longer depends on `demjson3`. Numbers follow standard JSON, so `0.30000000000000004` is a `float`. A string that is not valid JSON raises `json.JSONDecodeError`.

## A2A package

`supervaizer.protocol.a2a` resolves `create_routes`, `create_controller_routes`, `create_agent_card`, `create_agents_list` and `create_health_data` on first access. Importing `supervaizer.protocol.a2a.controller` does not load the routes.
