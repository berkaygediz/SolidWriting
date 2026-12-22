# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX rowspan tabs."""

from __future__ import annotations

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Paragraph, TableBlock, TabStop

V_RESTART = "<w:tcPr><w:vMerge w:val=\"restart\"/></w:tcPr>"
V_CONT = "<w:tcPr><w:vMerge/></w:tcPr>"


def import_body(body: str):
    """Import a simple document body."""
    return run_import(simple_docx(body))


def para(b) -> Paragraph:
    assert b.kind == "paragraph"  # paragraph block
    assert isinstance(b, Paragraph)
    return b


def table(r) -> TableBlock:
    return next(b for b in r.doc.blocks if b.kind == "table")


def cell_text(t: TableBlock, r: int, c: int) -> str:
    blocks = t.rows[r].cells[c].blocks
    first = blocks[0]
    assert isinstance(first, Paragraph)
    return "".join(x.text for x in first.runs)


def tc(text: str, tc_pr: str = "") -> str:
    return f"<w:tc>{tc_pr}<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>"


# ---------------------------------------------------------------------------


def test_spans_three_rows_and_drops_the_two_continuation_cells() -> None:
    r"""
    "spans three rows and drops the two continuation cells"
    """
    r = import_body(
        "<w:tbl>"
        f'<w:tr>{tc("merged", V_RESTART)}{tc("b1")}</w:tr>'
        f'<w:tr>{tc("", V_CONT)}{tc("b2")}</w:tr>'
        f'<w:tr>{tc("", V_CONT)}{tc("b3")}</w:tr>'
        "</w:tbl>"
    )
    t = table(r)
    assert t.rows[0].cells[0].row_span == 3
    assert len(t.rows[1].cells) == 1
    assert cell_text(t, 1, 0) == "b2"
    assert cell_text(t, 2, 0) == "b3"
    # Column count stays 2 even though rows 1-2 carry a single cell each.
    assert len(t.col_fractions) == 2


def test_keeps_the_spanning_cells_column_position_via_colfractions_width() -> None:
    r"""
    "keeps the spanning cell's column position via colFractions width"
    """
    # Merge in the SECOND column: continuation row's lone cell must still be
    # understood as column 0, with column 1 held by the span.
    r = import_body(
        "<w:tbl>"
        f'<w:tr>{tc("a1")}{tc("tall", V_RESTART)}</w:tr>'
        f'<w:tr>{tc("a2")}{tc("", V_CONT)}</w:tr>'
        "</w:tbl>"
    )
    t = table(r)
    assert t.rows[0].cells[1].row_span == 2
    assert len(t.rows[1].cells) == 1
    assert cell_text(t, 1, 0) == "a2"
    assert len(t.col_fractions) == 2


def test_a_borderless_rowspan_cells_bottom_is_outer_only_on_its_last_spanned_row() -> None:
    r"""
    "a borderless rowspan cell's bottom is outer only on its last spanned row"
    """
    borders = (
        "<w:tblPr><w:tblBorders><w:top w:val=\"single\" w:sz=\"4\"/>"
        "<w:bottom w:val=\"single\" w:sz=\"4\"/></w:tblBorders></w:tblPr>"
    )
    r = import_body(
        f"<w:tbl>{borders}"
        f'<w:tr>{tc("m", V_RESTART)}{tc("b1")}</w:tr>'
        f'<w:tr>{tc("", V_CONT)}{tc("b2")}</w:tr>'
        "</w:tbl>"
    )
    t = table(r)
    # The spanning cell reaches the table bottom → its bottom edge is the outer one.
    assert t.rows[0].cells[0].row_span == 2
    assert t.rows[0].cells[0].borders is not None  # borders!
    assert t.rows[0].cells[0].borders.bottom is not None
    assert t.rows[0].cells[0].borders.top is not None


# ---------------------------------------------------------------------------


def tabs_p(tabs: str, runs: str) -> str:
    return f"<w:p><w:pPr><w:tabs>{tabs}</w:tabs></w:pPr>{runs}</w:p>"


def test_maps_positions_twipspx_alignment_and_leaders() -> None:
    r"""
    "maps positions (twips→px), alignment, and leaders"
    """
    r = import_body(
        tabs_p(
            '<w:tab w:val="left" w:pos="720"/>'
            '<w:tab w:val="center" w:pos="2160"/>'
            '<w:tab w:val="right" w:pos="4320" w:leader="dot"/>'
            '<w:tab w:val="decimal" w:pos="6480"/>',
            "<w:r><w:t>x</w:t></w:r>",
        )
    )
    assert para(r.doc.blocks[0]).style.tab_stops == (
        TabStop(pos_px=48),  # left default - align omitted
        TabStop(pos_px=144, align="center"),
        TabStop(pos_px=288, align="right", leader="dot"),
        TabStop(pos_px=432, align="decimal"),
    )


def test_stops_by_position_preserves_clear_skips_bar() -> None:
    r"""
    "sorts stops by position, preserves clear, skips bar"
    """
    r = import_body(
        tabs_p(
            '<w:tab w:val="left" w:pos="2880"/><w:tab w:val="clear" w:pos="1440"/>'
            '<w:tab w:val="bar" w:pos="100"/><w:tab w:val="left" w:pos="720"/>',
            "<w:r><w:t>x</w:t></w:r>",
        )
    )
    stops = para(r.doc.blocks[0]).style.tab_stops
    # bar@100 dropped; clear@1440 (96px) kept as a removal marker between the two live stops.
    assert [s.pos_px for s in stops] == [48, 96, 192]
    assert next(s for s in stops if s.pos_px == 96).cleared is True
    assert [s.pos_px for s in stops if not s.cleared] == [48, 192]


def test_preserves_the_tab_character_in_run_text() -> None:
    r"""
    "preserves the tab character in run text"
    """
    r = import_body("<w:p><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t></w:r></w:p>")
    assert "".join(x.text for x in para(r.doc.blocks[0]).runs) == "a\tb"
