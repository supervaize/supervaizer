# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The embeddable core imports with only pydantic, httpx, cryptography, websockets."""

import ast
import json
import logging
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from supervaizer.account import Account
from supervaizer.account_service import send_event_sync
from supervaizer.event import Event
from supervaizer.server import Server

from . import WAKEUP_EVENT_RESPONSE

PACKAGE_DIR = Path(__file__).parent.parent / "src" / "supervaizer"
MANIFEST = tomllib.loads((PACKAGE_DIR / "core_manifest.toml").read_text())
MODULES: list[str] = MANIFEST["modules"]
ALLOWED_THIRD_PARTY = set(MANIFEST["allowed_third_party"])
FORBIDDEN_PACKAGES = [
    "fastapi",
    "starlette",
    "uvicorn",
    "sse_starlette",
    "tinydb",
    "loguru",
    "demjson3",
    "shortuuid",
    "slugify",
    "typer",
    "rich",
    "psutil",
    "art",
    "jinja2",
    "orjson",
    "yaml",
]

_IMPORT_SCRIPT = """
import importlib
import sys

sys.path.insert(0, sys.argv[1])
for name in {forbidden!r}:
    sys.modules[name] = None
for module in sys.argv[2:]:
    importlib.import_module(module)
"""

_SMOKE_SCRIPT = """
import sys

sys.path.insert(0, sys.argv[1])
for name in {forbidden!r}:
    sys.modules[name] = None
from vendored_core.account import Account
from vendored_core.common import ApiSuccess, log

account = Account(workspace_id="w1", api_key="k", api_url="https://example.com")
assert account.url_event == "https://example.com/w/w1/api/v1/ctrl-events/"
assert ApiSuccess(message="ok", detail={{"id": "1"}}).detail == {{"id": "1"}}
log.bind(key="value").warning("embedded {{}}", "log")
assert ApiSuccess(message="ok", detail='{{"id": "1"}}').id == "1"
"""


def _dotted(path: str) -> str:
    parts = path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _copy_core(destination: Path) -> None:
    """Copy the manifest files into a package with another name, as a vendor copy."""
    for relative in MODULES:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((PACKAGE_DIR / relative).read_text())
    (destination / "__init__.py").write_text("")


def _is_type_checking(node: ast.If) -> bool:
    test = node.test
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _imports(
    node: ast.AST, *, in_function: bool = False, type_checking: bool = False
) -> list[tuple[ast.Import | ast.ImportFrom, bool, bool]]:
    """Return every import with whether it sits in a function or a TYPE_CHECKING block."""
    found: list[tuple[ast.Import | ast.ImportFrom, bool, bool]] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.Import, ast.ImportFrom)):
            found.append((child, in_function, type_checking))
            continue
        found.extend(
            _imports(
                child,
                in_function=in_function
                or isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)),
                type_checking=type_checking
                or (isinstance(child, ast.If) and _is_type_checking(child)),
            )
        )
    return found


def _resolve_relative(module_path: str, node: ast.ImportFrom) -> set[str]:
    """Return the manifest paths that a relative import loads."""
    package = module_path.split("/")[:-1]
    base = package[: len(package) - (node.level - 1)]
    names = [alias.name for alias in node.names]
    prefix = "/".join(base + (node.module.split(".") if node.module else []))
    candidates = {f"{prefix}.py", f"{prefix}/__init__.py"}
    candidates |= {f"{prefix}/{name}.py" for name in names}
    return {candidate.lstrip("/") for candidate in candidates}


def test_manifest_lists_existing_files_once() -> None:
    assert len(MODULES) == len(set(MODULES))
    for relative in MODULES:
        assert (PACKAGE_DIR / relative).is_file(), relative


def _run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script.format(forbidden=[*FORBIDDEN_PACKAGES, "supervaizer"]),
            *args,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_manifest_modules_import_without_server_dependencies(tmp_path: Path) -> None:
    vendored = tmp_path / "vendored_core"
    _copy_core(vendored)
    modules = [
        f"vendored_core.{_dotted(path)}" for path in MODULES if path != "__version__.py"
    ]
    modules.append("vendored_core.__version__")
    result = _run(_IMPORT_SCRIPT, str(tmp_path), *modules)
    assert result.returncode == 0, result.stderr


def test_import_blocking_catches_a_forbidden_import(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_text("import loguru\n")
    result = _run(_IMPORT_SCRIPT, str(tmp_path), "bad")
    assert result.returncode != 0
    assert "loguru" in result.stderr


@pytest.mark.parametrize("relative", MODULES)
def test_manifest_module_imports_follow_the_rules(relative: str) -> None:
    tree = ast.parse((PACKAGE_DIR / relative).read_text())
    for node, in_function, type_checking in _imports(tree):
        if isinstance(node, ast.Import):
            roots = {alias.name.split(".")[0] for alias in node.names}
            absolute = True
        else:
            roots = {(node.module or "").split(".")[0]} if node.level == 0 else set()
            absolute = node.level == 0
        assert "supervaizer" not in roots, f"{relative}:{node.lineno} absolute import"
        if not absolute:
            if not type_checking:
                assert _resolve_relative(relative, node) & set(MODULES), (
                    f"{relative}:{node.lineno} imports a module outside the manifest"
                )
            continue
        if in_function or type_checking:
            continue
        for root in roots:
            assert root in sys.stdlib_module_names or root in ALLOWED_THIRD_PARTY, (
                f"{relative}:{node.lineno} imports {root}"
            )


def test_core_account_client_runs_without_server_dependencies(tmp_path: Path) -> None:
    _copy_core(tmp_path / "vendored_core")
    result = _run(_SMOKE_SCRIPT, str(tmp_path))
    assert result.returncode == 0, result.stderr


_NO_WEBSOCKETS_SCRIPT = """
import asyncio
import sys

sys.path.insert(0, sys.argv[1])
for name in {forbidden!r}:
    sys.modules[name] = None
sys.modules["websockets"] = None
from vendored_core.account import Account
from vendored_core.channel import ChannelDependencyError, OutboundChannel
from vendored_core.controller_registry import Controller


class Agent:
    slug = "a"
    server_agent_id = None
    registration_info = {{}}


controller = Controller(
    agents=[Agent()],
    account=Account(workspace_id="w1", api_key="k", api_url="https://example.com"),
    server_id="s1",
    workspace_authorization={{"enabled": True, "issuer": "i", "jwks_url": "u"}},
)
try:
    asyncio.run(OutboundChannel(controller).run())
except ChannelDependencyError as error:
    assert "supervaizer[channel]" in str(error)
else:
    raise AssertionError("run() worked without websockets")
"""


def test_core_without_websockets_imports_and_names_the_extra(tmp_path: Path) -> None:
    _copy_core(tmp_path / "vendored_core")
    result = _run(_NO_WEBSOCKETS_SCRIPT, str(tmp_path))
    assert result.returncode == 0, result.stderr


def test_embedded_controller_dispatches_without_server_dependencies(
    tmp_path: Path,
) -> None:
    _copy_core(tmp_path / "vendored_core")
    modules = [
        f"vendored_core.{_dotted(path)}" for path in MODULES if path != "__version__.py"
    ]
    modules.append("vendored_core.__version__")
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(Path(__file__).parent / "embedded_dispatch_script.py"),
            str(tmp_path),
            json.dumps([*FORBIDDEN_PACKAGES, "supervaizer"]),
            *modules,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


_A2A_NAMES_SCRIPT = """
import sys

sys.path.insert(0, sys.argv[1])
for name in {forbidden!r}:
    sys.modules[name] = None
import vendored_core.protocol.a2a as a2a

modules = {{}}
for name in a2a.__all__:
    try:
        getattr(a2a, name)
    except ImportError as error:
        assert "not part of the embeddable core" in str(error), str(error)
        assert error.name in str(error), str(error)
        modules[name] = error.name.removeprefix("vendored_core.protocol.a2a.")
    else:
        raise AssertionError(name + " resolved without its module")
assert modules["create_routes"] == "routes", modules
assert modules["create_agent_card"] == "model", modules
assert not hasattr(a2a, "no_such_name")
"""


def test_core_a2a_names_outside_the_manifest_fail_clearly(tmp_path: Path) -> None:
    _copy_core(tmp_path / "vendored_core")
    result = _run(_A2A_NAMES_SCRIPT, str(tmp_path))
    assert result.returncode == 0, result.stderr


def test_core_a2a_names_keep_a_missing_dependency_error(tmp_path: Path) -> None:
    _copy_core(tmp_path / "vendored_core")
    routes = tmp_path / "vendored_core" / "protocol" / "a2a" / "routes.py"
    routes.write_text("import fastapi\n")
    script = _IMPORT_SCRIPT + "sys.modules['vendored_core.protocol.a2a'].create_routes"
    result = _run(script, str(tmp_path), "vendored_core.protocol.a2a")
    assert result.returncode != 0
    assert "import of fastapi halted" in result.stderr
    assert "embeddable core" not in result.stderr


_CONTROLLER_LOGGING_SCRIPT = """
import logging
import sys

sys.path.insert(0, sys.argv[1])
for name in {forbidden!r}:
    sys.modules[name] = None
from vendored_core.common import configure_controller_logging

host = logging.StreamHandler()
logging.getLogger("supervaizer").addHandler(host)
try:
    configure_controller_logging("INFO")
except RuntimeError as error:
    assert "server" in str(error) and "loguru" in str(error), str(error)
else:
    raise AssertionError("configured logging without the server backend")
assert logging.getLogger("supervaizer").handlers == [host]
"""


def test_core_controller_logging_refuses_the_stdlib_backend(tmp_path: Path) -> None:
    _copy_core(tmp_path / "vendored_core")
    result = _run(_CONTROLLER_LOGGING_SCRIPT, str(tmp_path))
    assert result.returncode == 0, result.stderr


def _httpx_level_after(statement: str) -> str:
    code = f"import logging; {statement}; print(logging.getLogger('httpx').level)"
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@pytest.mark.parametrize(
    "module",
    ["supervaizer.account_service", "supervaizer.rule_controls", "supervaizer.server"],
)
def test_server_install_keeps_the_httpx_debug_level(module: str) -> None:
    assert _httpx_level_after(f"import {module}") == str(logging.DEBUG)


def test_contract_imports_leave_the_httpx_level_alone() -> None:
    assert _httpx_level_after("import supervaizer.contracts") == str(logging.NOTSET)


def test_event_send_success_does_not_need_demjson3(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "demjson3", None)
    mock_post = mocker.patch("supervaizer.account_service._sync_httpx_client.post")
    mock_post.return_value.status_code = 200
    mock_post.return_value.text = json.dumps(WAKEUP_EVENT_RESPONSE)
    mock_post.return_value.raise_for_status = mocker.Mock()

    result = send_event_sync(
        account=account_fixture, sender=server_fixture, event=event_fixture
    )

    assert result.id == WAKEUP_EVENT_RESPONSE["id"]
