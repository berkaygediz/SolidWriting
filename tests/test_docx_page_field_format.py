# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests: PAGE fields with a number-format switch keep the format
through the header/footer band path and the body parser."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    footer_part_xml,
    make_docx,
    rels_xml,
    simple_docx,
)

from solidwriting.formats.docx.document_parser import parse_header_footer_xml
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import IRInlineRun, IRParagraph, WarningSink
from solidwriting.formats.docx.write_docx import write_docx

_FOOT_SECTPR = (
    '<w:p><w:r><w:t>Body</w:t></w:r></w:p>'
    '<w:sectPr><w:footerReference w:type="default" r:id="rId7"/>'
    '<w:pgSz w:w="11906" w:h="16838"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
    "</w:sectPr>"
)


def _footer_runs(instr_xml: str) -> list[str]:
    """Parse a one-paragraph footer through the band path; return run texts."""
    ftr = footer_part_xml(f"<w:p>{instr_xml}</w:p>")
    blocks = parse_header_footer_xml(ftr, "word/footer1.xml", WarningSink())
    para = blocks[0]
    assert isinstance(para, IRParagraph)
    return [inl.text for inl in para.inlines if isinstance(inl, IRInlineRun)]


def _band_docx(footer_inner: str) -> bytes:
    parts = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(_FOOT_SECTPR),
        "word/_rels/document.xml.rels": rels_xml(
            [RelSpec("rId7", REL_TYPES.footer, "footer1.xml")]
        ),
        "word/footer1.xml": footer_part_xml(f"<w:p>{footer_inner}</w:p>"),
    }
    return make_docx(parts)


def _field(instr: str, cached: str) -> str:
    """A complex field (begin/instrText/separate/cached/end) as inline XML."""
    return (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve">{instr}</w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f'<w:r><w:t>{cached}</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    )


def test_band_page_field_keeps_roman_number_format_token() -> None:
    """A complex PAGE \\* ROMAN field in a footer imports as {page:Roman}, not {page}."""
    runs = _footer_runs(_field(r" PAGE \* ROMAN ", "II"))
    assert runs == ["{page:Roman}"]


def test_band_page_field_keeps_alphabetic_number_format_token() -> None:
    """A complex PAGE \\* alphabetic field in a footer imports as {page:alpha}."""
    runs = _footer_runs(_field(r" PAGE \* alphabetic ", "b"))
    assert runs == ["{page:alpha}"]


def test_band_page_fldsimple_keeps_roman_number_format_token() -> None:
    """w:fldSimple PAGE \\* ROMAN in a footer imports as {page:Roman}."""
    runs = _footer_runs(
        '<w:fldSimple w:instr=" PAGE \\* ROMAN "><w:r><w:t>III</w:t></w:r></w:fldSimple>'
    )
    assert runs == ["{page:Roman}"]


def test_band_if_field_with_page_comparison_keeps_cached_runs() -> None:
    """A PAGE keyword appearing as an IF operand is not a page field: the
    cached result runs survive instead of being replaced by a page token."""
    runs = _footer_runs(_field(r' IF PAGE = 2 "even" "odd" ', "odd"))
    assert runs == ["odd"]


def test_body_page_field_with_roman_format_emits_a_format_tagged_token() -> None:
    """A body PAGE \\* ROMAN complex field imports as {page:Roman} (not {page}:Roman)."""
    body = f"<w:p>{_field(r' PAGE \* ROMAN ', 'II')}</w:p>"
    doc = run_import(simple_docx(body)).doc
    para = doc.blocks[0]
    tokens = [r.text for r in para.runs]
    assert tokens == ["{page:Roman}"]
    # The field registry keeps the verbatim instruction.
    assert doc.fields["field0"].instruction == r" PAGE \* ROMAN "


def test_band_page_field_roman_round_trips_through_export() -> None:
    """Footer PAGE \\* ROMAN round trip: export re-emits the ROMAN switch, and the
    re-imported band carries the format-tagged token."""
    source = _band_docx(_field(r" PAGE \* ROMAN ", "II"))
    doc = run_import(source).doc
    exported = write_docx(doc).bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as zf:
        footer_name = next(n for n in zf.namelist() if "footer" in n)
        footer_xml = zf.read(footer_name).decode("utf-8")
    assert r"PAGE \* ROMAN" in footer_xml
    back = run_import(exported).doc
    band_runs = [
        r.text for p in back.section.footer or () for r in p.runs
    ]
    assert band_runs == ["{page:Roman}"]
