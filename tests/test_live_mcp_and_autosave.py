# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for SolidWriting Live GUI MCP and AutoSave engine."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QAbstractButton

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.document_input import load_document_bytes
from solidwriting.integrations.live_ipc import LiveMcpPipeServer, send_live_request
from solidwriting.integrations.mcp_server import McpServer
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import iter_paragraphs, text_of_runs
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.preference_store import preference_store


def _test_endpoint(tmp_path: Path) -> str:
    uid = uuid.uuid4().hex[:10]
    if sys.platform == "win32":
        return rf"\\.\pipe\solidwriting_mcp_test_{uid}"
    return str(tmp_path / f"sw_mcp_{uid}.sock")


def test_live_mcp_pipe_server_roundtrip_and_mcp_server_dispatch(tmp_path: Path) -> None:
    endpoint = _test_endpoint(tmp_path)
    seen: list[tuple[str, dict[str, Any]]] = []

    def handler(action: str, params: dict[str, Any]) -> dict[str, Any]:
        seen.append((action, params))
        if action == "live_status":
            return {"title": "LiveDoc", "dirty": False}
        if action == "live_insert_text":
            return {"inserted": True, "length": len(str(params.get("text") or ""))}
        raise ValueError(f"Unsupported: {action}")

    pipe = LiveMcpPipeServer(handler, endpoint=endpoint)
    assert pipe.start(wait_ready_s=1.0) is True
    try:
        srv = McpServer(live_endpoint=endpoint)
        res = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "live_status", "arguments": {}},
            }
        )
        assert res is not None and res["result"]["isError"] is False
        assert res["result"]["structuredContent"]["title"] == "LiveDoc"

        ins = send_live_request("live_insert_text", {"text": "Hello"}, endpoint=endpoint)
        assert ins == {"inserted": True, "length": 5}
        assert seen == [("live_status", {}), ("live_insert_text", {"text": "Hello"})]
    finally:
        pipe.stop()

    with pytest.raises(RuntimeError):
        send_live_request("live_status", endpoint=endpoint, timeout=0.5)


def test_live_mcp_bridge_editor_actions(tmp_path: Path) -> None:
    doc = DocumentBuilder.create().paragraph("Initial line").build()
    app = mount_editor(doc, ribbon=True)
    endpoint = _test_endpoint(tmp_path)
    try:
        bridge = app.live_mcp_bridge(endpoint=endpoint)
        bridge.set_enabled(True)
        assert bridge.is_running()

        status = bridge.handle_action("live_status", {})
        assert status["dirty"] is False
        assert status["mode"] == "edit"
        assert status["paragraphs"] == 1

        bridge.handle_action("live_insert_text", {"text": " appended", "paragraph_index": 0})
        assert app.is_document_dirty() is True
        read_res = bridge.handle_action("live_read", {})
        assert read_res["paragraphs"][0]["text"] == "Initial line appended"

        rep_res = bridge.handle_action(
            "live_replace_text",
            {"query": "appended", "replacement": "updated", "replace_all": True},
        )
        assert rep_res["replaced"] == 1
        assert "Initial line updated" in app.current_plain_text()

        first_p = next(iter_paragraphs(app.runtime.doc))
        app.set_selection(DocSelection(DocPosition(first_p.id, 0), DocPosition(first_p.id, 7)))
        fmt_res = bridge.handle_action(
            "live_format_selection", {"bold": True, "align": "center"}
        )
        assert fmt_res["formatted"] is True

        style_res = bridge.handle_action("live_apply_style", {"style_name": "Heading 1"})
        assert style_res["applied"] is True
        assert style_res["style_id"] == "Heading1"
        assert next(iter_paragraphs(app.runtime.doc)).style.named_style == "Heading1"

        end_u16 = len(text_of_runs(next(iter_paragraphs(app.runtime.doc)).runs))
        end_pos = DocPosition(first_p.id, end_u16)
        app.set_selection(DocSelection(end_pos, end_pos))
        tbl_res = bridge.handle_action(
            "live_insert_table", {"data": [["ColA", "ColB"], ["1", "2"]]}
        )
        assert tbl_res == {"inserted": True, "rows": 2, "cols": 2}
        assert any(b.kind == "table" for b in app.runtime.doc.blocks)

        out_path = tmp_path / "live_saved.docx"
        bridge.set_allowed_roots([tmp_path])
        save_res = bridge.handle_action("live_save", {"path": str(out_path)})
        assert save_res == {"saved": True, "path": str(out_path.resolve())}
        assert out_path.is_file()
        assert app.is_document_dirty() is False

        loaded = load_document_bytes(out_path.read_bytes(), out_path.name)
        loaded_text = "\n".join(text_of_runs(p.runs) for p in iter_paragraphs(loaded.doc))
        assert "Initial line updated" in loaded_text

        undo_res = bridge.handle_action("live_undo", {"steps": 1})
        assert undo_res["undone"] == 1
        assert not any(b.kind == "table" for b in app.runtime.doc.blocks)
    finally:
        app.destroy()


def test_autosave_debounce_writes_to_save_path_and_qat_toggles(tmp_path: Path) -> None:
    preference_store().set_item("sw-autosave", "off")
    doc = DocumentBuilder.create().paragraph("Seed").build()
    app = mount_editor(doc, ribbon=True)
    target = tmp_path / "autosave_target.docx"
    try:
        app.open_start_screen(page="home")
        qat_btn = app.window.findChild(QAbstractButton, "sw-qat-autosave")
        assert qat_btn is not None
        assert qat_btn.isChecked() is False
        assert app.is_autosave_enabled() is False

        # Enabling AutoSave on an unsaved document must not crash or raise modals.
        qat_btn.click()
        QCoreApplication.processEvents()
        app.close_start_screen()
        assert app.is_autosave_enabled() is True
        assert preference_store().get_item("sw-autosave") == "on"

        assert app._save_bytes_to(target, "docx", in_place=True) is True
        assert app.is_document_dirty() is False
        assert app.document_save_status_text() == "Saved"

        app._autosave_timer.setInterval(30)
        first_p = next(iter_paragraphs(app.runtime.doc))
        pos = DocPosition(first_p.id, 4)
        app.set_selection(DocSelection(pos, pos))
        app.insert_text(" edited")
        assert app.is_document_dirty() is True
        assert app.document_save_status_text() == "Unsaved"

        for _ in range(40):
            QCoreApplication.processEvents()
            if not app.is_document_dirty():
                break
            import time

            time.sleep(0.02)

        assert app.is_document_dirty() is False
        loaded = load_document_bytes(target.read_bytes(), target.name)
        text = "\n".join(text_of_runs(p.runs) for p in iter_paragraphs(loaded.doc))
        assert "Seed edited" in text
    finally:
        preference_store().set_item("sw-autosave", "off")
        app.destroy()
