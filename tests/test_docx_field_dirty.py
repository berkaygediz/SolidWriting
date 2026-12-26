# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``w:dirty`` - the stale-result flag on a field's BEGIN marker (ECMA-376 §17.14.1).

A field whose cached result is out of date is written with ``w:dirty="true"`` on its ``begin``
``w:fldChar``; OOXML refreshes such a field as soon as the document is opened. Computing a new
result clears the flag.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import replace

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    ParaStyle,
    SectionProps,
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

# A built-in DATE field and a custom one; only the begin marker differs per case.
_BUILTIN = (
    '<w:p><w:r><w:fldChar w:fldCharType="begin"{dirty}/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> DATE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    "<w:r><w:t>1/1/2026</w:t></w:r>"
    '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    "<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/>"
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
)
_CUSTOM = (
    '<w:p><w:r><w:fldChar w:fldCharType="begin"{dirty}/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> MYCHART "sales-2026" </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
    "<w:r><w:t>RESULT</w:t></w:r>"
    '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    "<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/>"
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
)

_BEGIN_DIRTY = re.compile(r'<w:fldChar[^>]*\bw:dirty="true"')


def rt(template: str, *, dirty: str | None) -> tuple[str, Document]:
    """Import a hand-written field body and export it again: (xml, doc)."""
    marker = "" if dirty is None else f' w:dirty="{dirty}"'
    document_part = document_xml(template.format(dirty=marker))
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_part}
    result = run_import(make_docx(parts))
    assert result.doc is not None
    out = write_docx(result.doc).bytes
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return xml, result.doc


def only_field(document: Document):
    fields = document.fields or {}
    assert len(fields) == 1, f"expected one field, got {len(fields)}"
    return next(iter(fields.values()))


# ---------------------------------------------------------------------------
# Reading the flag


def test_the_begin_markers_dirty_flag_lands_on_the_builtin_field():
    """w:dirty="true" on a built-in field's begin marker is read as dirty"""
    _, document = rt(_BUILTIN, dirty="true")
    assert only_field(document).dirty is True


def test_an_absent_flag_reads_as_a_clean_field():
    """a file that never states w:dirty leaves the field clean, not dirty"""
    _, document = rt(_BUILTIN, dirty=None)
    assert only_field(document).dirty is False


def test_an_explicit_off_flag_reads_as_a_clean_field():
    """ST_OnOff: w:dirty="0" is a stated, clean field"""
    _, document = rt(_BUILTIN, dirty="0")
    assert only_field(document).dirty is False


# ---------------------------------------------------------------------------
# Writing it back


def test_the_flag_survives_the_round_trip_on_the_begin_marker_only():
    """one w:dirty comes back, and it sits on the begin marker alone"""
    xml, _ = rt(_BUILTIN, dirty="true")
    assert xml.count('w:dirty="true"') == 1, "w:dirty was dropped on export"
    match = _BEGIN_DIRTY.search(xml)
    assert match is not None, f"the flag is not on a begin marker: {xml}"
    # the matched tag itself must be the begin marker, not separate/end
    assert 'w:fldCharType="begin"' in match.group(0), match.group(0)


def test_a_custom_field_keeps_the_flag_too():
    """custom fields carry w:dirty through the block-level region writer"""
    xml, document = rt(_CUSTOM, dirty="true")
    assert only_field(document).dirty is True
    assert xml.count('w:dirty="true"') == 1


def test_export_says_nothing_when_the_file_said_nothing():
    """a clean field never gains a w:dirty attribute"""
    xml, _ = rt(_BUILTIN, dirty=None)
    assert "w:dirty" not in xml


def test_recomputing_a_field_clears_the_flag():
    """a field whose result the editor computes exports as clean"""
    _, document = rt(_BUILTIN, dirty="true")
    defn = only_field(document)
    rebuilt = {
        k: (replace(v, dirty=False) if v.id == defn.id else v)
        for k, v in (document.fields or {}).items()
    }
    out = write_docx(replace(document, fields=rebuilt)).bytes
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "w:dirty" not in xml
