# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip tests for footnotePr / endnotePr capture as verbatim subtrees.

A DOCX source can declare ``<w:footnotePr>`` (note-number format, start,
restart, position) or ``<w:endnotePr>`` inside any sectPr, inline or at the
body level, without them ever being decoded. SolidWriting now keeps the
pair verbatim through import and re-emits them in the exported section
properties at the schema position CT_SectPr requires.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_NOTE_PR = (
    '<w:footnotePr><w:numFmt w:val="lowerRoman"/><w:numStart w:val="3"/>'
    "</w:footnotePr>"
    '<w:endnotePr><w:numFmt w:val="decimal"/><w:numStart w:val="9"/>'
    "</w:endnotePr>"
)


def docx_with_note_props(inline: bool) -> bytes:
    parts = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": (
            document_xml(
                "<w:p><w:pPr><w:sectPr>"
                + _NOTE_PR
                + '<w:type w:val="continuous"/>'
                + '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr>'
                "</w:p>"
                '<w:p><w:r><w:t>body</w:t></w:r></w:p>'
            )
            if inline
            else document_xml(
                "<w:p><w:r><w:t>body</w:t></w:r></w:p>"
                + "<w:sectPr>"
                + _NOTE_PR
                + '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
            )
        ),
    }
    return make_docx(parts)


def _body_xml(out: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def test_body_level_note_props_survive_the_roundtrip() -> None:
    doc = run_import(docx_with_note_props(inline=False)).doc
    assert doc.section.footnote_pr_xml is not None
    assert doc.section.endnote_pr_xml is not None
    assert 'w:val="lowerRoman"' in doc.section.footnote_pr_xml
    assert 'w:val="decimal"' in doc.section.endnote_pr_xml
    out = write_docx(doc)
    xml = _body_xml(out.bytes)
    assert '<w:numFmt w:val="lowerRoman">' in xml
    assert '<w:numStart w:val="3">' in xml
    assert '<w:numFmt w:val="decimal">' in xml
    assert '<w:numStart w:val="9">' in xml


def test_inline_section_note_props_survive_the_roundtrip() -> None:
    doc = run_import(docx_with_note_props(inline=True)).doc
    patches = [
        block.style.section_break
        for block in doc.blocks
        if getattr(block.style, "section_break", None) is not None
    ]
    assert len(patches) == 1
    patch = patches[0]
    assert patch is not None
    assert patch.props.footnote_pr_xml is not None
    assert patch.props.endnote_pr_xml is not None
    out = write_docx(doc)
    xml = _body_xml(out.bytes)
    assert '<w:numFmt w:val="lowerRoman">' in xml
    assert '<w:numFmt w:val="decimal">' in xml


def test_absent_note_props_emit_nothing() -> None:
    parts = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(
            "<w:p><w:r><w:t>body</w:t></w:r></w:p>"
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
        ),
    }
    doc = run_import(make_docx(parts)).doc
    assert doc.section.footnote_pr_xml is None
    assert doc.section.endnote_pr_xml is None
    out = write_docx(doc)
    xml = _body_xml(out.bytes)
    assert "footnotePr" not in xml
    assert "endnotePr" not in xml
