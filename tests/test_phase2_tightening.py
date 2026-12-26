# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for ODT encryption, hyphenation dialog, and PDF typography."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from unified_libs.ooxml_crypto import is_encrypted_odt, is_encrypted_ooxml

from solidwriting.cli import main as cli_main
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.pdf.font_resolver import register_builtin_fonts, resolve_font
from solidwriting.formats.pdf.measure_context import PdfMeasureContext, word_advance
from solidwriting.integrations.mcp_server import McpServer
from solidwriting.model.text import iter_paragraphs, text_of_runs


def _plain_text(doc: Any) -> str:
    return "\n".join(text_of_runs(p.runs) for p in iter_paragraphs(doc))


def test_cli_encrypt_password_writes_protected_docx_and_odt(tmp_path: Path) -> None:
    src = tmp_path / "source.md"
    src.write_text("Parolalı belge kayıt testi\n", encoding="utf-8")

    out_docx = tmp_path / "protected.docx"
    out_odt = tmp_path / "protected.odt"
    assert cli_main(["convert", str(src), str(out_docx), "--encrypt-password", "DocxKey!1"]) == 0
    assert cli_main(["convert", str(src), str(out_odt), "--encrypt-password", "OdtKey!2"]) == 0

    assert is_encrypted_ooxml(out_docx.read_bytes()) is True
    assert is_encrypted_odt(out_odt.read_bytes()) is True

    doc1 = load_document_bytes(out_docx.read_bytes(), out_docx.name, password="DocxKey!1").doc
    doc2 = load_document_bytes(out_odt.read_bytes(), out_odt.name, password="OdtKey!2").doc
    assert "Parolalı belge kayıt testi" in _plain_text(doc1)
    assert "Parolalı belge kayıt testi" in _plain_text(doc2)


def test_mcp_reads_and_converts_encrypted_documents_with_password(tmp_path: Path) -> None:
    b = DocumentBuilder.create()
    b.paragraph("MCP şifreli belge içeriği")
    plain = run_export(b.build(), "docx").bytes
    src = tmp_path / "plain.docx"
    src.write_bytes(plain)
    enc = tmp_path / "enc.odt"

    server = McpServer(allowed_roots=(tmp_path,))
    conv_reply = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "convert_document",
                "arguments": {
                    "source_path": str(src),
                    "target_path": str(enc),
                    "encrypt_password": "McpSecret!",
                },
            },
        }
    )
    assert conv_reply is not None and conv_reply["result"]["isError"] is False
    assert conv_reply["result"]["structuredContent"]["converted"] is True
    assert is_encrypted_odt(enc.read_bytes()) is True

    read_reply = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "read_document",
                "arguments": {"path": str(enc), "password": "McpSecret!"},
            },
        }
    )
    assert read_reply is not None and read_reply["result"]["isError"] is False
    assert "MCP şifreli belge içeriği" in read_reply["result"]["structuredContent"]["text"]


def test_hyphenation_dialog_applies_settings_to_callback(qapp: Any) -> None:
    from solidwriting.ui.hyphenation_dialog import HyphenationDialogOptions, show_hyphenation_dialog

    captured: list[tuple[bool, bool, float | None, int | None]] = []
    handle = show_hyphenation_dialog(
        HyphenationDialogOptions(
            auto_hyphenation=False,
            do_not_hyphenate_caps=False,
            hyphenation_zone_px=None,
            consecutive_hyphen_limit=None,
            on_apply=lambda a, c, z, lim: captured.append((a, c, z, lim)),
        )
    )
    try:
        handle.auto_check.setChecked(True)
        handle.skip_caps_check.setChecked(True)
        handle.zone_spin.setValue(18.0)
        handle.limit_spin.setValue(2)
        from PySide6.QtWidgets import QPushButton

        for btn in handle.shell.dialog.findChildren(QPushButton):
            if btn.text() == "Apply":
                btn.click()
                break
    finally:
        handle.shell.close()

    assert len(captured) == 1
    auto, skip_caps, zone_px, limit = captured[0]
    assert auto is True
    assert skip_caps is True
    assert zone_px == 24.0
    assert limit == 2


def test_pdf_measure_context_and_kerning_advance_with_symbol_font() -> None:
    register_builtin_fonts()
    ctx = PdfMeasureContext()
    ctx.font = "16px Symbol"
    m = ctx.measure_text("\uf061\uf062")
    assert m.width > 0.0

    arimo = resolve_font("Arimo", False, False).font
    w_no_kern = word_advance(arimo, "AVATAR", 16.0, kerning_min_px=None)
    w_kern = word_advance(arimo, "AVATAR", 16.0, kerning_min_px=12.0)
    assert w_no_kern > 0.0 and w_kern > 0.0


def test_main_window_apply_hyphenation_and_save_protected(tmp_path: Path) -> None:
    from solidwriting.ui.main_window import EditorApp

    b = DocumentBuilder.create()
    b.paragraph("Korumalı belge arayüz testi")
    doc = b.build()

    class _FakeApp:
        apply_hyphenation_settings = EditorApp.apply_hyphenation_settings
        save_protected_document = EditorApp.save_protected_document

        def __init__(self) -> None:
            self.runtime = type("RT", (), {"doc": doc})()
            self.statuses: list[str] = []

        def replace_document(self, new_doc: Any) -> None:
            self.runtime.doc = new_doc

        def _collect_export_images(self) -> dict[str, bytes]:
            return {}

        def flash_status(self, message: str, ms: int = 0) -> None:
            self.statuses.append(message)

    app = _FakeApp()
    app.apply_hyphenation_settings(
        auto_hyphenation=True,
        do_not_hyphenate_caps=True,
        hyphenation_zone_px=24.0,
        consecutive_hyphen_limit=2,
    )
    assert app.runtime.doc.auto_hyphenation is True
    assert app.runtime.doc.do_not_hyphenate_caps is True
    assert app.runtime.doc.hyphenation_zone_px == 24.0
    assert app.runtime.doc.consecutive_hyphen_limit == 2

    out = tmp_path / "ui_protected.odt"
    assert app.save_protected_document(out, "UiPass-77!") is True
    assert is_encrypted_odt(out.read_bytes()) is True
    loaded = load_document_bytes(out.read_bytes(), out.name, password="UiPass-77!").doc
    assert "Korumalı belge arayüz testi" in _plain_text(loaded)
    assert replace(loaded, auto_hyphenation=True).auto_hyphenation is True
