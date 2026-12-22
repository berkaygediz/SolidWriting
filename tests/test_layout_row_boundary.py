# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for row/column boundary hit-testing.

hitTestRowBoundary: page-pixel → row-boundary mapping that drives the
drag-to-resize row-height interaction, mirroring the column-boundary
path."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import NamedTuple

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import hit_test_column_boundary, hit_test_row_boundary
from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock, PlacedTable
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    RowProps,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)

# --- builders --------------------------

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


def row(cells: Sequence[TableCell], props: RowProps | None = None) -> TableRow:
    return TableRow(cells=tuple(cells), props=props)


def table(rows: Sequence[TableRow]) -> TableBlock:
    return TableBlock(id="tbl", revision=0, rows=tuple(rows))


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


def rtl_table() -> TableBlock:
    """
    observable (equal columns hide the bug)."""
    return TableBlock(
        id="tbl",
        revision=0,
        width_mode="fixed",
        col_fractions=(0.2, 0.3, 0.5),
        bidi_visual=True,
        rows=(row((cell("a"), cell("b"), cell("c"))),),
    )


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


def test_maps_a_point_on_each_rows_bottom_edge_to_that_rows_model_index():
    """
    "maps a point on each row's bottom edge to that row's model index"
    """
    t = table(
        (row((cell("a"), cell("b"))), row((cell("c"), cell("d"))), row((cell("e"), cell("f"))))
    )
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    for r in range(len(pt.rows)):
        edge = pt.rows[r].y + pt.rows[r].height
        x = pt.x + pt.width / 2
        hit = hit_test_row_boundary(tree, page, x, edge)
        assert hit is not None
        assert hit.table_id == "tbl"
        assert hit.row_index == r
        assert hit.y == close(edge, 0)


def test_returns_none_in_a_rows_interior_and_off_the_table():
    """
    Returns None in a row's interior and off the table.
    """
    t = table((row((cell("a"),)), row((cell("b"),))))
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    r0 = pt.rows[0]
    assert hit_test_row_boundary(tree, page, pt.x + pt.width / 2, r0.y + r0.height / 2) is None
    assert hit_test_row_boundary(tree, page, pt.x - 20, r0.y + r0.height) is None


def test_prefers_the_column_grip_at_a_cell_corner_column_tested_first():
    """
    "prefers the column grip at a cell corner (column tested first)"
    """
    # At the corner where an interior column boundary meets a row's bottom edge,
    # both hit-tests fire; the caller checks columns first so the corner resizes
    # the column, never the row - keeping the two interactions from colliding.
    t = table((row((cell("a"), cell("b"))), row((cell("c"), cell("d")))))
    tree = layout(doc((t,)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    corner_x = pt.x + pt.col_widths[0]
    corner_y = pt.rows[0].y + pt.rows[0].height
    assert hit_test_column_boundary(tree, page, corner_x, corner_y) is not None
    assert hit_test_row_boundary(tree, page, corner_x, corner_y) is not None


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


def test_lands_every_grip_on_a_real_on_screen_separator_between_mirrored_cells():
    """
    "lands every grip on a real on-screen separator between mirrored cells"
    """
    tree = layout(doc((rtl_table(),)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    for c in pt.rows[0].cells:
        if abs(c.x - pt.x) < 1:
            continue  # the table's outer-left edge isn't a grip
        assert hit_test_column_boundary(tree, page, c.x, pt.y + 5) is not None


def test_mirrors_the_boundary_x_about_the_grid_keeping_model_order_boundary_index():
    """
    "mirrors the boundary x about the grid, keeping model-order boundaryIndex"
    """
    # Engine-built (unlike tests/test_geometry.py's hand-built
    # ``test_column_boundary_mirrors_under_bidi_visual``): colWidths come out of
    # the real placed table, so the mirror is exercised against what paint draws.
    tree = layout(doc((rtl_table(),)))
    placed = placed_table(tree, "tbl")
    page = placed.page
    pt = must_pt(placed)
    grid = sum(pt.col_widths)
    w0, w1 = pt.col_widths[0], pt.col_widths[1]
    # boundary 0 (model cols 0|1) sits at gridWidth − w0 from the table's left.
    e0 = pt.x + grid - w0
    h0 = hit_test_column_boundary(tree, page, e0, pt.y + 5)
    assert h0 is not None
    assert h0.boundary_index == 0
    assert h0.x == close(e0, 0)
    assert h0.bidi_visual is True
    # boundary 1 (model cols 1|2) at gridWidth − (w0 + w1).
    e1 = pt.x + grid - (w0 + w1)
    h1 = hit_test_column_boundary(tree, page, e1, pt.y + 5)
    assert h1 is not None
    assert h1.boundary_index == 1
    # The LTR position (t.x + w0) is NOT a separator under bidiVisual.
    assert hit_test_column_boundary(tree, page, pt.x + w0, pt.y + 5) is None
