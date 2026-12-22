# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for w:vAlign.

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


def cell(text: str, v_align: str | None = None) -> TableCell:
    return TableCell(id=f"c{next(_n)}", blocks=(cell_para(text),), v_align=v_align)


def mk_table() -> TableBlock:
    return TableBlock(
        id="T1",
        revision=0,
        col_fractions=(0.34, 0.33, 0.33),
        rows=(
            TableRow(
                cells=(
                    cell("top", "top"),
                    cell("center", "center"),
                    cell("bottom", "bottom"),
                )
            ),
            TableRow(cells=(cell("plain"), cell("c", "center"), cell("b", "bottom"))),
        ),
    )


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def exported_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def table_of(d: Document) -> TableBlock:
    found = next((b for b in d.blocks if isinstance(b, TableBlock)), None)
    assert found is not None
    return found


def tc_with_v_align(text: str, val: str | None = None) -> str:
    return (
        f"<w:tc><w:tcPr>{f'<w:vAlign w:val=\"{val}\"/>' if val else ''}</w:tcPr>"
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>"
    )


def import_v_align_docx() -> Document:
    body = (
        '<w:tbl><w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
        + f"<w:tr>{tc_with_v_align('a', 'center')}{tc_with_v_align('b', 'bottom')}</w:tr></w:tbl>"
    )
    return run_import(simple_docx(body)).doc


# ---------------------------------------------------------------------------


def test_parses_w_v_align_from_tpr_into_the_cell_model_center_bottom_top_absent_omitted() -> None:
    r"""
    "parses w:vAlign from tcPr into the cell model (center/bottom; top/absent omitted)"
    """
    t = table_of(import_v_align_docx())
    assert t.rows[0].cells[0].v_align == "center"
    assert t.rows[0].cells[1].v_align == "bottom"


def test_emits_w_v_align_only_for_center_bottom_top_stays_the_implicit_default() -> None:
    r"""
    "emits w:vAlign only for center/bottom (top stays the implicit default)"
    """
    xml = exported_xml(Document(section=SECTION, blocks=(mk_table(),)))
    assert '<w:vAlign w:val="center"/>' in xml
    assert '<w:vAlign w:val="bottom"/>' in xml
    # The explicit "top" cell and the plain cell must NOT emit a w:vAlign.
    assert '<w:vAlign w:val="top"/>' not in xml


def test_preserves_center_bottom_through_a_full_export_re_import_round_trip() -> None:
    r"""
    "preserves center/bottom through a full export → re-import round-trip"
    """
    out = round_trip(Document(section=SECTION, blocks=(mk_table(),)))
    t = table_of(out)
    # Row 0: explicit top normalizes to absent; center/bottom survive.
    assert t.rows[0].cells[0].v_align is None
    assert t.rows[0].cells[1].v_align == "center"
    assert t.rows[0].cells[2].v_align == "bottom"
    # Row 1: plain cell stays absent; center/bottom survive.
    assert t.rows[1].cells[0].v_align is None
    assert t.rows[1].cells[1].v_align == "center"
    assert t.rows[1].cells[2].v_align == "bottom"
