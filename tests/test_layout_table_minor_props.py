# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for w:tblInd + w:bidiVisual.

Table indent (w:tblInd) and RTL visual column order (w:bidiVisual):
tblInd shifts the whole table right from the content edge; bidiVisual mirrors
the columns so grid column 0 paints at the RIGHT of the table (its content is
unchanged - only x placement flips)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree, PlacedTable, PlacedTableCell
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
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

# --- builders ----------------------

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_next_id = 0


def fresh() -> str:
    global _next_id
    out = f"m{_next_id}"
    _next_id += 1
    return out


def para(text: str) -> Paragraph:
    return Paragraph(id=fresh(), revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def cell(text: str) -> TableCell:
    return TableCell(id=fresh(), blocks=(para(text),))


def table(**extra: object) -> TableBlock:
    base = TableBlock(
        id=fresh(),
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(TableRow(cells=(cell("L"), cell("R"))),),
    )
    return replace(base, **extra)  # type: ignore[arg-type]


def doc(t: TableBlock) -> Document:
    return Document(section=SECTION, blocks=(t,))


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


PlacedCell = PlacedTableCell


def placed_table(t: TableBlock) -> PlacedTable:
    for pg in layout(doc(t)).pages:
        for pb in pg.blocks:
            if pb.block_id == t.id and pb.table is not None:
                return pb.table
    raise RuntimeError("table not placed")


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """
    Re-pin the measure seam to the deterministic shim for every test here and
    restore whatever context was installed (Python shares one process across
    test modules).
    """
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_shifts_the_whole_table_right_by_indentpx_leaving_column_structure_intact():
    """
    "shifts the whole table right by indentPx, leaving column structure intact"
    """
    plain = placed_table(table())
    indented = placed_table(table(indent_px=40))
    x0_plain: PlacedCell = plain.rows[0].cells[0]
    x0_indent: PlacedCell = indented.rows[0].cells[0]
    # The first cell moves right by exactly the indent.
    assert x0_indent.x - x0_plain.x == close(40, 1)
    # The two columns keep their relative offset (only the table origin shifted).
    c1_plain: PlacedCell = plain.rows[0].cells[1]
    c1_indent: PlacedCell = indented.rows[0].cells[1]
    assert c1_indent.x - c1_plain.x == close(40, 1)


# ---------------------------------------------------------------------------


def test_mirrors_the_columns_so_grid_column_0_sits_to_the_right_of_column_1():
    """
    "mirrors the columns so grid column 0 sits to the RIGHT of column 1"
    """
    ltr = placed_table(table())
    rtl = placed_table(table(bidi_visual=True))
    l0: PlacedCell = ltr.rows[0].cells[0]
    l1: PlacedCell = ltr.rows[0].cells[1]
    r0: PlacedCell = rtl.rows[0].cells[0]
    r1: PlacedCell = rtl.rows[0].cells[1]
    # LTR: cell 0 left of cell 1. RTL: cell 0 right of cell 1.
    assert l0.x < l1.x
    assert r0.x > r1.x
    # The mirror is symmetric: cell 0's RTL x equals cell 1's LTR x (equal columns).
    assert r0.x == close(l1.x, 1)
    assert r1.x == close(l0.x, 1)


def test_cell_paragraph_spacing_keeps_every_space_after_like_word():
    """OOXML sizes a row with every paragraph's space-after - a cell always ends
    with the row end mark, so nothing is trailing (measured: one line 18.3px +
    SpaceAfter 8pt against OOXML's 29.2px row) - AND it counts the FIRST
    paragraph's space-before inside a cell too: on the charter's Revision
    History table (TOC1 spacing-before 360tw = 18pt, one paragraph per cell)
    OOXML places the cell's paragraph 18.25pt below the row's top edge and the
    row pitch measures 31.5-35.25pt = before 18pt + the line, so the branch
    that would skip the first before undersized every such row."""
    lines_only = replace(PARA, space_before_px=12.0, space_after_px=0.0)
    before = Paragraph(
        id=fresh(), revision=0, runs=(Run(text="word", style=CHAR),), style=lines_only
    )
    one = TableBlock(
        id=fresh(),
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(TableRow(cells=(TableCell(id=fresh(), blocks=(before,)), cell("R"))),),
    )
    pt = placed_table(one)
    cell0 = pt.rows[0].cells[0]
    lines_h = sum(ln.height for ln in cell0.blocks[0].lines)
    # The first paragraph's space-before DOES size the row (OOXML counts it).
    assert pt.rows[0].height == close(lines_h + 12.0)

    # The space-after of that same single paragraph DOES size the row.
    spaced = replace(PARA, space_before_px=12.0, space_after_px=13.33)
    single = Paragraph(
        id=fresh(), revision=0, runs=(Run(text="word", style=CHAR),), style=spaced
    )
    one_after = TableBlock(
        id=fresh(),
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(TableRow(cells=(TableCell(id=fresh(), blocks=(single,)), cell("R"))),),
    )
    pt_after = placed_table(one_after)
    after_lines_h = sum(ln.height for ln in pt_after.rows[0].cells[0].blocks[0].lines)
    assert pt_after.rows[0].height == close(after_lines_h + 12.0 + 13.33)

    # A SECOND paragraph's own spacing still applies (edges differ only in before).
    second = Paragraph(
        id=fresh(), revision=0, runs=(Run(text="two", style=CHAR),), style=spaced
    )
    two = TableBlock(
        id=fresh(),
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(
            TableRow(
                cells=(TableCell(id=fresh(), blocks=(single, second)), cell("R"))
            ),
        ),
    )
    assert placed_table(two).rows[0].height > 2 * 16.0


def test_nested_table_cell_outer_inset_and_structural_empty():
    """Keep OOXML's nested-table inset without charging its end mark a blank line."""
    nested = TableBlock(
        id=fresh(),
        revision=0,
        col_fractions=(1.0,),
        rows=(TableRow(cells=(TableCell(id=fresh(), blocks=(para("inner"),)),)),),
    )
    end_mark = Paragraph(
        id=fresh(), revision=0, runs=(Run(text="", style=CHAR),), style=PARA
    )
    outer = TableBlock(
        id=fresh(),
        revision=0,
        col_fractions=(1.0,),
        rows=(
            TableRow(
                cells=(TableCell(id=fresh(), blocks=(nested, end_mark)),),
            ),
        ),
    )

    placed = placed_table(outer)
    row = placed.rows[0]
    cell0 = row.cells[0]
    nested_block = next(block for block in cell0.blocks if block.block_id == nested.id)
    end_block = next(
        block for block in cell0.blocks if block.block_id == end_mark.id
    )
    assert nested_block.table is not None
    assert nested_block.y - row.y == close(4.0, 2)
    assert row.height == close(nested_block.table.height + 8.0, 2)
    assert end_block.text_len == 0
    assert len(end_block.lines) == 1
    assert end_block.lines[0].empty_offset == 0
    assert end_block.y == close(row.y + row.height, 2)

    ordinary_empty = Paragraph(
        id=fresh(), revision=0, runs=(Run(text="", style=CHAR),), style=PARA
    )
    ordinary = TableBlock(
        id=fresh(),
        revision=0,
        col_fractions=(1.0,),
        rows=(TableRow(cells=(TableCell(id=fresh(), blocks=(ordinary_empty,)),)),),
    )
    ordinary_row = placed_table(ordinary).rows[0]
    ordinary_line = ordinary_row.cells[0].blocks[0].lines[0]
    assert ordinary_row.height == close(ordinary_line.height, 2)


def test_exact_row_height_rowspan_does_not_expand_exact_rows():
    """Vertically merged cells must not grow rows pinned with rule='exact'."""
    from solidwriting.model.document import RowHeight, RowProps

    tall_blocks = tuple(para(f"line {i}") for i in range(12))
    tbl = TableBlock(
        id=fresh(),
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(
            TableRow(
                props=RowProps(height=RowHeight(value=30.0, rule="exact")),
                cells=(
                    cell("A1"),
                    TableCell(id=fresh(), row_span=2, blocks=tall_blocks),
                ),
            ),
            TableRow(
                props=RowProps(height=RowHeight(value=40.0, rule="exact")),
                cells=(cell("A2"),),
            ),
        ),
    )
    placed = placed_table(tbl)
    assert placed.rows[0].height == close(30.0, 2)
    assert placed.rows[1].height == close(40.0, 2)
    assert placed.height == close(70.0, 2)
