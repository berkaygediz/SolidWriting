# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for table grid."""

from __future__ import annotations

import itertools
from dataclasses import replace

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import Paragraph, Run, TableBlock, TableCell, TableRow
from solidwriting.model.table_grid import (
    GridRect,
    build_table_grid,
    cells_in_rect,
    grid_origin_of_cell,
    merge_rows,
    normalize_rect,
    unmerge_rows,
)

_COUNTER = itertools.count()


def _cell(label: str, *, col: int | None = None, row: int | None = None) -> TableCell:
    para = Paragraph(
        id=f"p{next(_COUNTER)}",
        revision=0,
        runs=(Run(text=label, style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )
    return TableCell(
        id=f"c{next(_COUNTER)}",
        blocks=(para,),
        col_span=col,
        row_span=row,
    )


def _table(rows: list[list[TableCell]]) -> TableBlock:
    return TableBlock(
        id="t",
        revision=0,
        rows=tuple(TableRow(cells=tuple(cells)) for cells in rows),
    )


class TestBuildTableGrid:
    def test_maps_a_plain_grid_one_to_one(self) -> None:
        t = _table([[_cell("a"), _cell("b")], [_cell("c"), _cell("d")]])
        g = build_table_grid(t)
        assert [g.rows, g.cols] == [2, 2]
        slot00 = g.slots[0][0]
        assert slot00 is not None
        assert slot00.cell.blocks is not None
        slot11 = g.slots[1][1]
        assert slot11 is not None
        assert slot11.ci == 1

    def test_fills_a_col_span_across_its_columns(self) -> None:
        t = _table([[_cell("wide", col=2)], [_cell("c"), _cell("d")]])
        g = build_table_grid(t)
        assert g.cols == 2
        assert g.slots[0][0] is g.slots[0][1]  # same slot object spans both cols
        slot00 = g.slots[0][0]
        assert slot00 is not None
        assert slot00.col_span == 2

    def test_fills_row_span_shifting_later_cells_past_the_hole(self) -> None:
        # row0: [A(rowSpan2), B] ; row1: [C] - C must land in column 1, not 0.
        t = _table([[_cell("A", row=2), _cell("B")], [_cell("C")]])
        g = build_table_grid(t)
        assert g.cols == 2
        slot10 = g.slots[1][0]
        slot00 = g.slots[0][0]
        assert slot10 is not None and slot00 is not None
        assert slot10.cell is slot00.cell  # A occupies (1,0)
        slot11 = g.slots[1][1]
        assert slot11 is not None
        assert slot11.cell.blocks  # C at (1,1)
        assert slot11.origin_row == 1


class TestNormalizeRect:
    def test_expands_to_cover_straddling_merged_cell(self) -> None:
        # A spans cols 0-1 on row 0. Selecting just (0,0) must pull in (0,1).
        t = _table([[_cell("A", col=2)], [_cell("c"), _cell("d")]])
        g = build_table_grid(t)
        assert normalize_rect(g, GridRect(r0=0, c0=0, r1=0, c1=0)) == GridRect(
            r0=0, c0=0, r1=0, c1=1
        )

    def test_orders_inverted_corners_and_clamps_to_bounds(self) -> None:
        t = _table([[_cell("a"), _cell("b")], [_cell("c"), _cell("d")]])
        g = build_table_grid(t)
        assert normalize_rect(g, GridRect(r0=1, c0=1, r1=0, c1=0)) == GridRect(
            r0=0, c0=0, r1=1, c1=1
        )


class TestCellsInRect:
    def test_returns_distinct_owners_once_in_reading_order(self) -> None:
        t = _table([[_cell("A", col=2)], [_cell("c"), _cell("d")]])
        g = build_table_grid(t)
        got = cells_in_rect(g, GridRect(r0=0, c0=0, r1=1, c1=1))
        assert len(got) == 3  # A once, plus c and d


def _merged(id: str, *, col: int, row: int) -> TableCell:
    para = Paragraph(
        id="pm",
        revision=0,
        runs=(Run(text="m", style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )
    return TableCell(id=id, blocks=(para,), col_span=col, row_span=row)


class TestMergeRows:
    def test_collapses_2x2_block_into_one_spanned_cell(self) -> None:
        t = _table(
            [
                [_cell("a"), _cell("b"), _cell("x")],
                [_cell("c"), _cell("d"), _cell("y")],
            ]
        )
        g = build_table_grid(t)
        rect = normalize_rect(g, GridRect(r0=0, c0=0, r1=1, c1=1))
        rows = merge_rows(g, rect, _merged("M", col=2, row=2))
        # row0: [M(2x2), x] ; row1: [y] (cols 0-1 continue from M).
        assert [c.id for c in rows[0].cells] == ["M", t.rows[0].cells[2].id]
        assert [c.id for c in rows[1].cells] == [t.rows[1].cells[2].id]
        # Re-grid the merged result: M must own all four top-left slots.
        g2 = build_table_grid(replace(t, rows=rows))
        slot11 = g2.slots[1][1]
        assert slot11 is not None
        assert slot11.cell.id == "M"
        slot02 = g2.slots[0][2]
        assert slot02 is not None
        assert slot02.cell.id == t.rows[0].cells[2].id

    def test_round_trips_through_unmerge_rows_to_1x1_region(self) -> None:
        t = _table([[_cell("a"), _cell("b")], [_cell("c"), _cell("d")]])
        g = build_table_grid(t)
        rect = normalize_rect(g, GridRect(r0=0, c0=0, r1=1, c1=1))
        merged_rows = merge_rows(g, rect, _merged("M", col=2, row=2))
        gm = build_table_grid(replace(t, rows=merged_rows))
        empties = itertools.count()

        def make_empty() -> TableCell:
            return _cell(f"e{next(empties)}")

        origin_slot = gm.slots[0][0]
        assert origin_slot is not None
        top_left = TableCell(id="M", blocks=origin_slot.cell.blocks)
        split = unmerge_rows(gm, 0, 0, top_left, make_empty)
        # Back to a full 2x2 grid of single cells.
        gs = build_table_grid(replace(t, rows=split))
        assert [gs.rows, gs.cols] == [2, 2]
        slot00 = gs.slots[0][0]
        assert slot00 is not None
        assert slot00.cell.id == "M"
        slot11 = gs.slots[1][1]
        assert slot11 is not None
        assert slot11.col_span == 1
        assert slot11.row_span == 1


class TestGridOriginOfCell:
    def test_maps_array_indices_to_grid_origin_past_row_span_hole(self) -> None:
        t = _table([[_cell("A", row=2), _cell("B")], [_cell("C")]])
        g = build_table_grid(t)
        # C is rows[1].cells[0] but sits at grid col 1.
        origin = grid_origin_of_cell(g, 1, 0)
        assert origin is not None
        assert (origin.row, origin.col) == (1, 1)
