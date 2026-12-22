# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for table rows.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import itertools
import zipfile
from dataclasses import replace

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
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


def cell_para(text: str) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=replace(CHAR)),),
        style=replace(PARA),
    )


def cell(text: str) -> TableCell:
    return TableCell(id=f"c{next(_n)}", blocks=(cell_para(text),))


def row(a: str, b: str, props: RowProps | None = None) -> TableRow:
    return TableRow(cells=(cell(a), cell(b)), props=props)


def mk_table() -> TableBlock:
    return TableBlock(
        id="T1",
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(
            row("Header A", "Header B", RowProps(repeat_header=True)),
            row("exact", "row", RowProps(height=RowHeight(value=48, rule="exact"))),
            row("atleast", "row", RowProps(height=RowHeight(value=60, rule="atLeast"))),
            row("kept", "whole", RowProps(cant_split=True)),
            row("plain", "row"),
        ),
    )


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def exported_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def table_of(d: Document) -> TableBlock:
    t = next((b for b in d.blocks if isinstance(b, TableBlock)), None)
    assert t is not None
    return t


def tr_with(tr_pr: str) -> str:
    return (
        f"<w:tr>{tr_pr}"
        '<w:tc><w:tcPr/><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:tcPr/><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc>'
        "</w:tr>"
    )


def import_tr_pr_docx() -> Document:
    body = (
        '<w:tbl><w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
        + tr_with("<w:trPr><w:tblHeader/></w:trPr>")
        + tr_with('<w:trPr><w:trHeight w:val="720" w:hRule="exact"/></w:trPr>')
        + tr_with('<w:trPr><w:trHeight w:val="900" w:hRule="atLeast"/></w:trPr>')
        + tr_with("<w:trPr><w:cantSplit/></w:trPr>")
        + tr_with('<w:trPr><w:trHeight w:val="500" w:hRule="auto"/></w:trPr>')  # auto → dropped
        + "</w:tbl>"
    )
    return run_import(simple_docx(body)).doc


# ---------------------------------------------------------------------------


def test_parses_w_tr_height_at_least_exact_w_cant_split_and_w_tbl_header_from_tr_pr() -> None:
    r"""
    "parses w:trHeight (atLeast/exact), w:cantSplit and w:tblHeader from trPr"
    """
    t = table_of(import_tr_pr_docx())
    assert t.rows[0].props is not None and t.rows[0].props.repeat_header is True
    assert t.rows[1].props is not None
    assert t.rows[1].props.height == RowHeight(value=48, rule="exact")  # 720 twips = 48px
    assert t.rows[2].props is not None
    assert t.rows[2].props.height == RowHeight(value=60, rule="atLeast")  # 900 twips = 60px
    assert t.rows[3].props is not None and t.rows[3].props.cant_split is True
    # hRule="auto" is a pure hint - dropped, leaving no row props.
    assert t.rows[4].props is None


def test_emits_w_tr_pr_elements_only_for_rows_that_set_a_property() -> None:
    r"""
    "emits w:trPr elements only for rows that set a property"
    """
    xml = exported_xml(Document(section=SECTION, blocks=(mk_table(),)))
    assert "<w:tblHeader/>" in xml
    assert '<w:trHeight w:val="720" w:hRule="exact"/>' in xml  # 48px
    assert '<w:trHeight w:val="900" w:hRule="atLeast"/>' in xml  # 60px
    assert "<w:cantSplit/>" in xml
    # The plain trailing row emits a bare <w:tr> (no <w:trPr>) before its first cell.
    assert "<w:tr><w:tc>" in xml


def test_preserves_every_row_property_through_a_full_export_re_import_round_trip() -> None:
    r"""
    "preserves every row property through a full export → re-import round-trip"
    """
    out = round_trip(Document(section=SECTION, blocks=(mk_table(),)))
    t = table_of(out)
    assert t.rows[0].props is not None and t.rows[0].props.repeat_header is True
    assert t.rows[1].props is not None
    assert t.rows[1].props.height == RowHeight(value=48, rule="exact")
    assert t.rows[2].props is not None
    assert t.rows[2].props.height == RowHeight(value=60, rule="atLeast")
    assert t.rows[3].props is not None and t.rows[3].props.cant_split is True
    assert t.rows[4].props is None
