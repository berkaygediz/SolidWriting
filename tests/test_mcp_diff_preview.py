# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Phase 3B MCP and live editor dry-run diff preview and suggestions."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.integrations.mcp_server import McpServer
from solidwriting.model.text import iter_paragraphs, text_of_runs
from solidwriting.ui.live_mcp_bridge import LiveMcpQtBridge


def _call(server: McpServer, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    reply = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert reply is not None
    assert reply["result"]["isError"] is False, reply
    return dict(reply["result"]["structuredContent"])


def test_mcp_preview_document_diff_is_dry_run_and_apply_supports_suggestions(
    tmp_path: Path,
) -> None:
    b = DocumentBuilder.create()
    b.paragraph("Sözleşme taslağı 2025")
    b.paragraph("İkinci madde sabit kalır.")
    doc_path = tmp_path / "contract.docx"
    original_bytes = run_export(b.build(), "docx").bytes
    doc_path.write_bytes(original_bytes)

    server = McpServer(allowed_roots=(tmp_path,))
    edits = [
        {"action": "replace", "query": "2025", "replacement": "2026"},
        {"action": "insert_paragraph", "text": "Yeni üçüncü madde."},
    ]

    preview = _call(server, "preview_document_diff", {"path": str(doc_path), "edits": edits})
    assert preview["dry_run"] is True
    assert preview["applied_edits"] == 2
    assert preview["diff"]["identical"] is False
    assert preview["diff"]["summary"]["inserted_blocks"] == 1
    assert preview["diff"]["summary"]["modified_blocks"] == 1
    # Dry-run must never modify the file on disk.
    assert doc_path.read_bytes() == original_bytes

    out_tracked = tmp_path / "contract_reviewed.docx"
    applied = _call(
        server,
        "apply_document_patch",
        {
            "path": str(doc_path),
            "target_path": str(out_tracked),
            "edits": edits,
            "as_suggestions": True,
            "author": "Document Reviewer",
        },
    )
    assert applied["written"] is True
    assert applied["as_suggestions"] is True
    loaded = run_import(out_tracked.read_bytes()).doc
    assert loaded.revisions is not None
    assert any(r.author == "Document Reviewer" for r in loaded.revisions.values())
    assert any(r.kind == "ins" for r in loaded.revisions.values())
    assert any(r.kind == "del" for r in loaded.revisions.values())

    # Compare original vs reviewed via MCP diff_documents tool.
    compared = _call(
        server,
        "diff_documents",
        {"base_path": str(doc_path), "revised_path": str(out_tracked)},
    )
    assert compared["diff"]["identical"] is False


def test_live_mcp_bridge_preview_and_apply_edit_as_suggestions(qapp: Any) -> None:
    b = DocumentBuilder.create()
    b.paragraph("Eski başlık")
    b.paragraph("Değişmeyen paragraf")
    initial_doc = b.build()

    class _FakeRuntime:
        def __init__(self, doc: Any) -> None:
            self.doc = doc
            self.mode = "edit"
            self.review: Any = None

    class _FakeEditor:
        def __init__(self, doc: Any) -> None:
            self.runtime = _FakeRuntime(doc)
            self.review_refreshed = False
            self.review_opened = False

        def replace_document(self, new_doc: Any) -> None:
            self.runtime.doc = new_doc

        def refresh_review(self) -> None:
            self.review_refreshed = True

        def set_review_open(self, opened: bool) -> None:
            self.review_opened = opened

    editor = _FakeEditor(initial_doc)
    bridge = LiveMcpQtBridge(editor)  # type: ignore[arg-type]

    edits = [{"action": "replace", "query": "Eski", "replacement": "Yeni"}]
    preview = bridge.handle_action("live_preview_edit", {"edits": edits})
    assert preview["dry_run"] is True
    assert preview["diff"]["identical"] is False
    # Active editor document must remain untouched during preview.
    assert [text_of_runs(p.runs) for p in iter_paragraphs(editor.runtime.doc)][0] == "Eski başlık"

    applied = bridge.handle_action(
        "live_apply_edit",
        {"edits": edits, "as_suggestions": True, "author": "AI Editor"},
    )
    assert applied["applied"] is True
    assert applied["as_suggestions"] is True
    assert editor.review_refreshed is True
    assert editor.review_opened is True
    assert editor.runtime.review is not None
    assert len(editor.runtime.review.suggestions) >= 1
    assert editor.runtime.doc.revisions is not None
    assert any(r.author == "AI Editor" for r in editor.runtime.doc.revisions.values())

    # live_replace_text preview flag routes to dry-run without touching the editor.
    rep_preview = bridge.handle_action(
        "live_replace_text",
        {"query": "Değişmeyen", "replacement": "Güncel", "preview": True},
    )
    assert rep_preview["dry_run"] is True
    assert rep_preview["diff"]["identical"] is False
