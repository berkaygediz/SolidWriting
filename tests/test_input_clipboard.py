# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for rectangular table-cell copy."""

from __future__ import annotations

from solidwriting.input.clipboard import table_rect_to_clipboard
from solidwriting.model.document import (
    CharStyle,
    Paragraph,
    ParaStyle,
    Run,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.table_grid import GridRect

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)

_n = 0


def fresh() -> str:
    global _n
    _n += 1
    return f"t{_n}"


def para(text: str) -> Paragraph:
    return Paragraph(id=fresh(), revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def cell(text: str, *, col_span: int | None = None) -> TableCell:
    return TableCell(id=fresh(), blocks=(para(text),), col_span=col_span)


def table(rows: tuple[tuple[TableCell, ...], ...]) -> TableBlock:
    return TableBlock(
        id="tbl",
        revision=0,
        rows=tuple(TableRow(cells=cells) for cells in rows),
    )




def test_serializes_a_2x2_rectangle_to_tab_newline_text_and_an_html_table():
    """serializes a 2x2 rectangle to tab/newline text and an HTML table"""
    t = table(((cell("A"), cell("B")), (cell("C"), cell("D"))))
    flavors = table_rect_to_clipboard(t, GridRect(r0=0, c0=0, r1=1, c1=1))
    assert flavors.text == "A\tB\nC\tD"
    assert flavors.html.startswith("<table>")
    assert flavors.html.count("<tr>") == 2
    assert flavors.html.count("<td") == 4
    assert "A" in flavors.html
    assert "D" in flavors.html


def test_normalizes_a_partial_rectangle_to_whole_merged_cells_and_emits_colspan():
    """normalizes a partial rectangle to whole merged cells and emits colspan"""
    # A full-width title (colSpan 3) above a normal 3-column row. Selecting only a
    # sub-column of the title must pull in the whole merged cell.
    t = table(
        ((cell("Title", col_span=3),), (cell("a"), cell("b"), cell("c")))
    )
    flavors = table_rect_to_clipboard(t, GridRect(r0=0, c0=1, r1=1, c1=1))
    assert "Title" in flavors.text.split("\n")[0]
    assert flavors.text.split("\n")[1] == "a\tb\tc"
    assert 'colspan="3"' in flavors.html
    assert flavors.html.count("Title") == 1  # merged cell emitted once


def test_blanks_continuation_columns_in_plain_text_to_keep_tab_alignment():
    """blanks continuation columns in plain text to keep tab alignment"""
    t = table(
        ((cell("Title", col_span=2), cell("X")), (cell("a"), cell("b"), cell("c")))
    )
    flavors = table_rect_to_clipboard(t, GridRect(r0=0, c0=0, r1=1, c1=2))
    # colspan-2 cell, blank continuation, then X
    assert flavors.text.split("\n")[0] == "Title\t\tX"
    assert flavors.text.split("\n")[1] == "a\tb\tc"
