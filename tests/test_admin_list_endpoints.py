# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Behavior of the admin list endpoints: jobs, cases and agents.

The tests call the endpoints over HTTP, with a real in-memory StorageManager.
They read what the page template receives: the filtered, sorted and paginated
rows. They pin current behavior so the handlers can be restructured safely.
"""

import asyncio
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pytest_mock import MockerFixture

from supervaizer.admin import routes
from tests.admin_rig import AdminRig

JOBS: list[dict[str, Any]] = [
    {
        "id": "job-a",
        "name": "Alpha",
        "agent_name": "Agent One",
        "status": "completed",
        "created_at": "2024-01-03",
        "finished_at": "2024-01-04",
        "case_ids": ["c1", "c2"],
    },
    {
        "id": "job-b",
        "name": "Bravo",
        "agent_name": "Agent Two",
        "status": "in_progress",
        "created_at": "2024-01-01",
    },
    {
        "id": "job-c",
        "name": "Charlie",
        "agent_name": "agent one",
        "status": "failed",
        "created_at": "2024-01-02",
    },
]

CASES: list[dict[str, Any]] = [
    {
        "id": "case-1",
        "name": "Intake",
        "description": "Reads invoices",
        "status": "completed",
        "job_id": "job-a",
        "created_at": "2024-01-02",
        "finished_at": "2024-01-05",
        "total_cost": 2.5,
    },
    {
        "id": "case-2",
        "name": "Review",
        "description": "Checks totals",
        "status": "in_progress",
        "job_id": "job-a",
        "created_at": "2024-01-01",
        "total_cost": 10,
    },
    {
        "id": "case-3",
        "name": "Archive",
        "status": "failed",
        "job_id": "job-b",
        "created_at": "2024-01-03",
    },
]

AGENTS: list[dict[str, str]] = [
    {
        "name": "Zeta",
        "slug": "zeta",
        "description": "Does Z things",
        "type": "conversational",
    },
    {
        "name": "Alpha",
        "slug": "alpha",
        "description": "Helper for Zeta",
        "type": "Tooling",
    },
    {"name": "Mid"},
]


def test_dashboard_handler_passes_display_values_to_template(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    mocker.patch.object(routes, "VERSION", "controller-version-42")
    request = Request({"type": "http", "app": rig.client.app})

    response = asyncio.run(routes.AdminHandlers(rig.storage).admin_dashboard(request))

    assert response.status_code == 200
    args = rig.spy.call_args.args
    assert args[1] == "dashboard.html"
    assert args[2]["api_version"] == "controller-version-42"
    assert args[2]["system_status"] == "Online"


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [("styles.css", "text/css"), ("page.html", "text/html")],
)
def test_static_files_have_their_media_type(
    rig: AdminRig, tmp_path: Path, filename: str, content_type: str
) -> None:
    (tmp_path / filename).write_text("content")
    handler = routes.AdminHandlers(rig.storage)
    handler.static_dir = tmp_path
    app = FastAPI()
    app.add_api_route("/static/{file_path:path}", handler.serve_static)

    response = TestClient(app).get(f"/static/{filename}")

    assert response.status_code == 200
    assert response.content == b"content"
    assert response.headers["content-type"].split(";")[0] == content_type


@pytest.mark.parametrize(
    ("server", "shows_local_banner"),
    [
        (SimpleNamespace(supervisor_account=object()), False),
        (SimpleNamespace(), True),
    ],
)
def test_agents_page_local_banner_reflects_registration(
    rig: AdminRig,
    mocker: MockerFixture,
    server: SimpleNamespace,
    shows_local_banner: bool,
) -> None:
    mocker.patch(
        "supervaizer.admin.routes._get_server_info",
        return_value=SimpleNamespace(agents=[]),
    )
    rig.client.app.state.server = server

    response = rig.client.get("/manage/agents")

    assert response.status_code == 200
    assert (
        "Local mode — no Studio registration" in response.text
    ) is shows_local_banner


def test_agents_page_reports_server_information_failure(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    mocker.patch(
        "supervaizer.admin.routes._get_server_info",
        side_effect=RuntimeError("storage unavailable"),
    )

    response = rig.client.get("/manage/agents")

    assert response.status_code == 503
    assert response.json() == {"detail": "Server information unavailable"}


def test_test_log_endpoint_records_timestamped_info(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    enqueue = mocker.patch("supervaizer.admin.routes.add_log_to_queue")
    logger = mocker.patch("supervaizer.admin.routes.log.info")

    response = rig.client.get("/manage/test-log")

    assert response.status_code == 200
    assert response.json() == {"message": "Test log added to queue"}
    entry = enqueue.call_args.kwargs
    datetime.fromisoformat(entry["timestamp"])
    assert entry["level"] == "INFO"
    assert entry["message"].startswith("Test log message generated at ")
    logger.assert_called_once_with(f"Direct loguru test message: {entry['message']}")


def test_loguru_endpoint_emits_test_messages_at_each_level(rig: AdminRig) -> None:
    records: list[tuple[str, str]] = []

    def capture(message: Any) -> None:
        records.append((message.record["level"].name, message.record["message"]))

    sink_id = routes.log.add(capture, level="INFO")
    try:
        response = rig.client.get("/manage/test-loguru")
    finally:
        routes.log.remove(sink_id)

    assert response.status_code == 200
    assert response.json() == {"message": "Loguru test messages sent"}
    assert records == [
        ("INFO", "Testing loguru INFO message"),
        ("WARNING", "Testing loguru WARNING message"),
        ("ERROR", "Testing loguru ERROR message"),
    ]


@pytest.mark.parametrize("payload", [{}, {"command": ""}, {"command": "   "}])
def test_console_rejects_empty_commands(rig: AdminRig, payload: dict[str, str]) -> None:
    response = rig.client.post("/manage/api/console/execute", json=payload)

    assert response.status_code == 200
    assert response.json() == {"status": "error", "message": "No command provided"}


def test_console_reports_command_failure(rig: AdminRig, mocker: MockerFixture) -> None:
    mocker.patch(
        "supervaizer.admin.routes.process_console_command",
        side_effect=RuntimeError("command failed"),
    )

    response = rig.client.post("/manage/api/console/execute", json={"command": "help"})

    assert response.status_code == 200
    assert response.json() == {"status": "error", "message": "command failed"}


def test_console_failure_is_visible_in_log_stream(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    queue: asyncio.Queue[dict[str, str]] = asyncio.Queue()
    mocker.patch.object(routes, "log_queue", queue)
    mocker.patch.object(routes, "_log_listeners", [])
    mocker.patch.object(
        routes, "process_console_command", side_effect=RuntimeError("command failed")
    )

    response = rig.client.post("/manage/api/console/execute", json={"command": "help"})

    assert response.json() == {"status": "error", "message": "command failed"}
    queue.get_nowait()
    error = queue.get_nowait()
    assert error["level"] == "ERROR"
    assert error["message"] == "Command execution failed: command failed"
    datetime.fromisoformat(error["timestamp"])
    assert queue.empty()


@pytest.mark.parametrize(
    ("result", "level", "message"),
    [
        (
            {"level": "WARNING", "message": "Command output"},
            "WARNING",
            "Command output",
        ),
        ({}, "INFO", "Command executed"),
    ],
)
def test_console_logs_command_and_result(
    rig: AdminRig,
    mocker: MockerFixture,
    result: dict[str, str],
    level: str,
    message: str,
) -> None:
    process = mocker.patch(
        "supervaizer.admin.routes.process_console_command", return_value=result
    )
    enqueue = mocker.patch("supervaizer.admin.routes.add_log_to_queue")

    response = rig.client.post("/manage/api/console/execute", json={"command": "help"})

    assert response.json() == {"status": "success", "message": "Command executed"}
    process.assert_called_once_with("help")
    assert enqueue.call_count == 2
    command_log, result_log = [call.kwargs for call in enqueue.call_args_list]
    datetime.fromisoformat(command_log.pop("timestamp"))
    datetime.fromisoformat(result_log.pop("timestamp"))
    assert command_log == {"level": "USER", "message": "$ help"}
    assert result_log == {"level": level, "message": message}


def test_agents_page_displays_registered_agents(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    mocker.patch(
        "supervaizer.admin.routes._get_server_info",
        return_value=SimpleNamespace(
            agents=[{"name": "Invoice Reviewer", "slug": "invoice-reviewer"}]
        ),
    )

    response = rig.client.get("/manage/agents")

    assert response.status_code == 200
    assert "Invoice Reviewer" in response.text


def test_agents_page_shows_version_in_local_mode(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    mocker.patch(
        "supervaizer.admin.routes._get_server_info",
        return_value=SimpleNamespace(agents=[]),
    )
    mocker.patch("supervaizer.admin.routes.VERSION", "test-version-42")
    rig.client.app.state.server = SimpleNamespace(supervisor_account=None)

    response = rig.client.get("/manage/agents")

    assert response.status_code == 200
    assert "test-version-42" in response.text
    assert "Local mode" in response.text


def test_server_page_shows_live_configuration_without_saved_server_info(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    server = SimpleNamespace(supervisor_account=None)
    rig.client.app.state.server = server
    info = SimpleNamespace(
        host="live-server.example",
        port=8123,
        api_version="live-api-42",
        environment="staging",
        agents=[],
        start_time=0,
    )
    mocker.patch("supervaizer.server.get_server_info_from_storage", return_value=None)
    mocker.patch("supervaizer.server.get_server_info_from_live", return_value=info)
    mocker.patch("supervaizer.admin.routes.VERSION", "controller-version-42")

    response = rig.client.get("/manage/server")

    assert response.status_code == 200
    assert "live-server.example" in response.text
    assert "8123" in response.text
    assert "live-api-42" in response.text
    assert "staging" in response.text
    assert "controller-version-42" in response.text
    assert "Local mode" in response.text


@pytest.mark.parametrize("path", ["jobs", "cases"])
def test_list_page_shows_version_and_local_mode(
    rig: AdminRig, mocker: MockerFixture, path: str
) -> None:
    mocker.patch("supervaizer.admin.routes.API_VERSION", "test-version-42")
    rig.client.app.state.server = SimpleNamespace(supervisor_account=None)

    response = rig.client.get(f"/manage/{path}")

    assert response.status_code == 200
    assert "test-version-42" in response.text
    assert "Local mode" in response.text


def test_job_agent_filter_excludes_jobs_without_an_agent(rig: AdminRig) -> None:
    rig.seed(
        "Job", [{"id": "job-unassigned"}, {"id": "job-assigned", "agent_name": "XXXX"}]
    )

    page = rig.get("/manage/api/jobs?agent_name=xxxx")

    assert page.status == 200
    assert page.ids("jobs") == ["job-assigned"]
    assert page.context["total"] == 1


class TestJobsEndpoint:
    @pytest.fixture(autouse=True)
    def _seed(self, rig: AdminRig) -> None:
        rig.seed("Job", JOBS)

    def test_default_order_is_newest_first_and_uses_jobs_table(
        self, rig: AdminRig
    ) -> None:
        page = rig.get("/manage/api/jobs")
        assert page.status == 200
        assert page.template == "jobs_table.html"
        assert page.ids("jobs") == ["job-a", "job-c", "job-b"]

    def test_rows_are_formatted_for_display(self, rig: AdminRig) -> None:
        page = rig.get("/manage/api/jobs?sort=name")
        alpha, bravo, _ = page.context["jobs"]
        assert alpha == {
            "id": "job-a",
            "name": "Alpha",
            "agent_name": "Agent One",
            "status": "completed",
            "created_at": "2024-01-03",
            "finished_at": "2024-01-04",
            "case_count": 2,
        }
        assert bravo["finished_at"] is None
        assert bravo["case_count"] == 0

    def test_missing_fields_become_empty_strings(self, rig: AdminRig) -> None:
        rig.seed("Job", [{"id": "job-bare"}])
        page = rig.get("/manage/api/jobs?search=job-bare")
        assert page.context["jobs"] == [
            {
                "id": "job-bare",
                "name": "",
                "agent_name": "",
                "status": "",
                "created_at": "",
                "finished_at": None,
                "case_count": 0,
            }
        ]

    @pytest.mark.parametrize(
        ("query", "expected"),
        [
            ("status=completed", ["job-a"]),
            ("status=unknown", []),
            ("agent_name=AGENT%20ONE", ["job-a", "job-c"]),
            ("agent_name=two", ["job-b"]),
            ("search=brav", ["job-b"]),
            ("search=JOB-C", ["job-c"]),
            ("search=nothing-matches", []),
            ("status=failed&agent_name=one&search=char", ["job-c"]),
            ("status=failed&agent_name=two", []),
        ],
    )
    def test_filters(self, rig: AdminRig, query: str, expected: list[str]) -> None:
        page = rig.get(f"/manage/api/jobs?{query}")
        assert page.ids("jobs") == expected
        assert page.context["total"] == len(expected)

    @pytest.mark.parametrize(
        ("sort", "expected"),
        [
            ("created_at", ["job-b", "job-c", "job-a"]),
            ("-created_at", ["job-a", "job-c", "job-b"]),
            ("name", ["job-a", "job-b", "job-c"]),
            ("-name", ["job-c", "job-b", "job-a"]),
            ("status", ["job-a", "job-c", "job-b"]),
            ("-status", ["job-b", "job-c", "job-a"]),
            ("agent_name", ["job-a", "job-b", "job-c"]),
            ("-bogus", ["job-a", "job-b", "job-c"]),
        ],
    )
    def test_sort(self, rig: AdminRig, sort: str, expected: list[str]) -> None:
        assert rig.get(f"/manage/api/jobs?sort={sort}").ids("jobs") == expected

    @pytest.mark.parametrize(
        ("query", "expected", "has_next", "has_prev"),
        [
            ("limit=2", ["job-a", "job-c"], True, False),
            ("limit=2&skip=2", ["job-b"], False, True),
            ("limit=1&skip=1", ["job-c"], True, True),
            ("limit=3", ["job-a", "job-c", "job-b"], False, False),
            ("skip=5", [], False, True),
        ],
    )
    def test_pagination(
        self,
        rig: AdminRig,
        query: str,
        expected: list[str],
        has_next: bool,
        has_prev: bool,
    ) -> None:
        page = rig.get(f"/manage/api/jobs?{query}")
        assert page.ids("jobs") == expected
        assert page.context["total"] == 3
        assert (page.context["has_next"], page.context["has_prev"]) == (
            has_next,
            has_prev,
        )

    def test_pagination_context_echoes_limit_and_skip(self, rig: AdminRig) -> None:
        page = rig.get("/manage/api/jobs?limit=7&skip=1")
        assert (page.context["limit"], page.context["skip"]) == (7, 1)

    @pytest.mark.parametrize("query", ["limit=101", "skip=-1"])
    def test_out_of_range_paging_is_rejected(self, rig: AdminRig, query: str) -> None:
        assert rig.get(f"/manage/api/jobs?{query}").status == 422

    def test_storage_failure_becomes_500_with_message(
        self, rig: AdminRig, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            rig.storage, "get_objects", side_effect=RuntimeError("boom")
        )
        page = rig.get("/manage/api/jobs")
        assert page.status == 500
        assert page.response.json()["detail"] == "boom"


class TestCasesEndpoint:
    @pytest.fixture(autouse=True)
    def _seed(self, rig: AdminRig) -> None:
        rig.seed("Case", CASES)

    def test_default_order_is_newest_first_and_uses_cases_table(
        self, rig: AdminRig
    ) -> None:
        page = rig.get("/manage/api/cases")
        assert page.status == 200
        assert page.template == "cases_table.html"
        assert page.ids("cases") == ["case-3", "case-1", "case-2"]

    def test_rows_are_formatted_for_display(self, rig: AdminRig) -> None:
        page = rig.get("/manage/api/cases?sort=name")
        archive, intake, _ = page.context["cases"]
        assert intake == {
            "id": "case-1",
            "name": "Intake",
            "description": "Reads invoices",
            "status": "completed",
            "job_id": "job-a",
            "created_at": "2024-01-02",
            "finished_at": "2024-01-05",
            "total_cost": 2.5,
        }
        assert archive["description"] == ""
        assert archive["finished_at"] is None
        assert archive["total_cost"] == 0.0

    def test_missing_fields_become_empty_strings(self, rig: AdminRig) -> None:
        rig.seed("Case", [{"id": "case-bare"}])

        page = rig.get("/manage/api/cases?search=case-bare")

        assert page.context["cases"] == [
            {
                "id": "case-bare",
                "name": "",
                "description": "",
                "status": "",
                "job_id": "",
                "created_at": "",
                "finished_at": None,
                "total_cost": 0.0,
            }
        ]

    @pytest.mark.parametrize(
        ("query", "expected"),
        [
            ("status=failed", ["case-3"]),
            ("job_id=job-a", ["case-1", "case-2"]),
            ("job_id=JOB-A", []),
            ("search=INTAKE", ["case-1"]),
            ("search=case-2", ["case-2"]),
            ("search=totals", ["case-2"]),
            ("search=nothing-matches", []),
            ("status=completed&job_id=job-a&search=invoices", ["case-1"]),
            ("status=completed&job_id=job-b", []),
        ],
    )
    def test_filters(self, rig: AdminRig, query: str, expected: list[str]) -> None:
        page = rig.get(f"/manage/api/cases?{query}")
        assert sorted(page.ids("cases")) == sorted(expected)
        assert page.context["total"] == len(expected)

    @pytest.mark.parametrize(
        ("sort", "expected"),
        [
            ("created_at", ["case-2", "case-1", "case-3"]),
            ("-created_at", ["case-3", "case-1", "case-2"]),
            ("name", ["case-3", "case-1", "case-2"]),
            ("status", ["case-1", "case-3", "case-2"]),
            ("total_cost", ["case-3", "case-1", "case-2"]),
            ("-total_cost", ["case-2", "case-1", "case-3"]),
            ("job_id", ["case-1", "case-2", "case-3"]),
        ],
    )
    def test_sort(self, rig: AdminRig, sort: str, expected: list[str]) -> None:
        assert rig.get(f"/manage/api/cases?sort={sort}").ids("cases") == expected

    @pytest.mark.parametrize(
        ("query", "expected", "has_next", "has_prev"),
        [
            ("limit=2", ["case-3", "case-1"], True, False),
            ("limit=2&skip=2", ["case-2"], False, True),
            ("skip=5", [], False, True),
        ],
    )
    def test_pagination(
        self,
        rig: AdminRig,
        query: str,
        expected: list[str],
        has_next: bool,
        has_prev: bool,
    ) -> None:
        page = rig.get(f"/manage/api/cases?{query}")
        assert page.ids("cases") == expected
        assert page.context["total"] == 3
        assert (page.context["has_next"], page.context["has_prev"]) == (
            has_next,
            has_prev,
        )

    @pytest.mark.parametrize("query", ["limit=101", "skip=-1"])
    def test_out_of_range_paging_is_rejected(self, rig: AdminRig, query: str) -> None:
        assert rig.get(f"/manage/api/cases?{query}").status == 422

    def test_storage_failure_becomes_500_with_message(
        self, rig: AdminRig, mocker: MockerFixture
    ) -> None:
        mocker.patch.object(
            rig.storage, "get_objects", side_effect=RuntimeError("boom")
        )
        page = rig.get("/manage/api/cases")
        assert page.status == 500
        assert page.response.json()["detail"] == "boom"


class TestAgentsEndpoint:
    @pytest.fixture(autouse=True)
    def _server_info(self, mocker: MockerFixture) -> None:
        mocker.patch(
            "supervaizer.admin.routes._get_server_info",
            return_value=SimpleNamespace(agents=[dict(a) for a in AGENTS]),
        )

    def test_uses_agents_grid_template_and_keeps_registration_order(
        self, rig: AdminRig
    ) -> None:
        page = rig.get("/manage/api/agents")
        assert page.status == 200
        assert page.template == "agents_grid.html"
        assert page.names("agents") == ["Zeta", "Alpha", "Mid"]

    @pytest.mark.parametrize(
        ("query", "expected"),
        [
            ("status=all", ["Zeta", "Alpha", "Mid"]),
            ("status=active", ["Zeta", "Alpha", "Mid"]),
            ("status=inactive", []),
            ("agent_type=conversational", ["Zeta", "Mid"]),
            ("agent_type=CONVERSATIONAL", ["Zeta", "Mid"]),
            ("agent_type=tooling", ["Alpha"]),
            ("agent_type=nothing", []),
            ("search=zeta", ["Zeta", "Alpha"]),
            ("search=helper", ["Alpha"]),
            ("search=MID", ["Mid"]),
            ("search=nothing-matches", []),
            ("agent_type=tooling&search=zeta", ["Alpha"]),
        ],
    )
    def test_filters(self, rig: AdminRig, query: str, expected: list[str]) -> None:
        assert rig.get(f"/manage/api/agents?{query}").names("agents") == expected

    @pytest.mark.parametrize(
        ("sort", "expected"),
        [
            ("name", ["Alpha", "Mid", "Zeta"]),
            ("-name", ["Zeta", "Mid", "Alpha"]),
            ("created_at", ["Zeta", "Alpha", "Mid"]),
            ("-created_at", ["Zeta", "Alpha", "Mid"]),
            ("bogus", ["Zeta", "Alpha", "Mid"]),
        ],
    )
    def test_sort(self, rig: AdminRig, sort: str, expected: list[str]) -> None:
        assert rig.get(f"/manage/api/agents?sort={sort}").names("agents") == expected


class TestAgentsEndpointWithoutServerInfo:
    def test_missing_server_info_is_reported_as_500(
        self, rig: AdminRig, mocker: MockerFixture
    ) -> None:
        mocker.patch("supervaizer.admin.routes._get_server_info", return_value=None)
        page = rig.get("/manage/api/agents")
        assert page.status == 500
        assert "Server information not available" in page.response.json()["detail"]


def test_recent_activity_excludes_jobs_before_the_last_five(rig: AdminRig) -> None:
    rig.seed(
        "Job",
        [
            {
                "id": f"job-{index}",
                "name": f"Job {index}",
                "status": "completed",
                "created_at": f"2024-01-0{index}",
            }
            for index in range(1, 7)
        ],
    )

    page = rig.get("/manage/api/recent-activity")

    assert page.status == 200
    assert page.ids("activities") == ["job-6", "job-5", "job-4", "job-3", "job-2"]


def test_agent_details_uses_live_server_when_storage_has_no_server_info(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    live_server = SimpleNamespace()
    rig.client.app.state.server = live_server
    mocker.patch("supervaizer.server.get_server_info_from_storage", return_value=None)
    get_live_info = mocker.patch(
        "supervaizer.server.get_server_info_from_live",
        return_value=SimpleNamespace(agents=[AGENTS[0]]),
    )

    page = rig.get("/manage/api/agents/zeta")

    assert page.status == 200
    assert page.context["agent"] == AGENTS[0]
    get_live_info.assert_called_once_with(live_server)


def test_recent_activity_combines_typed_jobs_and_last_five_cases(rig: AdminRig) -> None:
    rig.seed(
        "Case",
        [
            {
                "id": f"case-{index}",
                "name": f"Case {index}",
                "status": "completed",
                "created_at": f"2024-01-0{index}",
                "job_id": "job-a",
            }
            for index in range(1, 7)
        ],
    )
    rig.seed(
        "Job",
        [
            {
                "id": "job-a",
                "name": "Alpha",
                "status": "completed",
                "created_at": "2024-01-07",
                "agent_name": "Agent One",
            }
        ],
    )

    page = rig.get("/manage/api/recent-activity")

    assert page.status == 200
    assert page.ids("activities") == [
        "job-a",
        "case-6",
        "case-5",
        "case-4",
        "case-3",
        "case-2",
    ]
    assert page.context["activities"][0] == {
        "type": "job",
        "id": "job-a",
        "name": "Alpha",
        "status": "completed",
        "created_at": "2024-01-07",
        "agent_name": "Agent One",
    }
    assert page.context["activities"][1] == {
        "type": "case",
        "id": "case-6",
        "name": "Case 6",
        "status": "completed",
        "created_at": "2024-01-06",
        "job_id": "job-a",
    }


def test_console_page_uses_console_template(rig: AdminRig) -> None:
    page = rig.get("/manage/console")

    assert page.status == 200
    assert page.template == "console.html"


def test_dashboard_includes_configured_server_id(
    rig: AdminRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPERVAIZER_SERVER_ID", "controller-42")
    request = Request({"type": "http", "app": rig.client.app})

    response = asyncio.run(routes.AdminHandlers(rig.storage).admin_dashboard(request))

    assert response.status_code == 200
    assert rig.spy.call_args.args[2]["server_id"] == "controller-42"


def test_server_status_api_uses_request_server(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    status = mocker.patch.object(routes, "get_server_status")
    mocker.patch.object(
        routes.templates, "TemplateResponse", return_value=routes.Response()
    )

    response = rig.client.get("/manage/api/server/status")

    assert response.status_code == 200
    request = status.call_args.args[0]
    assert isinstance(request, Request)
    assert request.app is rig.client.app


def test_server_status_api_renders_status_cards(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    status = object()
    mocker.patch.object(routes, "get_server_status", return_value=status)
    template = mocker.patch.object(
        routes.templates, "TemplateResponse", return_value=routes.Response()
    )

    response = rig.client.get("/manage/api/server/status")

    assert response.status_code == 200
    request, name, context = template.call_args.args
    assert name == "server_status_cards.html"
    assert context == {"request": request, "server_status": status}


@pytest.mark.parametrize(
    ("path", "template"),
    [("jobs", "jobs_list.html"), ("cases", "cases_list.html")],
)
def test_list_pages_use_their_matching_templates(
    rig: AdminRig, path: str, template: str
) -> None:
    page = rig.get(f"/manage/{path}")

    assert page.status == 200
    assert page.template == template
    assert isinstance(page.context["request"], Request)


def test_console_template_receives_the_same_request_as_its_context(
    rig: AdminRig,
) -> None:
    page = rig.get("/manage/console")

    assert page.status == 200
    request = rig.spy.call_args.args[0]
    assert isinstance(request, Request)
    assert page.context == {"request": request}


def test_agents_list_uses_live_server_when_storage_has_no_server_info(
    rig: AdminRig, mocker: MockerFixture
) -> None:
    live_server = SimpleNamespace()
    rig.client.app.state.server = live_server
    mocker.patch("supervaizer.server.get_server_info_from_storage", return_value=None)
    mocker.patch(
        "supervaizer.server.get_server_info_from_live",
        return_value=SimpleNamespace(agents=[AGENTS[0]]),
    )

    page = rig.get("/manage/api/agents")

    assert page.status == 200
    assert page.names("agents") == ["Zeta"]
