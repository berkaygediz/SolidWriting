# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Text direction, for a CELL (``w:tcPr/w:textDirection``) and for a SECTION
(``w:sectPr/w:textDirection``, ECMA-376 Part 1 §17.6.20).

OOXML's default text direction is horizontal and is written as NOTHING at all; the five
vertical spellings are the ones a file normally carries. That default is a trap for
round-tripping: a file may state ``<w:textDirection w:val="lrTb"/>`` OUTRIGHT, which is not
the same document as one that leaves the element out - it opted out of a right-to-left layout
on purpose.
"""

from __future__ import annotations

import io
import itertools
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import _cell_rotation
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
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

_n = itertools.count()

_PG = (
    '<w:pgSz w:w="12240" w:h="15840"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
)


def para(text: str) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=SECTION, blocks=tuple(paragraphs))


def table_body(cell_tc_pr: str) -> str:
    """A one-cell table whose ``w:tcPr`` is ``cell_tc_pr`` (may be empty)."""
    return (
        "<w:tbl>"
        '<w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="9000"/></w:tblGrid>'
        f"<w:tr><w:tc>{cell_tc_pr}"
        "<w:p><w:r><w:t>cell</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl>"
        "<w:p><w:r><w:t>after</w:t></w:r></w:p>"
        f"<w:sectPr>{_PG}</w:sectPr>"
    )


def sect_body(sect_inner: str) -> str:
    """One paragraph plus a body-level ``w:sectPr`` (the LAST child)."""
    return f'<w:p><w:r><w:t>hello</w:t></w:r></w:p><w:sectPr>{_PG}{sect_inner}</w:sectPr>'


def rt(source: str) -> tuple[str, Document]:
    """Import a hand-written body and export it again: (xml, imported doc)."""
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(source)}
    result = run_import(make_docx(parts))
    assert result.doc is not None
    out = write_docx(result.doc).bytes
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return xml, result.doc


def only_table(document: Document) -> TableBlock:
    tables = [b for b in document.blocks if isinstance(b, TableBlock)]
    assert len(tables) == 1, f"expected one table, got {len(tables)}"
    return tables[0]


def first_cell(document: Document):
    return only_table(document).rows[0].cells[0]


# ---------------------------------------------------------------------------
# The cell level


def test_an_explicit_horizontal_direction_survives_the_round_trip():
    """an explicit w:val="lrTb" is kept, not normalised away"""
    xml, document = rt(table_body('<w:tcPr><w:textDirection w:val="lrTb"/></w:tcPr>'))
    assert first_cell(document).text_direction == "lrTb"
    assert '<w:textDirection w:val="lrTb"/>' in xml


def test_a_cell_that_states_no_direction_stays_default():
    """a cell without the element stays None and never grows one"""
    xml, document = rt(table_body(""))
    assert first_cell(document).text_direction is None
    assert "<w:textDirection" not in xml


def test_the_vertical_spellings_still_round_trip():
    """the five vertical spellings keep working (control)"""
    _, document = rt(table_body('<w:tcPr><w:textDirection w:val="tbRl"/></w:tcPr>'))
    assert first_cell(document).text_direction == "tbRl"


def test_the_direction_does_not_turn_a_horizontal_cell():
    """an explicit lrTb lays out exactly as an absent one did"""
    assert _cell_rotation(None) is None
    assert _cell_rotation("lrTb") is None
    assert _cell_rotation("tbRl") == "clockwise"
    assert _cell_rotation("btLr") == "counterclockwise"


# ---------------------------------------------------------------------------
# The section level


def test_a_section_keeps_an_explicit_horizontal_direction():
    """a section that states w:val="lrTb" keeps it through the round trip"""
    xml, document = rt(sect_body('<w:textDirection w:val="lrTb"/>'))
    assert document.section.text_direction == "lrTb"
    assert xml.count("<w:textDirection") == 1
    assert '<w:textDirection w:val="lrTb"/>' in xml


def test_a_section_that_states_no_direction_stays_default():
    """a section without the element stays None and never grows one"""
    xml, document = rt(sect_body(""))
    assert document.section.text_direction is None
    assert "<w:textDirection" not in xml


def test_a_vertical_section_direction_round_trips():
    """a vertical section direction survives too"""
    xml, document = rt(sect_body('<w:textDirection w:val="tbRl"/>'))
    assert document.section.text_direction == "tbRl"
    assert '<w:textDirection w:val="tbRl"/>' in xml


def test_the_section_direction_survives_an_idempotent_round_trip():
    """import -> export -> import -> export keeps the flag and the bytes"""
    xml1, _ = rt(sect_body('<w:textDirection w:val="tbRl"/>'))
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": xml1}
    second = run_import(make_docx(parts))
    assert second.doc is not None
    assert second.doc.section.text_direction == "tbRl"
    with zipfile.ZipFile(io.BytesIO(write_docx(second.doc).bytes)) as zf:
        xml2 = zf.read("word/document.xml").decode("utf-8")
    assert xml1 == xml2


def test_a_mid_document_section_break_keeps_its_own_direction():
    """a paragraph-level w:sectPr carries its direction, not the body's"""
    # The break must state its OWN geometry: one that merely repeats the body's
    # is merged away (section_is_distinct), and with it the SectionPatch.
    alt = (
        '<w:pgSz w:w="12240" w:h="7920"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
    )
    source = (
        '<w:p><w:r><w:t>one</w:t></w:r></w:p>'
        f'<w:p><w:pPr><w:sectPr>{alt}<w:textDirection w:val="tbRl"/></w:sectPr></w:pPr>'
        '<w:r><w:t>two</w:t></w:r></w:p>'
        f"<w:sectPr>{_PG}</w:sectPr>"
    )
    xml, document = rt(source)
    paragraphs = [b for b in document.blocks if b.kind == "paragraph"]
    break_props = paragraphs[1].style.section_break
    assert break_props is not None, "the mid-document section break was dropped"
    assert break_props.props.text_direction == "tbRl"
    # Only that break states one, so exactly one element comes back.
    assert xml.count("<w:textDirection") == 1
    assert document.section.text_direction is None
