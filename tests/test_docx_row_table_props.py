# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Row table property exceptions (``w:tblPrEx``, ECMA-376 Part 1 §17.4.61).

OOXML lets a ROW override the TABLE's own properties - width, alignment, indent, layout, cell
margins, shading and above all ``w:tblBorders``. OOXML carries them in ``w:tr/w:tblPrEx``, a
SIBLING of ``w:trPr`` that PRECEDES it (CT_Row order).
"""

from __future__ import annotations

import io
import itertools
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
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

# OOXML writes the six edges in schema order; sizes are eighth-points, and the
# model resolves ``sz / 6`` px, so every size below is a multiple of 6 → whole px.
_TABLE_BORDERS = (
    '<w:tblBorders><w:top w:val="single" w:sz="6"/>'
    '<w:left w:val="single" w:sz="6"/><w:bottom w:val="single" w:sz="6"/>'
    '<w:right w:val="single" w:sz="6"/><w:insideH w:val="single" w:sz="12"/>'
    '<w:insideV w:val="single" w:sz="12"/></w:tblBorders>'
)
# Row exception: a heavy top edge and a heavy vertical interior - the two the
# tests assert, plus leftovers we do not model but still must carry verbatim.
_ROW_PREX = (
    "<w:tblPrEx>"
    '<w:tblW w:w="3000" w:type="dxa"/><w:jc w:val="center"/>'
    '<w:tblInd w:w="240" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
    '<w:tblBorders><w:top w:val="single" w:sz="24"/>'
    '<w:insideV w:val="single" w:sz="18"/></w:tblBorders>'
    "</w:tblPrEx>"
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


def table_body(tr_inner: str, *, table_borders: str = _TABLE_BORDERS) -> str:
    """A two-column, one-row table whose ``w:tr`` carries ``tr_inner``."""
    return (
        "<w:tbl>"
        f"<w:tblPr><w:tblW w:w=\"0\" w:type=\"auto\"/>{table_borders}</w:tblPr>"
        '<w:tblGrid><w:gridCol w:w="4500"/><w:gridCol w:w="4500"/></w:tblGrid>'
        f"<w:tr>{tr_inner}"
        "<w:tc><w:tcPr><w:tcW w:w=\"4500\" w:type=\"dxa\"/></w:tcPr>"
        "<w:p><w:r><w:t>left</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:tcPr><w:tcW w:w=\"4500\" w:type=\"dxa\"/></w:tcPr>"
        "<w:p><w:r><w:t>right</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
        "</w:tbl>"
        "<w:p><w:r><w:t>after</w:t></w:r></w:p>"
        "<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/>"
        "<w:pgMar w:top=\"1440\" w:right=\"1440\" w:bottom=\"1440\" w:left=\"1440\"/>"
        "</w:sectPr>"
    )


def rt(body: str) -> tuple[str, Document]:
    """Import a hand-written body and export it again: (xml, imported doc)."""
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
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


# ---------------------------------------------------------------------------
# Reading and writing the bag itself


def test_a_rows_table_property_exception_survives_the_round_trip():
    """a row's table property exception survives the round trip"""
    xml, document = rt(table_body(_ROW_PREX))
    props = only_table(document).rows[0].props
    assert props is not None
    assert props.tbl_prex_xml is not None, "w:tblPrEx was dropped on import"
    assert props.tbl_prex_xml.startswith("<w:tblPrEx")
    assert "<w:tblW " in props.tbl_prex_xml
    assert "<w:tblLayout " in props.tbl_prex_xml
    assert xml.count("<w:tblPrEx") == 1, "w:tblPrEx was dropped on export"
    assert "<w:tblBorders>" in xml.split("<w:tblPrEx", 1)[1]


def test_the_exception_is_written_before_the_row_properties_element():
    """writes w:tblPrEx BEFORE w:trPr, as CT_Row orders them"""
    # trPr alone would be dropped if it carried only an "auto" hint, so give the
    # row an enforceable height too and check the pair keeps its schema order.
    body = table_body(
        "<w:tblPrEx><w:tblBorders><w:top w:val=\"single\" w:sz=\"24\"/></w:tblBorders>"
        "</w:tblPrEx>"
        '<w:trPr><w:trHeight w:val="720" w:hRule="atLeast"/></w:trPr>'
    )
    xml, document = rt(body)
    props = only_table(document).rows[0].props
    assert props is not None
    assert props.height is not None
    assert props.height.rule == "atLeast"
    assert props.tbl_prex_xml is not None
    assert xml.index("<w:tblPrEx") < xml.index("<w:trPr")
    assert xml.index("<w:tblPrEx") < xml.index("<w:trHeight")


def test_a_row_without_the_exception_leaves_the_field_unset():
    """a row without the exception leaves both fields unset"""
    _, document = rt(table_body('<w:trPr><w:cantSplit/></w:trPr>'))
    props = only_table(document).rows[0].props
    assert props is not None
    assert props.cant_split is True
    assert props.tbl_prex_xml is None
    xml, _ = rt(table_body(""))
    assert "<w:tblPrEx" not in xml


def test_the_exception_survives_an_idempotent_round_trip():
    """the exception round trips twice without drifting"""
    xml1, document = rt(table_body(_ROW_PREX))
    out = write_docx(document).bytes
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        xml2 = zf.read("word/document.xml").decode("utf-8")
    assert xml1 == xml2
    assert xml2.count("<w:tblPrEx") == 1


# ---------------------------------------------------------------------------
# The one exception we render: w:tblPrEx/w:tblBorders


def test_a_rows_borders_override_the_tables_borders_for_that_row():
    """the row's borders beat the table's, and only where the row defines them"""
    _, document = rt(table_body(_ROW_PREX))
    cells = only_table(document).rows[0].cells
    top = cells[0].borders
    assert top is not None, "a row-level exception counts as border information"
    assert top.top is not None and top.top.width_px == 4  # sz 24 → 4px, not 1px
    # The vertical interior falls to the row's insideV (sz 18 → 3px), not the
    # table's sz 12 → 2px.
    assert top.right is not None and top.right.width_px == 3
    # Edges the row does NOT name still come from the table (sz 6 → 1px).
    assert top.left is not None and top.left.width_px == 1


def test_a_cells_own_borders_still_win_over_the_rows_exceptions():
    """a cell's own w:tcBorders still win over the row's exceptions"""
    body = table_body(_ROW_PREX).replace(
        "<w:tc><w:tcPr><w:tcW w:w=\"4500\" w:type=\"dxa\"/></w:tcPr>",
        "<w:tc><w:tcPr><w:tcW w:w=\"4500\" w:type=\"dxa\"/>"
        '<w:tcBorders><w:top w:val="single" w:sz="6"/></w:tcBorders></w:tcPr>',
        1,
    )
    _, document = rt(body)
    cell = only_table(document).rows[0].cells[0]
    assert cell.borders is not None
    assert cell.borders.top is not None
    # The row declares sz 24 (4px); the cell's own sz 6 (1px) is more specific.
    assert cell.borders.top.width_px == 1


def test_a_row_only_exception_still_counts_as_border_information():
    """a row-only exception overrides the renderer's default grid"""
    # No table-level w:tblBorders at all: without the row layer the cells would
    # carry no CellBorders and the renderer would draw its default grid.
    _, document = rt(table_body(_ROW_PREX, table_borders=""))
    cell = only_table(document).rows[0].cells[0]
    assert cell.borders is not None
    assert cell.borders.top is not None
    assert cell.borders.top.width_px == 4


def test_an_auto_width_table_adopts_the_grid_total_as_preferred_width():
    """OOXML renders a w:tblW=auto table at its w:tblGrid's absolute total.

    Without this the engine rescales the column fractions to the FULL content
    width (a private sample measured 624px against OOXML's 524.7px = the grid total)."""
    _, document = rt(table_body(""))
    table = only_table(document)
    # grid 4500+4500 twips = 9000 twips = 600px, below the 624px content box.
    assert table.preferred_width is not None
    assert table.preferred_width.type == "px"
    assert table.preferred_width.value == 600.0


def test_an_auto_table_without_a_grid_fabricates_no_width():
    """No w:tblGrid -> nothing to honour: the width stays unset (full content)."""
    body = (
        "<w:tbl><w:tblPr><w:tblW w:w=\"0\" w:type=\"auto\"/></w:tblPr>"
        "<w:tr><w:tc><w:tcPr><w:tcW w:w=\"4500\" w:type=\"dxa\"/></w:tcPr>"
        "<w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        "<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/>"
        "<w:pgMar w:top=\"1440\" w:right=\"1440\" w:bottom=\"1440\" w:left=\"1440\"/>"
        "</w:sectPr>"
    )
    _, document = rt(body)
    assert only_table(document).preferred_width is None
