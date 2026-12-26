# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the MCP JSON-RPC stdio server, Settings UI redesign, and 3.4 canvas watermark."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QPushButton

from solidwriting.cli import main as cli_main
from solidwriting.integrations.mcp_server import MCP_PROTOCOL_VERSION, McpServer, serve_stdio
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.phase3_dialogs import WatermarkConfig
from solidwriting.ui.surface_manager import close_top_surface


def test_mcp_server_stdio_initialize_tools_list_and_calls(tmp_path: Path) -> None:
    srv = McpServer(allowed_roots=[tmp_path])
    init_resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp is not None
    assert init_resp["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    list_resp = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert tool_names == {
        "read_document",
        "inspect_document",
        "document_stats",
        "extract_outline",
        "search_document",
        "convert_document",
        "create_document",
        "diff_documents",
        "preview_document_diff",
        "apply_document_patch",
        "live_status",
        "live_read",
        "live_insert_text",
        "live_replace_text",
        "live_preview_edit",
        "live_apply_edit",
        "live_format_selection",
        "live_apply_style",
        "live_insert_table",
        "live_undo",
        "live_save",
    }

    created_path = tmp_path / "mcp_created.docx"
    create_resp = srv.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "create_document",
                "arguments": {
                    "target_path": str(created_path),
                    "title": "MCP Title",
                    "paragraphs": ["First MCP body line", "SearchTarget here"],
                },
            },
        }
    )
    assert create_resp is not None and create_resp["result"]["isError"] is False
    assert created_path.is_file()

    read_resp = srv.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "read_document", "arguments": {"path": str(created_path)}},
        }
    )
    assert read_resp is not None
    assert "SearchTarget here" in read_resp["result"]["structuredContent"]["text"]

    search_resp = srv.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "search_document",
                "arguments": {"path": str(created_path), "query": "SearchTarget"},
            },
        }
    )
    assert search_resp is not None
    assert search_resp["result"]["structuredContent"]["count"] == 1

    # Extract outline on heading document
    from solidwriting.formats.docx.write_docx import write_docx as _write_docx

    h_doc = Document(
        section=SectionProps(816.0, 1056.0, PageMargins(72.0, 72.0, 72.0, 72.0)),
        blocks=(
            Paragraph(
                id="h1",
                revision=0,
                runs=(
                    Run("Overview", CharStyle("Calibri", 16.0, True, False, False, False, "#111")),
                ),
                style=ParaStyle("left", 1.15, 0.0, 4.0, 0.0, 0.0, named_style="Heading 1"),
            ),
            Paragraph(
                id="b1",
                revision=0,
                runs=(Run("Body", CharStyle("Calibri", 14.0, False, False, False, False, "#111")),),
                style=ParaStyle("left", 1.15, 0.0, 2.0, 0.0, 0.0),
            ),
        ),
    )
    res = _write_docx(h_doc)
    h_path = tmp_path / "headings.docx"
    h_path.write_bytes(res.bytes)
    outline_resp = srv.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "extract_outline", "arguments": {"path": str(h_path)}},
        }
    )
    assert outline_resp is not None
    assert outline_resp["result"]["structuredContent"]["headings"][0]["text"] == "Overview"

    # Stdio line loop + inspect + stats + convert
    odt_path = tmp_path / "mcp_created.odt"
    stdio_in = io.StringIO(
        "\n".join(
            json.dumps(frame)
            for frame in (
                {"jsonrpc": "2.0", "id": 10, "method": "ping"},
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {"name": "document_stats", "arguments": {"path": str(created_path)}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 12,
                    "method": "tools/call",
                    "params": {
                        "name": "convert_document",
                        "arguments": {
                            "source_path": str(created_path),
                            "target_path": str(odt_path),
                        },
                    },
                },
            )
        )
        + "\n"
    )
    stdio_out = io.StringIO()
    assert serve_stdio(stdin=stdio_in, stdout=stdio_out, roots=[tmp_path]) == 0
    lines = [json.loads(line) for line in stdio_out.getvalue().splitlines() if line.strip()]
    assert len(lines) == 3
    assert lines[1]["result"]["structuredContent"]["paragraphs"] >= 2
    assert odt_path.is_file()


def test_cli_mcp_subcommand_routes_cleanly(
    tmp_path: Path, monkeypatch: Any
) -> None:
    from solidwriting.ui import preference_store as pref_module
    from solidwriting.ui.preference_store import (
        MemoryPreferenceStore,
        preference_store,
        set_preference_store,
    )

    previous = preference_store()
    set_preference_store(MemoryPreferenceStore())
    preference_store().set_item("sw-mcp-enabled", "on")
    monkeypatch.setattr(pref_module, "preference_directory", lambda: tmp_path / "config")
    called: list[dict[str, Any]] = []
    monkeypatch.setattr(
        "solidwriting.integrations.mcp_server.serve_stdio",
        lambda **kwargs: called.append(kwargs) or 0,
    )
    try:
        assert cli_main(["mcp", "--root", str(tmp_path)]) == 0
        assert called and called[0]["roots"] == [tmp_path.resolve()]
    finally:
        set_preference_store(previous)


def test_settings_redesign_has_meshranium_and_cli_mcp_panels(build: Any) -> None:
    editor = build(ribbon=True)
    editor._ribbon_ctl.open_settings()
    handle = editor._ribbon_ctl._settings_dlg
    assert handle is not None
    try:
        titles = [btn.text() for btn in handle.window._nav_buttons]
        assert "Meshranium" in titles
        assert "CLI & MCP" in titles
        # Repetitive intro labels were removed for clean layout.
        assert handle.window.findChildren(QLabel, "sw-set-intro") == []

        handle.window._select_group(titles.index("CLI & MCP"))
        assert handle.row("sw-mcp-enabled") is not None
        snippet = handle.window.findChild(QPlainTextEdit, "sw-mcp-config-snippet")
        assert snippet is not None and '"solidwriting.cli"' in snippet.toPlainText()
        copy_btn = handle.window.findChild(QPushButton, "sw-mcp-copy-btn")
        assert copy_btn is not None
    finally:
        handle.close()
        close_top_surface()


def test_canvas_watermark_paints_onto_page_bitmap_and_undoes_cleanly(build: Any) -> None:
    editor = build(doc=doc_of(""))
    editor.show_window(900, 700)
    editor.view.layer.flush()
    page0 = editor.view.surfaces[0]
    assert page0.image is not None
    before_bytes = bytes(page0.image.constBits())

    editor.set_watermark(WatermarkConfig(text="DRAFT", color="#888888", opacity=1.0))
    assert editor.view.layer._watermark is not None
    editor.view.layer.flush()
    after_bytes = bytes(page0.image.constBits())
    assert after_bytes != before_bytes

    editor.runtime.undo()
    assert editor.view.layer._watermark is None
    editor.view.layer.flush()
    undone_bytes = bytes(page0.image.constBits())
    assert undone_bytes == before_bytes
