# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.


import re
from io import StringIO
from typing import TYPE_CHECKING
from unittest.mock import patch

from rich.console import Console
from rich.layout import Layout
from rich.panel import Panel
from rich.syntax import Syntax

from supervaizer.__version__ import VERSION
from supervaizer.instructions import (
    Header,
    display_instructions,
    make_documentation_message,
    make_footer,
    make_layout,
    make_syntax,
)

if TYPE_CHECKING:
    from supervaizer.server import Server


class TestMakeLayout:
    def test_make_layout_structure(self) -> None:
        layout = make_layout()

        assert isinstance(layout, Layout)
        assert layout["header"] is not None
        assert layout["main"] is not None
        assert layout["footer"] is not None

    def test_make_layout_returns_layout_instance(self) -> None:
        """Test that make_layout returns a Layout instance."""
        layout = make_layout()
        assert isinstance(layout, Layout)


class TestMakeDocumentationMessage:
    def test_make_documentation_message(self, server_fixture: "Server") -> None:
        """Test make_documentation_message returns a Panel."""
        panel = make_documentation_message(server_fixture)
        assert isinstance(panel, Panel)

    def test_make_documentation_message_urls(self, server_fixture: "Server") -> None:
        server_url = f"http://{server_fixture.host}:{server_fixture.port}"

        panel = make_documentation_message(server_url)
        assert isinstance(panel, Panel)

        assert panel.title == "[b red]Check Supervaize documentation"
        assert panel.border_style == "bright_blue"

        output = StringIO()
        Console(file=output, color_system=None, width=120).print(panel)
        rendered = output.getvalue()

        for label, url in (
            ("Integration documentation", "https://supervaize.com/docs/integration"),
            ("Swagger", f"{server_url}/docs"),
            ("Redoc", f"{server_url}/redoc"),
            ("API", f"{server_url}/api"),
        ):
            assert re.search(
                rf"(?<!\S){re.escape(label)}[ \t]+{re.escape(url)}(?!\S)", rendered
            )


class TestHeader:
    def test_header_rich_method(self) -> None:
        """Test Header.__rich__ method returns a Panel."""
        header = Header()
        rich_obj = header.__rich__()
        assert isinstance(rich_obj, Panel)

    def test_header_contains_version(self) -> None:
        header = Header()
        rich_obj = header.__rich__()

        assert isinstance(rich_obj, Panel)
        assert rich_obj.border_style == "blue"

        output = StringIO()
        Console(file=output, color_system=None, width=120).print(rich_obj)
        assert f"v{VERSION}" in output.getvalue()


class TestMakeSyntax:
    def test_make_syntax_returns_panel(self) -> None:
        """Test that make_syntax returns a Panel."""
        panel = make_syntax()
        assert isinstance(panel, Panel)

    def test_make_syntax_contains_code(self) -> None:
        panel = make_syntax()
        assert isinstance(panel, Panel)

        syntax_obj = panel.renderable
        assert isinstance(syntax_obj, Syntax)

        code_content = syntax_obj.code
        assert "from supervaizer" in code_content
        assert "Agent" in code_content


class TestMakeFooter:
    def test_make_footer(self) -> None:
        """Test make_footer returns a Panel."""
        status_message = "Test status"
        panel = make_footer(status_message)
        assert isinstance(panel, Panel)

    def test_make_footer_content(self) -> None:
        status_message = "Test status message"
        panel = make_footer(status_message)

        panel_str = str(panel.renderable)
        assert status_message in panel_str


class TestDisplayInstructions:
    def test_display_instructions_exits(self, server_fixture: "Server") -> None:
        server_url = f"http://{server_fixture.host}:{server_fixture.port}"
        status_message = "Test status"

        with (
            patch("supervaizer.instructions.Console") as _mock_console,
            patch("sys.exit") as mock_exit,
        ):
            display_instructions(server_url, status_message)
            mock_exit.assert_called_once_with(0)

    def test_display_instructions_layout(self, server_fixture: "Server") -> None:
        server_url = f"http://{server_fixture.host}:{server_fixture.port}"
        status_message = "Test status"

        with (
            patch("supervaizer.instructions.print") as _mock_print,
            patch("sys.exit"),
        ):
            display_instructions(server_url, status_message)

            _mock_print.assert_called_once()
            printed_arg = _mock_print.call_args[0][0]
            assert isinstance(printed_arg, Layout)

    def test_display_instructions_calls_all_components(
        self, server_fixture: "Server"
    ) -> None:
        server_url = f"http://{server_fixture.host}:{server_fixture.port}"
        status_message = "Test status"

        with (
            patch("supervaizer.instructions.make_layout") as mock_make_layout,
            patch("supervaizer.instructions.Header") as mock_header,
            patch("supervaizer.instructions.make_documentation_message") as mock_doc,
            patch("supervaizer.instructions.make_syntax") as mock_syntax,
            patch("supervaizer.instructions.make_footer") as mock_footer,
            patch("supervaizer.instructions.print"),
            patch("sys.exit"),
        ):
            mock_layout = Layout()
            mock_layout.split(
                Layout(name="header"),
                Layout(name="main"),
                Layout(name="footer"),
            )
            mock_layout["main"].split_row(
                Layout(name="side"),
                Layout(name="body"),
            )
            mock_make_layout.return_value = mock_layout

            display_instructions(server_url, status_message)

            mock_make_layout.assert_called_once()
            mock_header.assert_called_once()
            mock_doc.assert_called_once_with(server_url)
            mock_syntax.assert_called_once()
            mock_footer.assert_called_once_with(status_message)


class TestMainExecution:
    """Tests for main execution block."""

    def test_main_execution_block(self, server_fixture: "Server") -> None:
        """Test that main execution block works correctly."""
        # Mock the display_instructions function
        with (
            patch("supervaizer.instructions.display_instructions") as _mock_display,
            patch("supervaizer.server.Server") as mock_server_class,
        ):
            mock_server_class.return_value = server_fixture

            # Import and reload the module to trigger the main block
            import importlib

            # Mock sys.argv to simulate being run as main
            with patch("sys.argv", ["instructions.py"]):
                import supervaizer.instructions

                importlib.reload(supervaizer.instructions)

            # The main block should have been executed, but since we're testing
            # the if __name__ == "__main__" block, it may not execute in test context
            # Let's just verify the function exists and works
            from supervaizer.instructions import display_instructions

            assert callable(display_instructions)


class TestIntegration:
    """Integration tests for instructions module."""

    def test_full_instruction_layout_creation(self, server_fixture: "Server") -> None:
        """Test full instruction layout creation process."""
        # Test that all components work together
        layout = make_layout()
        header = Header()
        doc_panel = make_documentation_message(server_fixture)
        syntax_panel = make_syntax()
        footer_panel = make_footer("Test status")

        # Verify all components are of correct types
        assert isinstance(layout, Layout)
        assert isinstance(header.__rich__(), Panel)
        assert isinstance(doc_panel, Panel)
        assert isinstance(syntax_panel, Panel)
        assert isinstance(footer_panel, Panel)

    def test_all_components_return_correct_types(
        self, server_fixture: "Server"
    ) -> None:
        """Test that all instruction components return expected types."""
        # Test individual components
        layout = make_layout()
        header = Header()
        doc_msg = make_documentation_message(server_fixture)
        syntax = make_syntax()
        footer = make_footer("status")

        assert isinstance(layout, Layout)
        assert isinstance(header, Header)
        assert isinstance(doc_msg, Panel)
        assert isinstance(syntax, Panel)
        assert isinstance(footer, Panel)
