# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The embeddable core imports with only pydantic, httpx, cryptography, websockets."""

import ast
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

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


def test_manifest_modules_import_without_server_dependencies(tmp_path: Path) -> None:
    vendored = tmp_path / "vendored_core"
    _copy_core(vendored)
    modules = [
        f"vendored_core.{_dotted(path)}" for path in MODULES if path != "__version__.py"
    ]
    modules.append("vendored_core.__version__")
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            _IMPORT_SCRIPT.format(forbidden=FORBIDDEN_PACKAGES),
            str(tmp_path),
            *modules,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_import_blocking_catches_a_forbidden_import(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_text("import loguru\n")
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            _IMPORT_SCRIPT.format(forbidden=FORBIDDEN_PACKAGES),
            str(tmp_path),
            "bad",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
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
