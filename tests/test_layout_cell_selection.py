# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for grid-coordinate mapping.

hit_test_cell / cell_range_rects: mapping from page pixels to table grid
coordinates and back, plus hit_test's caret pinning into the clicked cell.
Covered: ``hit_test_cell``, hit testing inside table cells, and
``cell_range_rects``."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import NamedTuple

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import CellHit, cell_range_rects, hit_test, hit_test_cell
from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock, PlacedTable
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    Block,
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

# --- builders ------------------------

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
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
    out = f"t{_next_id}"
    _next_id += 1
    return out


def para(text: str) -> Paragraph:
    return Paragraph(id=fresh(), revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def cell(text: str, **extra: object) -> TableCell:
    return TableCell(id=fresh(), blocks=(para(text),), **extra)  # type: ignore[arg-type]


def table(rows: Sequence[Sequence[TableCell]]) -> TableBlock:
    return TableBlock(id="tbl", revision=0, rows=tuple(TableRow(cells=tuple(r)) for r in rows))


def doc(blocks: Sequence[Block]) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


class Placed(NamedTuple):

    page: int
    pb: PlacedBlock


def placed_table(tree: LayoutTree, table_id: str) -> Placed:
    for pg in tree.pages:
        for pb in pg.blocks:
            if pb.block_id == table_id and pb.table is not None:
                return Placed(page=pg.index, pb=pb)
    raise RuntimeError("table not placed")


def must_pt(placed: Placed) -> PlacedTable:
    """Must pt."""
    assert placed.pb.table is not None
    return placed.pb.table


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


def test_maps_a_point_in_each_cell_to_its_grid_coordinates():
    """
    "maps a point in each cell to its grid coordinates"
    """
    t = table(((cell("a"), cell("b")), (cell("c"), cell("d"))))
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)

    def center(r: int, c: int) -> tuple[float, float]:
        row = pt.rows[r]
        x = pt.x
        for i in range(c):
            x += pt.col_widths[i]
        return (x + pt.col_widths[c] / 2, row.y + row.height / 2)

    for r in range(2):
        for c in range(2):
            x, y = center(r, c)
            assert hit_test_cell(tree, page, x, y) == CellHit(table_id="tbl", row=r, col=c)


def test_returns_none_off_the_table():
    """
    Returns None off the table.
    """
    t = table(((cell("a"), cell("b")),))
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    assert hit_test_cell(tree, page, pt.x - 20, pt.y - 20) is None


def test_maps_every_x_across_a_colspan_cell_to_the_same_origin_no_false_column_flip():
    """
    "maps every x across a colSpan cell to the same origin (no false column flip)"
    """
    # A full-width title cell spanning all 3 columns, then a normal row. Dragging
    # horizontally across the title must report ONE stable (row,col) - otherwise
    # the cursor crossing an internal column boundary trips a false cross-cell
    # selection and Ctrl+C copies only a partial range.
    t = table(
        (
            (cell("Sales Comparable Adjustment Summary", col_span=3),),
            (cell("a"), cell("b"), cell("c")),
        )
    )
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    title_row = pt.rows[0]
    y = title_row.y + title_row.height / 2
    # Sample across the full width of the spanning cell.
    # Sample across the full width of the spanning cell.
    frac = 0.05
    while frac < 1:
        x = pt.x + pt.width * frac
        assert hit_test_cell(tree, page, x, y) == CellHit(table_id="tbl", row=0, col=0)
        frac += 0.1
    # The normal row below still maps each column distinctly.
    r1 = pt.rows[1]
    mid_y = r1.y + r1.height / 2
    hit = hit_test_cell(tree, page, pt.x + pt.col_widths[1] / 2, mid_y)
    assert hit is not None
    assert hit.col == 0
    hit = hit_test_cell(tree, page, pt.x + pt.col_widths[0] + pt.col_widths[1] / 2, mid_y)
    assert hit is not None
    assert hit.col == 1


def test_maps_a_rowspan_column_past_the_merge_hole():
    """
    "maps a rowSpan column past the merge hole"
    """
    # row0: [A(rowSpan2), B] ; row1: [C at grid col 1]
    t = table(((cell("A", row_span=2), cell("B")), (cell("C"),)))
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    # A point in row 1, right column → grid (1,1), not (1,0).
    row1 = pt.rows[1]
    x = pt.x + pt.col_widths[0] + pt.col_widths[1] / 2
    assert hit_test_cell(tree, page, x, row1.y + row1.height / 2) == CellHit(
        table_id="tbl", row=1, col=1
    )


# ---------------------------------------------------------------------------


def test_pins_the_caret_to_the_clicked_cell_even_when_a_neighbours_text_is_closer():
    """
    "pins the caret to the clicked cell even when a neighbour's text is closer"
    """
    # 3x3 grid; the middle-left cell holds one short character while its right
    # neighbour is full of text. Clicking the empty space past the short text
    # would land in the long neighbour (its text was horizontally closer).
    t = table(
        (
            (cell("aaaaaaaaaa"), cell("bbbbbbbbbb"), cell("cccccccccc")),
            (cell("x"), cell("yyyyyyyyyyyyyyyyyyyy"), cell("zzzzzzzzzz")),
            (cell("dddddddddd"), cell("eeeeeeeeee"), cell("ffffffffff")),
        )
    )
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    short = pt.rows[1].cells[0]  # the "x" cell
    assert short.blocks
    expected_block_id = short.blocks[0].block_id
    # Click near the right edge of the short cell, past where "x" ends.
    x = short.x + short.width - 4
    y = short.y + short.height / 2
    pos = hit_test(tree, page, x, y)
    assert pos is not None
    assert pos.block_id == expected_block_id


# ---------------------------------------------------------------------------


def test_covers_the_full_table_for_a_0_0_1_1_range():
    """
    "covers the full table for a 0,0..1,1 range"
    """
    t = table(((cell("a"), cell("b")), (cell("c"), cell("d"))))
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    rects = cell_range_rects(tree, "tbl", 0, 0, 1, 1)
    assert len(rects) == 1
    assert rects[0].page_index == page
    assert rects[0].x == close(pt.x, 1)
    assert rects[0].width == close(pt.width, 1)
    assert rects[0].height == close(pt.height, 1)


def test_covers_a_single_column_for_a_0_0_1_0_range():
    """
    "covers a single column for a 0,0..1,0 range"
    """
    t = table(((cell("a"), cell("b")), (cell("c"), cell("d"))))
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    pt = must_pt(placed)
    rects = cell_range_rects(tree, "tbl", 0, 0, 1, 0)
    assert rects[0].x == close(pt.x, 1)
    assert rects[0].width == close(pt.col_widths[0], 1)
