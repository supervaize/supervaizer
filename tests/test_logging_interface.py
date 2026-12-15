# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Logging interface and lazy imports of the embeddable core."""

import importlib
import json
import logging
import subprocess
import sys
from collections.abc import Iterator

import pytest

from supervaizer import logging_interface
from supervaizer.common import ApiSuccess, log
from supervaizer.logging_interface import CoreLogger, StdlibLogger, set_log_backend
from supervaizer.logging_loguru import log as loguru_log


@pytest.fixture
def stdlib_backend() -> Iterator[None]:
    set_log_backend(StdlibLogger(logging.getLogger("supervaizer")))
    yield
    set_log_backend(loguru_log)


def test_server_install_logs_through_loguru() -> None:
    messages: list[str] = []
    sink_id = log.add(messages.append, format="{message}", level="INFO")
    try:
        log.info("hello {}", "world")
    finally:
        log.remove(sink_id)

    assert messages == ["hello world\n"]


def test_stdlib_backend_formats_like_loguru(
    stdlib_backend: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="supervaizer"):
        log.warning("agent={} action={}", "a", "b")
        log.success("done")
        log.debug("braces {x}", x=1)
        log.info("plain {braces}")

    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("WARNING", "agent=a action=b"),
        ("INFO", "done"),
        ("DEBUG", "braces 1"),
        ("INFO", "plain {braces}"),
    ]
    assert caplog.records[0].funcName == "test_stdlib_backend_formats_like_loguru"


def test_stdlib_backend_bind_and_exception(
    stdlib_backend: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="supervaizer"):
        log.bind(module="supervaize", key_preview="***").warning("denied")
        try:
            raise ValueError("boom")
        except ValueError:
            log.exception("failed")
            log.opt(exception=True).error("failed again")
            log.opt(exception=False).error("no trace")

    denied, failed, again, no_trace = caplog.records
    assert denied.supervaizer_extra == {"module": "supervaize", "key_preview": "***"}  # type: ignore[attr-defined]
    assert failed.exc_info is not None
    assert again.exc_info is not None
    assert no_trace.exc_info is None


def test_stdlib_backend_skips_disabled_levels(
    stdlib_backend: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="supervaizer"):
        log.info("hidden")

    assert caplog.records == []


def test_stdlib_backend_has_no_loguru_only_methods(stdlib_backend: None) -> None:
    with pytest.raises(AttributeError, match="remove"):
        log.remove()


def test_stdlib_logger_satisfies_the_core_interface() -> None:
    backend: CoreLogger = StdlibLogger(logging.getLogger("supervaizer"))
    assert backend.bind(a=1) is not backend
    assert logging_interface.log is log


def test_api_success_string_detail_uses_standard_json_numbers() -> None:
    success = ApiSuccess(
        message="ok", detail='{"id": "1", "price": 0.30000000000000004, "n": 1e2}'
    )

    assert success.id == "1"
    assert success.detail == {
        "object": {"id": "1", "price": 0.30000000000000004, "n": 100.0}
    }
    assert type(success.detail["object"]["price"]) is float


@pytest.mark.parametrize(
    "detail", ["not json", "", "{'a': 1}", "{a: 1}", '{"a": 1,}', '{"a": 1} extra']
)
def test_api_success_rejects_what_standard_json_rejects(detail: str) -> None:
    with pytest.raises(json.JSONDecodeError):
        ApiSuccess(message="ok", detail=detail)


def test_api_success_json_that_is_not_an_object_has_no_id() -> None:
    with pytest.raises(AttributeError):
        ApiSuccess(message="ok", detail="[1, 2]")


def test_a2a_package_keeps_its_exports_and_loads_routes_lazily() -> None:
    a2a = importlib.import_module("supervaizer.protocol.a2a")
    routes = importlib.import_module("supervaizer.protocol.a2a.routes")
    model = importlib.import_module("supervaizer.protocol.a2a.model")

    assert sorted(a2a.__all__) == [
        "create_agent_card",
        "create_agents_list",
        "create_controller_routes",
        "create_health_data",
        "create_routes",
    ]
    assert a2a.create_routes is routes.create_routes
    assert a2a.create_controller_routes is routes.create_controller_routes
    assert a2a.create_agent_card is model.create_agent_card
    with pytest.raises(AttributeError):
        _ = a2a.missing_name


def test_importing_the_a2a_controller_does_not_load_the_routes() -> None:
    script = (
        "import sys\n"
        "import supervaizer.protocol.a2a.controller\n"
        "assert 'supervaizer.protocol.a2a.routes' not in sys.modules\n"
        "assert 'supervaizer.protocol.a2a.model' not in sys.modules\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
