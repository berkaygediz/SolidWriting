# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for vertical cell text.

OOXML ``w:textDirection`` tbRl/btLr: a rotated cell lays its text out in a
swapped frame - the column auto-sizes NARROW (a stack of line heights) while
the row grows TALL (the wrapped text length), and the cell carries a
``rotation`` descriptor the paint/geometry layers use. Coverage: engine sizing
and rotation bookkeeping, then caret, hit testing and selection through that
rotation."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from typing import Literal, NamedTuple

import pytest
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import caret_rect, hit_test, selection_rects
from solidwriting.layout.layout_tree import LayoutTree, PlacedTable, PlacedTableCell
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
from solidwriting.model.position import DocPosition, DocSelection

# --- builders ------------------------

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
    out = f"v{_next_id}"
    _next_id += 1
    return out


def para(text: str) -> Paragraph:
    return Paragraph(
        id=fresh(), revision=0, runs=(Run(text=text, style=CHAR),), style=replace(PARA)
    )


def cell(text: str, **extra: object) -> TableCell:
    return TableCell(id=fresh(), blocks=(para(text),), **extra)  # type: ignore[arg-type]


def table(
    rows: Sequence[Sequence[TableCell]], width_mode: str | None = None
) -> TableBlock:
    return TableBlock(
        id=fresh(),
        revision=0,
        rows=tuple(TableRow(cells=tuple(r)) for r in rows),
        width_mode=width_mode,  # type: ignore[arg-type]
    )


def doc(blocks: Sequence[TableBlock]) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def layout_table(t: TableBlock) -> PlacedTable:
    for pg in create_layout_engine().layout(doc((t,))).pages:
        for pb in pg.blocks:
            if pb.block_id == t.id and pb.table is not None:
                return pb.table
    raise RuntimeError("table not placed")


HEADER = "Standings"


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)



def test_auto_sizes_a_tbrl_header_column_narrow_and_its_row_tall_vs_horizontal():
    """
    "auto-sizes a tbRl header column NARROW and its row TALL vs. horizontal"
    """
    vertical = table(((cell(HEADER, text_direction="tbRl"), cell("alpha")),), "autofitContents")
    horizontal = table(((cell(HEADER), cell("alpha")),), "autofitContents")

    vt = layout_table(vertical)
    ht = layout_table(horizontal)

    v_header_col = vt.col_widths[0]
    h_header_col = ht.col_widths[0]
    # The rotated header column is just a stack of line heights wide - far narrower
    # than the same word laid out horizontally.
    assert v_header_col < h_header_col

    v_row = vt.rows[0].height
    h_row = ht.rows[0].height
    # ...and the row grows tall: the rotated text length now drives the row height.
    assert v_row > h_row
    # The vertical header is taller than it is wide (the whole point of rotation).
    assert v_row > v_header_col


def test_records_clockwise_for_tbrl_and_counterclockwise_for_btlr():
    """
    "records a +90° clockwise rotation for tbRl and −90° counterclockwise for btLr"
    """
    clockwise = layout_table(
        table(((cell(HEADER, text_direction="tbRl"), cell("x")),))
    )
    counterclockwise = layout_table(
        table(((cell(HEADER, text_direction="btLr"), cell("x")),))
    )

    clockwise_cell = clockwise.rows[0].cells[0]
    counterclockwise_cell = counterclockwise.rows[0].cells[0]
    assert clockwise_cell.rotation is not None
    assert clockwise_cell.rotation.angle == close(math.pi / 2, 6)
    assert counterclockwise_cell.rotation is not None
    assert counterclockwise_cell.rotation.angle == close(-math.pi / 2, 6)
    # A plain horizontal cell carries no rotation.
    assert clockwise.rows[0].cells[1].rotation is None


def test_preserves_paragraph_shading_para_decor_on_a_rotated_cells_paragraph():
    """
    "preserves paragraph shading (paraDecor) on a rotated cell's paragraph"
    """
    shaded = Paragraph(
        id=fresh(),
        revision=0,
        runs=(Run(text=HEADER, style=CHAR),),
        style=replace(PARA, shading="#ffe082"),
    )
    t = TableBlock(
        id=fresh(),
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id=fresh(), blocks=(shaded,), text_direction="tbRl"),
                    cell("x"),
                )
            ),
        ),
    )
    placed = layout_table(t).rows[0].cells[0]
    # The shading box survives into the local-frame placed paragraph (it paints
    # under the cell's rotation transform).
    assert placed.blocks[0].para_decor is not None
    assert placed.blocks[0].para_decor.shading == "#ffe082"


def test_places_the_rotation_origin_on_the_cells_inner_edge():
    """
    "places the rotation origin on the cell's inner edge"
    """
    t = layout_table(table(((cell(HEADER, text_direction="tbRl"), cell("x")),)))
    c = t.rows[0].cells[0]
    assert c.rotation is not None
    rot = c.rotation
    # tbRl anchors the TOP-RIGHT inner corner: origin y is at the cell top, origin x
    # is at/inside the cell's right edge.
    assert rot.origin_y >= c.y
    assert rot.origin_x <= c.x + c.width + 0.01
    assert rot.origin_x > c.x


# ---------------------------------------------------------------------------


class Built(NamedTuple):

    tree: LayoutTree
    cell: PlacedTableCell
    para_id: str


def build(direction: Literal["tbRl", "btLr"]) -> Built:
    t = table(((cell(HEADER, text_direction=direction), cell("alpha")),), "autofitContents")
    tree = create_layout_engine().layout(doc((t,)))
    placed: PlacedTableCell | None = None
    for pg in tree.pages:
        for pb in pg.blocks:
            if pb.table is not None:
                placed = pb.table.rows[0].cells[0]
    assert placed is not None, "cell not placed"
    return Built(tree=tree, cell=placed, para_id=t.rows[0].cells[0].blocks[0].id)  # type: ignore[union-attr]


def test_places_the_caret_for_offset_0_inside_the_rotated_cell_box():
    """
    "places the caret for offset 0 inside the rotated cell box"
    """
    for direction in ("tbRl", "btLr"):
        built = build(direction)
        c = built.cell
        r = caret_rect(built.tree, DocPosition(block_id=built.para_id, offset=0))
        assert r is not None
        # The caret's center is the insertion point - it must land inside the cell box
        # (the 2px reference bar is centered on it, so it may straddle the edge by half a
        # line height). The caret carries the cell angle so the painter rotates the bar
        # about its center to follow the text (a horizontal bar across the column).
        cx = r.x
        cy = r.y + r.height / 2
        assert cx >= c.x - 1
        assert cx <= c.x + c.width + 1
        assert cy >= c.y - 1
        assert cy <= c.y + c.height + 1
        # The bar inherits the cell's ±90° rotation (was forced upright before).
        expected_angle = math.pi / 2 if direction == "tbRl" else -math.pi / 2
        assert r.angle == close(expected_angle, 6)


def test_leaves_a_horizontal_cells_caret_unrotated_no_angle():
    """
    "leaves a horizontal cell's caret unrotated (no angle)"
    """
    t = table(((cell("plain"), cell("alpha")),), "autofitContents")
    tree = create_layout_engine().layout(doc((t,)))
    para_id = t.rows[0].cells[0].blocks[0].id  # type: ignore[union-attr]
    r = caret_rect(tree, DocPosition(block_id=para_id, offset=0))
    assert r is not None
    assert (r.angle if r.angle is not None else 0) == 0


def test_hit_tests_a_click_in_the_rotated_cell_back_to_its_own_paragraph():
    """
    "hit-tests a click in the rotated cell back to its own paragraph"
    """
    built = build("tbRl")
    c = built.cell
    pos = hit_test(built.tree, 0, c.x + c.width / 2, c.y + c.height / 2)
    assert pos is not None
    assert pos.block_id == built.para_id


def test_keeps_a_rotated_selections_highlight_rects_within_the_cell_box_tbrl_and_btlr():
    """
    "keeps a rotated selection's highlight rects within the cell box (tbRl & btLr)"
    """
    for direction in ("tbRl", "btLr"):
        built = build(direction)
        c = built.cell
        rects = selection_rects(
            built.tree,
            DocSelection(
                anchor=DocPosition(block_id=built.para_id, offset=0),

                focus=DocPosition(block_id=built.para_id, offset=u16_len(HEADER)),
            ),
        )
        assert len(rects) > 0
        # Each highlight rect (mapped local→page through the rotation) stays inside
        # the placed cell box, give or take a pixel of rounding.
        for r in rects:
            assert r.x >= c.x - 1
            assert r.x + r.width <= c.x + c.width + 1
            assert r.y >= c.y - 1
            assert r.y + r.height <= c.y + c.height + 1


def test_maps_the_caret_down_the_column_as_the_offset_advances_tbrl_reads_top_to_bottom():
    """
    "maps the caret DOWN the column as the offset advances (tbRl reads top→bottom)"
    """
    built = build("tbRl")
    first = caret_rect(built.tree, DocPosition(block_id=built.para_id, offset=1))
    later = caret_rect(built.tree, DocPosition(block_id=built.para_id, offset=u16_len(HEADER)))
    assert first is not None
    assert later is not None
    # tbRl maps the text-advance axis to page-y, so a later offset sits lower.
    assert later.y > first.y
