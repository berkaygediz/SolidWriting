# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Note bodies re-emit the automatic-number placeholder."""

# ruff: noqa: E501 - verbatim XML fixture literals; one attribute per line.

from __future__ import annotations

import io
import re
import zipfile

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def _document(rels: str, notes_part: tuple[str, str]) -> bytes:
    notes_name, notes_xml = notes_part
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                '<w:p><w:r><w:t>see</w:t></w:r>'
                '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>'
                '<w:footnoteReference w:id="2"/></w:r></w:p>'
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rN", type=REL_TYPES.footnotes, target=notes_name)]
            ),
            f"word/{notes_name}": notes_xml,
        }
    )


def _footnotes() -> str:
    return """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
  <w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>
  <w:footnote w:id="2">\
<w:p><w:r><w:footnoteRef/></w:r><w:r><w:t xml:space="preserve"> the note text</w:t></w:r></w:p></w:footnote>
</w:footnotes>"""


def test_footnote_body_reemits_footnote_ref() -> None:
    doc = run_import(_document("footnotes.xml", ("footnotes.xml", _footnotes()))).doc
    exported = write_docx(doc).bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        parts = archive.namelist()
        assert "word/footnotes.xml" in parts
        notes = archive.read("word/footnotes.xml").decode("utf-8")
    body = re.search(
        r'<w:footnote w:id="2".*?</w:footnote>', notes, re.S
    )
    assert body is not None
    assert body.group(0).count("<w:footnoteRef/>") == 1
    # marker must land inside the body paragraph, before its text run
    marker_at = body.group(0).index("<w:footnoteRef/>")
    text_at = body.group(0).index("the note text")
    assert marker_at < text_at


def test_endnote_body_reemits_endnote_ref() -> None:
    endnotes = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:endnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:endnote>
  <w:endnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:endnote>
  <w:endnote w:id="9">\
<w:p><w:r><w:endnoteRef/></w:r><w:r><w:t xml:space="preserve"> the end text</w:t></w:r></w:p></w:endnote>
</w:endnotes>"""
    doc_xml = document_xml(
        '<w:p><w:r><w:t>see</w:t></w:r>'
        '<w:r><w:rPr><w:rStyle w:val="EndnoteReference"/></w:rPr>'
        '<w:endnoteReference w:id="9"/></w:r></w:p>'
    )
    source = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": doc_xml,
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rN", type=REL_TYPES.endnotes, target="endnotes.xml")]
            ),
            "word/endnotes.xml": endnotes,
        }
    )
    doc = run_import(source).doc
    exported = write_docx(doc).bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        assert "word/endnotes.xml" in archive.namelist()
        notes = archive.read("word/endnotes.xml").decode("utf-8")
    body = re.search(r"<w:endnote w:id=\"9\".*?</w:endnote>", notes, re.S)
    assert body is not None
    assert body.group(0).count("<w:endnoteRef/>") == 1
    marker_at = body.group(0).index("<w:endnoteRef/>")
    text_at = body.group(0).index("the end text")
    assert marker_at < text_at
