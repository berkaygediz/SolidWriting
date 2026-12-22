# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Faz A format libraries (RTF, Markdown, HTML, offcrypto, ODT/OTT/FODT)."""

from __future__ import annotations

import io
import zipfile

from unified_libs.ooxml_crypto import is_encrypted_ooxml

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.html import export_html, run_html_import
from solidwriting.formats.markdown import export_markdown, run_markdown_import
from solidwriting.formats.odt import is_odt_package
from solidwriting.formats.rtf import export_rtf, is_rtf_document, run_rtf_import
from solidwriting.model.document import Paragraph, TableBlock


def test_v3_rtf_roundtrip_preserves_text_and_formatting():
    b = DocumentBuilder.create()
    b.paragraph("RTF Heading", style={"bold": True, "font_size_px": 20.0})
    b.paragraph("Normal body with Türkçe characters: ğüşıöç.")
    doc = b.build()

    raw = export_rtf(doc)
    assert is_rtf_document(raw)
    reimported = run_rtf_import(raw)
    assert len(reimported.blocks) >= 2
    p0 = reimported.blocks[0]
    p1 = reimported.blocks[1]
    assert isinstance(p0, Paragraph) and isinstance(p1, Paragraph)
    assert "RTF Heading" in "".join(r.text for r in p0.runs)
    assert any(r.style.bold for r in p0.runs)
    assert "ğüşıöç" in "".join(r.text for r in p1.runs)


def test_v3_markdown_roundtrip_headings_inline_and_table():
    md = (
        b"# Project Spec\n\n"
        b"Paragraph with **bold**, *italic*, ~~strike~~, and [link](https://example.com).\n\n"
        b"| Col A | Col B |\n| --- | --- |\n| 1 | 2 |\n"
    )
    doc = run_markdown_import(md)
    assert any(isinstance(b, TableBlock) for b in doc.blocks)
    exported = export_markdown(doc).decode("utf-8")
    assert "**bold**" in exported
    assert "*italic*" in exported
    assert "| Col A | Col B |" in exported


def test_v3_html_roundtrip_preserves_paragraphs_and_tables():
    b = DocumentBuilder.create()
    b.paragraph("HTML Title", style={"bold": True})
    b.table([["Key", "Val"], ["A", "1"]])
    raw = export_html(b.build(), title="Test")
    assert b"<strong>HTML Title</strong>" in raw
    assert b"<table>" in raw
    reimported = run_html_import(raw)
    assert len(reimported.blocks) >= 1


def test_v3_odt_detects_ott_and_fodt_and_offcrypto_rejects_plain_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "application/vnd.oasis.opendocument.text-template")
    assert is_odt_package(buf.getvalue()) is True

    fodt = (
        b'<?xml version="1.0"?>'
        b'<office:document office:mimetype="application/vnd.oasis.opendocument.text"/>'
    )
    assert is_odt_package(fodt) is True
    assert is_encrypted_ooxml(buf.getvalue()) is False
