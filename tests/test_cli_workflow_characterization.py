# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Pin CLI file and startup behavior before extracting its steps."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import mock_open, patch

import pytest
from pytest_mock import MockerFixture
from typer.testing import CliRunner

from supervaizer import cli
from supervaizer.server import Server


@pytest.fixture(autouse=True)
def isolated_cli_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mocker: MockerFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(cli, "_check_version", return_value=(True, None))


@pytest.mark.parametrize("choice", ["n\n", "y\n"])
def test_refresh_instructions_preserves_or_replaces_an_existing_file(
    tmp_path: Path, choice: str
) -> None:
    target = tmp_path / "supervaize_instructions.html"
    target.write_text("existing documentation")

    result = CliRunner().invoke(
        cli.app, ["scaffold", "refresh-instructions"], input=choice
    )

    assert result.exit_code == 0
    if choice == "n\n":
        assert target.read_text() == "existing documentation"
        assert "Cancelled." in result.stdout
    else:
        assert "existing documentation" not in target.read_text()
        assert "Created fresh instructions template" in result.stdout


def test_refresh_force_skips_the_prompt(tmp_path: Path, mocker: MockerFixture) -> None:
    target = tmp_path / "supervaize_instructions.html"
    target.write_text("old")
    prompt = mocker.patch.object(cli.Confirm, "ask")

    result = CliRunner().invoke(
        cli.app, ["scaffold", "refresh-instructions", "--force"]
    )

    assert result.exit_code == 0
    assert target.read_text() != "old"
    assert "Deleted" in result.stdout
    prompt.assert_not_called()


def test_refresh_uses_the_control_file_environment_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "controller"
    directory.mkdir()
    monkeypatch.setenv("SUPERVAIZER_SCRIPT_PATH", str(directory / "control.py"))

    result = CliRunner().invoke(cli.app, ["scaffold", "refresh-instructions"])

    assert result.exit_code == 0
    assert (directory / "supervaize_instructions.html").read_text()
    assert "Created fresh instructions template" in result.stdout


def test_refresh_custom_filename_still_creates_the_fixed_template_name(
    tmp_path: Path,
) -> None:
    custom = tmp_path / "custom.html"
    custom.write_text("old custom file")

    result = CliRunner().invoke(
        cli.app,
        ["scaffold", "refresh-instructions", "--output-path", str(custom), "--force"],
    )

    assert result.exit_code == 0
    assert not custom.exists()
    assert (tmp_path / "supervaize_instructions.html").read_text()
    assert str(custom) in result.stdout.replace("\n", "")


@pytest.mark.parametrize("existing", [False, True])
def test_scaffold_instructions_creates_or_preserves_the_canonical_file(
    tmp_path: Path, existing: bool
) -> None:
    target = tmp_path / "supervaize_instructions.html"
    if existing:
        target.write_text("user documentation")

    result = CliRunner().invoke(
        cli.app,
        [
            "scaffold",
            "instructions",
            "--control-file",
            str(tmp_path / "supervaizer_control.py"),
        ],
    )

    assert result.exit_code == 0, result.stdout
    assert {path.name for path in tmp_path.iterdir()} == {
        "supervaize_instructions.html"
    }
    if existing:
        assert target.read_text() == "user documentation"
    else:
        assert target.read_text()


@pytest.mark.parametrize(
    ("shell_public_url", "public_url", "expected_public_url"),
    [
        (None, None, "https://script.example.test"),
        (None, "https://cli.example.test", "https://cli.example.test"),
        ("https://shell.example.test", None, "https://shell.example.test"),
        (
            "https://shell.example.test",
            "https://cli.example.test",
            "https://cli.example.test",
        ),
    ],
)
def test_start_selects_the_first_server_and_keeps_override_rules(
    tmp_path: Path,
    mocker: MockerFixture,
    shell_public_url: str | None,
    public_url: str | None,
    expected_public_url: str,
) -> None:
    control = tmp_path / "control.py"
    control.write_text(
        "from supervaizer.server import Server\n"
        "z_server = Server(agents=[], host='old-z', port=12)\n"
        "a_server = Server(agents=[], host='old-a', port=13, "
        "public_url='https://script.example.test')\n"
    )
    launch = mocker.patch.object(Server, "launch", autospec=True)
    args = ["start", "--host", "127.0.0.2", "--port", "9010"]
    if public_url is not None:
        args.extend(["--public-url", public_url])
    args.append(str(control))

    environment = (
        {"SUPERVAIZER_PUBLIC_URL": shell_public_url}
        if shell_public_url is not None
        else {}
    )
    with patch.dict(os.environ, environment, clear=True):
        result = CliRunner().invoke(cli.app, args)
        assert os.environ.get("SUPERVAIZER_PUBLIC_URL") == (
            expected_public_url if public_url is not None else shell_public_url
        )

    assert result.exit_code == 0, result.stdout
    launch.assert_called_once()
    selected = cast(Server, launch.call_args.args[0])
    assert selected.host == "127.0.0.2"
    assert selected.port == 9010
    assert selected.public_url == expected_public_url
    assert launch.call_args.kwargs == {"log_level": "INFO"}


def test_start_rejects_a_control_script_without_a_server(tmp_path: Path) -> None:
    control = tmp_path / "control.py"
    control.write_text("ordinary_value = 1\n")

    with patch.dict(os.environ, {}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", str(control)])

    assert result.exit_code == 1
    assert "No Server instance found" in result.stdout


@pytest.mark.parametrize("missing_loader", [False, True])
def test_start_reports_an_unloadable_script(
    tmp_path: Path, mocker: MockerFixture, missing_loader: bool
) -> None:
    control = tmp_path / "control.py"
    control.write_text("ordinary_value = 1\n")
    spec = mocker.Mock(loader=None) if missing_loader else None
    mocker.patch("importlib.util.spec_from_file_location", return_value=spec)

    with patch.dict(os.environ, {}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", str(control)])

    assert result.exit_code == 1
    assert "Could not load" in result.stdout


def test_local_start_parses_mocked_configuration_without_overriding_existing_values(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    mocked_file = mock_open(
        read_data="\n# comment\ninvalid\n=ignored\n SPACE = trimmed \nEXISTING=replace\nHAS_EQUALS=x=y\n"
    )
    mocker.patch.object(cli, "open", mocked_file, create=True)
    mocker.patch.object(
        cli.os.path, "isfile", side_effect=lambda path: str(path).endswith(".env")
    )
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(
        os.environ, {"EXISTING": "keep", "SUPERVAIZER_API_KEY": "dummy-key"}, clear=True
    ):
        result = CliRunner().invoke(cli.app, ["start", "--local", "--port", "9011"])
        assert result.exit_code == 0, result.stdout
        assert os.environ["EXISTING"] == "keep"
        assert os.environ["SPACE"] == "trimmed"
        assert os.environ["HAS_EQUALS"] == "x=y"
        assert os.environ["SUPERVAIZER_LOCAL_MODE"] == "true"
        assert os.environ["SUPERVAIZER_HOST"] == "127.0.0.1"
        assert os.environ["SUPERVAIZER_PUBLIC_URL"] == "http://127.0.0.1:9011"

    mocked_file.assert_called_once_with(str(tmp_path / ".env"))
    launch.assert_called_once()


@pytest.mark.parametrize(
    ("option", "expected_environment"),
    [(["--environment", "production"], "production"), ([], "staging")],
)
def test_local_start_environment_flag_overrides_shell_only_when_explicit(
    mocker: MockerFixture, option: list[str], expected_environment: str
) -> None:
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(
        os.environ,
        {
            "SUPERVAIZER_API_KEY": "dummy-key",
            "SUPERVAIZER_ENVIRONMENT": "staging",
        },
        clear=True,
    ):
        result = CliRunner().invoke(cli.app, ["start", "--local", *option])

        assert result.exit_code == 0, result.stdout
        assert os.environ["SUPERVAIZER_ENVIRONMENT"] == expected_environment

    launch.assert_called_once()
    assert launch.call_args.args[0].environment == expected_environment


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (None, False),
        (SimpleNamespace(name="DEFAULT"), False),
        (SimpleNamespace(name="ENVIRONMENT"), False),
        (SimpleNamespace(name="COMMANDLINE"), True),
        (object(), False),
    ],
)
def test_cli_detects_only_explicit_command_line_options(
    mocker: MockerFixture, source: Any, expected: bool
) -> None:
    context = mocker.Mock()
    context.get_parameter_source.return_value = source

    assert cli._cli_set_parameter(context, "host") is expected
    context.get_parameter_source.assert_called_once_with("host")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        ("", False),
        ("false", False),
        ("0", False),
        ("TRUE", True),
        ("1", True),
        ("YES", True),
    ],
)
def test_cli_environment_flags_accept_supported_values(
    monkeypatch: pytest.MonkeyPatch, value: str | None, expected: bool
) -> None:
    if value is None:
        monkeypatch.delenv("SUPERVAIZER_TEST_FLAG", raising=False)
    else:
        monkeypatch.setenv("SUPERVAIZER_TEST_FLAG", value)

    assert cli._env_flag_is_true("SUPERVAIZER_TEST_FLAG") is expected


@pytest.mark.parametrize("local", [True, False])
def test_existing_control_script_does_not_use_local_fallback(
    tmp_path: Path, local: bool
) -> None:
    script = tmp_path / "controller.py"
    script.write_text("# test control script\n")

    assert cli._resolve_start_script(str(script), local) == (str(script), False)


def test_start_uses_the_configured_control_script_when_path_is_omitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "configured-control.py"
    script.write_text("# configured control script\n")
    monkeypatch.setenv("SUPERVAIZER_SCRIPT_PATH", str(script))

    assert cli._resolve_start_script(None, False) == (str(script), False)


def test_local_start_configures_the_server_endpoints_and_address(
    mocker: MockerFixture,
) -> None:
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(
        os.environ,
        {
            "SUPERVAIZER_LOCAL_MODE": "true",
            "SUPERVAIZER_PUBLIC_URL": "https://controller.example.test",
        },
        clear=True,
    ):
        cli._launch_local_fallback("127.0.0.2", 9012, False, "dev", "INFO")

    launch.assert_called_once()
    server = cast(Server, launch.call_args.args[0])
    assert server.a2a_endpoints is True
    assert server.host == "127.0.0.2"
    assert server.port == 9012
    assert server.public_url == "https://controller.example.test"


def test_explicit_persist_overrides_disabled_shell_setting(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {"SUPERVAIZER_PERSISTENCE": "false"}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", "--local", "--persist"])

        assert result.exit_code == 0, result.stdout
        assert os.environ["SUPERVAIZER_PERSISTENCE"] == "true"


def test_scaffold_instructions_warns_when_preserving_existing_file(
    tmp_path: Path,
) -> None:
    target = tmp_path / "supervaize_instructions.html"
    target.write_text("user documentation")

    result = CliRunner().invoke(cli.app, ["scaffold", "instructions"])

    assert result.exit_code == 0
    assert target.read_text() == "user documentation"
    assert "already exists" in result.stdout
    assert "--force" in result.stdout


def test_scaffold_instructions_reports_missing_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "__file__", str(tmp_path / "cli.py"))

    result = CliRunner().invoke(cli.app, ["scaffold", "instructions"])

    assert result.exit_code == 1
    assert "Template file not found" in result.stdout
    assert not (tmp_path / "supervaize_instructions.html").exists()


def test_start_ignores_environment_file_comments_with_equals(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    env_file = tmp_path / "settings.conf"
    env_file.write_text("# DISABLED_SETTING=should-not-load\nACTIVE_SETTING=loaded\n")
    control = tmp_path / "control.py"
    control.write_text(
        "from supervaizer.server import Server\nserver = Server(agents=[])\n"
    )
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {}, clear=True):
        result = CliRunner().invoke(
            cli.app, ["start", "--env-file", str(env_file), str(control)]
        )

        assert result.exit_code == 0, result.stdout
        assert os.environ["ACTIVE_SETTING"] == "loaded"
        assert "# DISABLED_SETTING" not in os.environ

    launch.assert_called_once()


def test_start_loads_exported_environment_variable(
    tmp_path: Path, mocker: MockerFixture
) -> None:
    env_file = tmp_path / "settings.conf"
    env_file.write_text("export CLI_EXPORTED_SETTING=loaded\n")
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {}, clear=True):
        result = CliRunner().invoke(
            cli.app, ["start", "--local", "--env-file", str(env_file)]
        )

        assert result.exit_code == 0, result.stdout
        assert os.environ["CLI_EXPORTED_SETTING"] == "loaded"
        assert "export CLI_EXPORTED_SETTING" not in os.environ

    launch.assert_called_once()


@pytest.mark.parametrize("host", ["::", ""])
def test_local_start_normalizes_unspecified_hosts_to_loopback(
    host: str,
) -> None:
    with patch.dict(os.environ, {}, clear=True):
        result = cli._prepare_local_start(host, 9012, None, False)

        assert result == ("127.0.0.1", "http://127.0.0.1:9012")
        assert os.environ["SUPERVAIZER_HOST"] == "127.0.0.1"
        assert os.environ["SUPERVAIZER_PUBLIC_URL"] == "http://127.0.0.1:9012"


def test_local_start_passes_requested_log_level_to_server(
    mocker: MockerFixture,
) -> None:
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {}, clear=True):
        result = CliRunner().invoke(
            cli.app, ["start", "--local", "--log-level", "WARNING"]
        )

    assert result.exit_code == 0, result.stdout
    launch.assert_called_once()
    assert launch.call_args.kwargs == {"log_level": "WARNING"}


def test_create_instructions_preserves_existing_file_by_default(tmp_path: Path) -> None:
    target = tmp_path / "supervaize_instructions.html"
    target.write_text("user documentation")

    assert cli._create_instructions_file(tmp_path) == target
    assert target.read_text() == "user documentation"


@pytest.mark.parametrize("explicit", [False, True])
def test_resolve_public_url_obeys_explicit_flag(
    monkeypatch: pytest.MonkeyPatch, explicit: bool
) -> None:
    monkeypatch.setenv("SUPERVAIZER_PUBLIC_URL", "https://shell.example.test")

    result = cli._resolve_start_public_url("https://cli.example.test", explicit)

    assert result == (
        "https://cli.example.test" if explicit else "https://shell.example.test"
    )


def test_start_loads_sibling_module_from_control_script_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    directory = tmp_path / "controller"
    directory.mkdir()
    (directory / "sibling_controller_settings.py").write_text("PORT = 9123\n")
    control = directory / "control.py"
    control.write_text(
        "from sibling_controller_settings import PORT\n"
        "from supervaizer.server import Server\n"
        "server = Server(agents=[], port=PORT)\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", str(control)])

    assert result.exit_code == 0, result.stdout
    launch.assert_called_once()


def test_version_reports_installed_and_latest_versions(mocker: MockerFixture) -> None:
    mocker.patch.object(cli, "_check_version", return_value=(True, "99.0.0"))

    result = CliRunner().invoke(cli.app, ["--version"])

    assert result.exit_code == 0, result.stdout
    assert f"Supervaizer v{cli.VERSION}" in result.stdout
    assert "Up to date (latest: v99.0.0)" in result.stdout


def test_version_reports_available_update(mocker: MockerFixture) -> None:
    mocker.stopall()
    mocker.patch.object(cli, "_version_status", None)
    check = mocker.patch.object(
        cli,
        "check_is_latest_version",
        new_callable=mocker.AsyncMock,
        return_value=(False, "99.0.0"),
    )

    result = CliRunner().invoke(cli.app, ["--version"])

    assert result.exit_code == 0, result.stdout
    assert "Latest available: v99.0.0" in result.stdout
    assert "pip install --upgrade supervaizer" in result.stdout
    check.assert_awaited_once()


def test_version_remains_available_when_update_check_fails(
    mocker: MockerFixture,
) -> None:
    mocker.stopall()
    mocker.patch.object(cli, "_version_status", None)
    mocker.patch.object(
        cli,
        "check_is_latest_version",
        new_callable=mocker.AsyncMock,
        side_effect=RuntimeError("network unavailable"),
    )

    result = CliRunner().invoke(cli.app, ["--version"])

    assert result.exit_code == 0, result.stdout
    assert "Unable to check for latest version" in result.stdout


def test_local_fallback_passes_requested_environment_to_server(
    mocker: MockerFixture,
) -> None:
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {}, clear=True):
        cli._launch_local_fallback("127.0.0.1", 9012, False, "production", "INFO")

    launch.assert_called_once()
    server = cast(Server, launch.call_args.args[0])
    assert server.environment == "production"


def test_control_script_prefers_sibling_module_over_existing_import_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    sibling_dir = tmp_path / "controller"
    sibling_dir.mkdir()
    competing_dir = tmp_path / "other"
    competing_dir.mkdir()
    module_name = "test_controller_path_precedence_settings"
    (sibling_dir / f"{module_name}.py").write_text(
        "URL = 'https://sibling.example.test'\n"
    )
    (competing_dir / f"{module_name}.py").write_text(
        "URL = 'https://other.example.test'\n"
    )
    control = sibling_dir / "control.py"
    control.write_text(
        f"from {module_name} import URL\n"
        "from supervaizer.server import Server\n"
        "server = Server(agents=[], public_url=URL)\n"
    )
    monkeypatch.syspath_prepend(str(competing_dir))
    launch = mocker.patch.object(Server, "launch", autospec=True)

    try:
        with patch.dict(os.environ, {}, clear=True):
            result = CliRunner().invoke(cli.app, ["start", str(control)])
    finally:
        sys.modules.pop(module_name, None)

    assert result.exit_code == 0, result.stdout
    launch.assert_called_once()
    assert launch.call_args.args[0].public_url == "https://sibling.example.test"


@pytest.mark.parametrize(
    ("is_latest", "latest_version", "warns"),
    [(False, "9.8.7", True), (True, "9.8.7", False), (False, None, False)],
)
def test_commands_warn_only_when_a_new_version_is_available(
    mocker: MockerFixture,
    is_latest: bool,
    latest_version: str | None,
    warns: bool,
) -> None:
    mocker.patch.object(cli, "_check_version", return_value=(is_latest, latest_version))

    result = CliRunner().invoke(cli.app, ["scaffold", "instructions"])

    assert result.exit_code == 0
    if warns:
        assert "v9.8.7 is available" in result.stdout
        assert "pip install --upgrade supervaizer" in result.stdout
    else:
        assert "Warning: You are running Supervaizer" not in result.stdout


def test_local_start_shows_urls_and_masks_the_configured_api_key(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {"SUPERVAIZER_API_KEY": "test-key"}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", "--local", "--port", "9012"])

    assert result.exit_code == 0, result.stdout
    assert "http://127.0.0.1:9012/docs" in result.stdout
    assert "http://127.0.0.1:9012/manage/" in result.stdout
    assert "API key for /manage: ********" in result.stdout.splitlines()
    assert "test-key" not in result.stdout


@pytest.mark.parametrize(
    ("api_key", "shown"),
    [
        ("12345678", "********"),
        ("123456789", "********6789"),
        ("made-up-controller-key-abcd", "********abcd"),
    ],
)
def test_local_start_shows_the_last_characters_of_a_long_key_only(
    mocker: MockerFixture, api_key: str, shown: str
) -> None:
    mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {"SUPERVAIZER_API_KEY": api_key}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", "--local"])

    assert result.exit_code == 0, result.stdout
    assert f"API key for /manage: {shown}" in result.stdout.splitlines()
    assert api_key not in result.stdout


def test_local_fallback_passes_access_and_public_url_configuration(
    mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPERVAIZER_PUBLIC_URL", "https://controller.example.test")
    controller = mocker.patch.object(cli, "_controller_type").return_value

    cli._launch_local_fallback("127.0.0.2", 9012, True, "dev", "WARNING")

    controller.assert_called_once_with(
        agents=[],
        supervisor_account=None,
        a2a_endpoints=True,
        admin_interface=True,
        host="127.0.0.2",
        port=9012,
        public_url="https://controller.example.test",
        debug=True,
        environment="dev",
        api_key=None,
    )
    controller.return_value.launch.assert_called_once_with(log_level="WARNING")


def test_explicit_port_and_log_level_override_shell_settings(
    mocker: MockerFixture,
) -> None:
    launch = mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(
        os.environ,
        {"SUPERVAIZER_PORT": "8111", "SUPERVAIZER_LOG_LEVEL": "WARNING"},
        clear=True,
    ):
        result = CliRunner().invoke(
            cli.app, ["start", "--local", "--port", "9222", "--log-level", "DEBUG"]
        )

    assert result.exit_code == 0, result.stdout
    server = cast(Server, launch.call_args.args[0])
    assert server.port == 9222
    assert launch.call_args.kwargs["log_level"] == "DEBUG"


def test_local_start_explains_studio_registration_and_default_key(
    mocker: MockerFixture,
) -> None:
    mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", "--local"])

    assert result.exit_code == 0, result.stdout
    assert "No Studio registration" in result.stdout
    assert "local-dev" in result.stdout


def test_local_start_displays_the_exact_default_api_key(mocker: MockerFixture) -> None:
    mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", "--local"])

    assert result.exit_code == 0, result.stdout
    assert "API key for /manage: local-dev" in result.stdout.splitlines()


def test_start_runtime_reads_all_environment_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = {
        "SUPERVAIZER_HOST": "127.0.0.2",
        "SUPERVAIZER_PORT": "4321",
        "SUPERVAIZER_ENVIRONMENT": "production",
        "SUPERVAIZER_PERSISTENCE": "yes",
        "SUPERVAIZER_LOG_LEVEL": "warning",
        "SUPERVAIZER_DEBUG": "true",
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)

    assert cli._sync_start_runtime_from_environ() == (
        "127.0.0.2",
        4321,
        "production",
        True,
        "warning",
        True,
    )


def test_explicit_host_overrides_shell_setting(mocker: MockerFixture) -> None:
    context = mocker.Mock()
    context.get_parameter_source.side_effect = lambda name: SimpleNamespace(
        name="COMMANDLINE" if name == "host" else "DEFAULT"
    )

    with patch.dict(os.environ, {"SUPERVAIZER_HOST": "127.0.0.3"}, clear=True):
        cli._apply_start_environment(
            context,
            host="127.0.0.2",
            port=8000,
            environment="dev",
            persist=False,
            log_level="INFO",
            debug=False,
            reload=False,
            public_url=None,
        )
        assert os.environ["SUPERVAIZER_HOST"] == "127.0.0.2"


@pytest.mark.parametrize(
    ("flag", "env_key", "warning"),
    [
        ("--debug", "SUPERVAIZER_DEBUG", "Set debug=True on the Server"),
        ("--reload", "SUPERVAIZER_RELOAD", "The Server does not support auto-reload"),
    ],
)
def test_deprecated_start_flags_override_environment_and_warn(
    mocker: MockerFixture, flag: str, env_key: str, warning: str
) -> None:
    mocker.patch.object(Server, "launch", autospec=True)

    with patch.dict(os.environ, {env_key: "False"}, clear=True):
        result = CliRunner().invoke(cli.app, ["start", "--local", flag])

        assert result.exit_code == 0, result.stdout
        assert os.environ[env_key] == "True"
        assert f"{flag} is deprecated and will be removed" in result.stdout
        assert warning in " ".join(result.stdout.split())


def test_start_uses_default_control_script_when_no_path_is_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    monkeypatch.delenv("SUPERVAIZER_SCRIPT_PATH", raising=False)
    script = tmp_path / "supervaizer_control.py"
    script.write_text(
        "from supervaizer.server import Server\nserver = Server(agents=[])\n"
    )
    launch = mocker.patch.object(Server, "launch")

    result = CliRunner().invoke(cli.app, ["start"])

    assert result.exit_code == 0
    launch.assert_called_once()


def test_start_reports_missing_control_script_and_exits_with_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SUPERVAIZER_SCRIPT_PATH", raising=False)

    result = CliRunner().invoke(cli.app, ["start"])

    assert result.exit_code == 1
    assert "supervaizer_control.py not found" in result.stdout
    assert "supervaizer scaffold" in result.stdout
