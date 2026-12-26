# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table grid geometry and cell addressing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

from solidwriting.model.document import TableRow

if TYPE_CHECKING:
    from solidwriting.model.document import TableBlock, TableCell

__all__ = [
    "GridSlot",
    "TableGrid",
    "GridRect",
    "GridOrigin",
    "build_table_grid",
    "normalize_rect",
    "cells_in_rect",
    "grid_origin_of_cell",
    "merge_rows",
    "unmerge_rows",
    "rebuild_rows",
    "SplitPlan",
    "split_rows",
    "DeleteMode",
    "delete_cells",
]


@dataclass(frozen=True, slots=True)
class GridSlot:

    cell: TableCell
    # Array indices of the OWNING cell: table.rows[ri].cells[ci].
    ri: int
    ci: int
    # Grid origin (top-left) of the owning cell.
    origin_row: int
    origin_col: int
    row_span: int
    col_span: int


@dataclass(frozen=True, slots=True)
class TableGrid:

    rows: int
    cols: int
    # slots[grid_row][grid_col] - None only for a malformed (ragged) table.
    slots: tuple[tuple[GridSlot | None, ...], ...]
    # The source rows the grid was built from, index-aligned with the slots.
    # Rebuilders carry their props and row gaps back onto rebuilt rows.
    source_rows: tuple[TableRow, ...] = ()


@dataclass(frozen=True, slots=True)
class GridRect:

    r0: int
    c0: int
    r1: int
    c1: int


@dataclass(frozen=True, slots=True)
class GridOrigin:

    row: int
    col: int


def _grid_column_count(t: TableBlock) -> int:
    """
    The table's true grid-column count: the widest row measured in GRID columns,
    not cells - colSpan widens a cell and a rowSpan from an earlier row leaves a
    hole that this row's cells shift past (HTML table model).
    """
    max_cols = 1
    rows_remaining: list[int] = []
    for row in t.rows:
        # A leading row gap still spends grid columns - cells start after it.
        col = max(0, row.grid_before or 0)
        for cell in row.cells:
            while col < len(rows_remaining) and rows_remaining[col] > 0:
                col += 1
            span = max(1, cell.col_span if cell.col_span is not None else 1)
            row_span = max(1, cell.row_span if cell.row_span is not None else 1)
            if row_span > 1:
                for k in range(span):
                    index = col + k
                    while len(rows_remaining) <= index:
                        rows_remaining.append(0)
                    rows_remaining[index] = row_span
            col += span
        # And a trailing row gap extends the row's coverage across the grid.
        col += max(0, row.grid_after or 0)
        max_cols = max(max_cols, col)
        for c in range(len(rows_remaining)):
            if rows_remaining[c] > 0:
                rows_remaining[c] -= 1
    return max_cols


def build_table_grid(t: TableBlock) -> TableGrid:
    cols = _grid_column_count(t)
    rows = len(t.rows)
    slots: list[list[GridSlot | None]] = [[None] * cols for _ in range(rows)]
    for ri in range(rows):
        # A leading row gap still spends grid columns - cells start after it.
        col = max(0, t.rows[ri].grid_before or 0)
        cells = t.rows[ri].cells
        for ci, cell in enumerate(cells):
            # Skip columns already claimed by a rowSpan from an earlier row.
            while col < cols and slots[ri][col] is not None:
                col += 1
            if col >= cols:
                break  # ragged overflow - drop the rest
            col_span = max(1, cell.col_span if cell.col_span is not None else 1)
            row_span = max(1, cell.row_span if cell.row_span is not None else 1)
            slot = GridSlot(
                cell=cell,
                ri=ri,
                ci=ci,
                origin_row=ri,
                origin_col=col,
                row_span=row_span,
                col_span=col_span,
            )
            for r in range(row_span):
                if ri + r >= rows:
                    break
                for c in range(col_span):
                    if col + c >= cols:
                        break
                    slots[ri + r][col + c] = slot
            col += col_span
    return TableGrid(
        rows=rows,
        cols=cols,
        slots=tuple(tuple(row) for row in slots),
        source_rows=t.rows,
    )


def _clamp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, value))


def _rebuilt_row(grid: TableGrid, cells: list[TableCell], src_r: int | None) -> TableRow:
    """Rebuild a row keeping the source row's props and gaps when known."""

    src = grid.source_rows[src_r] if src_r is not None and src_r < len(grid.source_rows) else None
    if src is not None:
        return replace(src, cells=tuple(cells))
    return TableRow(cells=tuple(cells))


def normalize_rect(grid: TableGrid, rect: GridRect) -> GridRect:
    r0 = _clamp(rect.r0, 0, grid.rows - 1)
    r1 = _clamp(rect.r1, 0, grid.rows - 1)
    c0 = _clamp(rect.c0, 0, grid.cols - 1)
    c1 = _clamp(rect.c1, 0, grid.cols - 1)
    if r1 < r0:
        r0, r1 = r1, r0
    if c1 < c0:
        c0, c1 = c1, c0
    # Iterates to a fixed point (one expansion can expose another straddling cell).
    while True:
        grew = False
        r = r0
        while r <= r1:
            c = c0
            while c <= c1:
                slot = grid.slots[r][c]
                if slot is not None:
                    if slot.origin_row < r0:
                        r0 = slot.origin_row
                        grew = True
                    if slot.origin_col < c0:
                        c0 = slot.origin_col
                        grew = True
                    if slot.origin_row + slot.row_span - 1 > r1:
                        r1 = slot.origin_row + slot.row_span - 1
                        grew = True
                    if slot.origin_col + slot.col_span - 1 > c1:
                        c1 = slot.origin_col + slot.col_span - 1
                        grew = True
                c += 1
            r += 1
        if not grew:
            break
    return GridRect(r0=r0, c0=c0, r1=r1, c1=c1)


def cells_in_rect(grid: TableGrid, rect: GridRect) -> tuple[GridSlot, ...]:
    seen: set[int] = set()  
    out: list[GridSlot] = []
    for r in range(rect.r0, rect.r1 + 1):
        for c in range(rect.c0, rect.c1 + 1):
            slot = grid.slots[r][c]
            if slot is None or id(slot.cell) in seen:
                continue
            seen.add(id(slot.cell))
            out.append(slot)
    return tuple(out)


def grid_origin_of_cell(grid: TableGrid, ri: int, ci: int) -> GridOrigin | None:
    for r in range(grid.rows):
        for c in range(grid.cols):
            slot = grid.slots[r][c]
            if slot is not None and slot.ri == ri and slot.ci == ci:
                if slot.origin_row == r and slot.origin_col == c:
                    return GridOrigin(row=r, col=c)
    return None


def merge_rows(grid: TableGrid, rect: GridRect, merged: TableCell) -> tuple[TableRow, ...]:
    out: list[TableRow] = []
    for r in range(grid.rows):
        cells: list[TableCell] = []
        for c in range(grid.cols):
            slot = grid.slots[r][c]
            if slot is None or slot.origin_row != r or slot.origin_col != c:
                continue  # emit each cell once, at its origin
            in_rect = (
                slot.origin_row >= rect.r0
                and slot.origin_row <= rect.r1
                and slot.origin_col >= rect.c0
                and slot.origin_col <= rect.c1
            )
            if in_rect:
                if r == rect.r0 and c == rect.c0:
                    cells.append(merged)
            else:
                cells.append(slot.cell)
        out.append(_rebuilt_row(grid, cells, r))
    return tuple(out)


def unmerge_rows(
    grid: TableGrid,
    origin_row: int,
    origin_col: int,
    top_left: TableCell,
    make_empty: Callable[[], TableCell],
) -> tuple[TableRow, ...]:
    target: TableCell | None = None
    if 0 <= origin_row < grid.rows and 0 <= origin_col < grid.cols:
        slot = grid.slots[origin_row][origin_col]
        target = slot.cell if slot is not None else None
    out: list[TableRow] = []
    for r in range(grid.rows):
        cells: list[TableCell] = []
        for c in range(grid.cols):
            slot = grid.slots[r][c]
            if slot is None:
                continue
            if slot.cell is target:
                cells.append(top_left if r == origin_row and c == origin_col else make_empty())
            elif slot.origin_row == r and slot.origin_col == c:
                cells.append(slot.cell)
        out.append(_rebuilt_row(grid, cells, r))
    return tuple(out)


def rebuild_rows(
    grid: TableGrid, map_cell: Callable[[TableCell, GridSlot], TableCell]
) -> tuple[TableRow, ...]:
    out: list[TableRow] = []
    for r in range(grid.rows):
        cells: list[TableCell] = []
        for c in range(grid.cols):
            slot = grid.slots[r][c]
            if slot is None or slot.origin_row != r or slot.origin_col != c:
                continue
            cells.append(map_cell(slot.cell, slot))
        out.append(_rebuilt_row(grid, cells, r))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class SplitPlan:
    """
    What ``split_rows`` did: the rebuilt rows, plus ``col_insert`` - the grid
    columns the split ADDED inside the target rectangle. The caller re-carves
    ``col_fractions`` with it (the old region's width, shared equally by the
    region's new columns) so the table's physical width survives.
    """

    rows: tuple[TableRow, ...]
    col_insert: int


def _split_sizes(total: int, parts: int) -> tuple[int, ...]:
    """
    As-equal-as-possible POSITIVE sizes summing to ``total``; needs
    ``total >= parts`` so every piece keeps at least one grid slot.
    """
    base, rem = divmod(total, parts)
    return tuple(base + 1 if i < rem else base for i in range(parts))


def _fill_slot(
    mat: list[list[TableCell | None]],
    origins: dict[int, tuple[int, int]],
    cell: TableCell,
    r0: int,
    c0: int,
    r1: int,
    c1: int,
) -> bool:
    """
    Lay ``cell`` over the inclusive rectangle in ``mat``, remembering its
    origin. False on a clash with an already-placed cell or an out-of-grid
    rectangle - a torn layout is reported, never silently written.
    """
    if r0 < 0 or c0 < 0 or r1 > len(mat) - 1 or c1 > (len(mat[0]) if mat else -1) - 1:
        return False
    for r in range(r0, r1 + 1):
        row = mat[r]
        for c in range(c0, c1 + 1):
            if row[c] is not None:
                return False
            row[c] = cell
    origins[id(cell)] = (r0, c0)
    return True


def split_rows(
    grid: TableGrid,
    rect: GridRect,
    col_out: int,
    row_out: int,
    make_empty: Callable[[TableCell], TableCell],
) -> SplitPlan | None:
    """OOXML's "Split Cells": cut EVERY cell of the normalized ``rect`` into ``col_out`` x
    ``row_out`` pieces. The top-left piece keeps the original cell (id, content, styling);
    every other piece comes from ``make_empty``.

    Each axis is decided independently:
    """
    if col_out < 1 or row_out < 1 or (col_out == 1 and row_out == 1):
        return None
    r0, r1, c0, c1 = rect.r0, rect.r1, rect.c0, rect.c1
    if r0 < 0 or c0 < 0 or r1 > grid.rows - 1 or c1 > grid.cols - 1 or r1 < r0 or c1 < c0:
        return None
    n_r = r1 - r0 + 1
    n_c = c1 - c0 + 1
    selected_ids = {id(s.cell) for s in cells_in_rect(grid, rect)}

    # --- column axis: how wide does the region become? --------------------
    # normalize_rect guarantees every cell intersecting the region lies fully
    # inside it, so each band row tiles the region and its cells want at least
    # ``col_out`` slots each.
    row_need: dict[int, int] = {}
    for r in range(r0, r1 + 1):
        seen: set[int] = set()
        need = 0
        for c in range(c0, c1 + 1):
            slot = grid.slots[r][c]
            if slot is None:
                return None
            if id(slot.cell) in seen:
                continue
            seen.add(id(slot.cell))
            need += max(slot.col_span, col_out)
        row_need[r] = need
    region_cols = max(row_need.values())
    for need in row_need.values():
        if region_cols % need:
            return None  # the band rows could not tile one shared grid

    # Left-to-right layout of the region's cells inside each band row; a cell
    # spanning band rows must land on the SAME rectangle in all of them.
    col_layout: dict[int, tuple[int, int]] = {}
    for r in range(r0, r1 + 1):
        scale = region_cols // row_need[r]
        start = c0
        seen = set()
        for c in range(c0, c1 + 1):
            slot = grid.slots[r][c]
            if slot is None:
                return None
            if id(slot.cell) in seen:
                continue
            seen.add(id(slot.cell))
            width = max(slot.col_span, col_out) * scale
            prev = col_layout.get(id(slot.cell))
            if prev is not None and prev != (start, width):
                return None
            col_layout[id(slot.cell)] = (start, width)
            start += width

    # --- row axis: how tall does the band become? (the same recipe) --------
    col_need: dict[int, int] = {}
    for c in range(c0, c1 + 1):
        seen = set()
        need = 0
        for r in range(r0, r1 + 1):
            slot = grid.slots[r][c]
            if slot is None:
                return None
            if id(slot.cell) in seen:
                continue
            seen.add(id(slot.cell))
            need += max(slot.row_span, row_out)
        col_need[c] = need
    region_rows = max(col_need.values())
    for need in col_need.values():
        if region_rows % need:
            return None

    row_layout: dict[int, tuple[int, int]] = {}
    for c in range(c0, c1 + 1):
        scale = region_rows // col_need[c]
        start = r0
        seen = set()
        for r in range(r0, r1 + 1):
            slot = grid.slots[r][c]
            if slot is None:
                return None
            if id(slot.cell) in seen:
                continue
            seen.add(id(slot.cell))
            height = max(slot.row_span, row_out) * scale
            prev = row_layout.get(id(slot.cell))
            if prev is not None and prev != (start, height):
                return None
            row_layout[id(slot.cell)] = (start, height)
            start += height

    g_col = region_cols - n_c  # >= 0: max(need) >= need of a tiling row = n_c
    g_row = region_rows - n_r
    new_rows = grid.rows + g_row
    new_cols = grid.cols + g_col
    mat: list[list[TableCell | None]] = [[None] * new_cols for _ in range(new_rows)]
    origins: dict[int, tuple[int, int]] = {}

    # --- the selected cells become pieces ---------------------------------
    for slot in cells_in_rect(grid, rect):
        x = col_layout.get(id(slot.cell))
        y = row_layout.get(id(slot.cell))
        if x is None or y is None:
            return None
        c_start, width = x
        r_start, height = y
        col_sizes = _split_sizes(width, col_out)
        row_sizes = _split_sizes(height, row_out)
        i = r_start
        for ri, h in enumerate(row_sizes):
            j = c_start
            for ci, w in enumerate(col_sizes):
                if ri == 0 and ci == 0:
                    piece = slot.cell
                else:
                    piece = make_empty(slot.cell)
                piece = replace(
                    piece,
                    col_span=w if w > 1 else None,
                    row_span=h if h > 1 else None,
                )
                if not _fill_slot(mat, origins, piece, i, j, i + h - 1, j + w - 1):
                    return None
                j += w
            i += h

    # --- everyone else stretches across the grown band, never ragged -------
    # Floor map: strictly increasing while the region only grows, so rows and
    # columns keep tiling edge to edge (telescoping spans).
    def b_col(x: int) -> int:
        if x <= c0:
            return x
        if x >= c1 + 1:
            return x + g_col
        return c0 + ((x - c0) * region_cols) // n_c

    def b_row(y: int) -> int:
        if y <= r0:
            return y
        if y >= r1 + 1:
            return y + g_row
        return r0 + ((y - r0) * region_rows) // n_r

    for r in range(grid.rows):
        for c in range(grid.cols):
            slot = grid.slots[r][c]
            if slot is None or slot.origin_row != r or slot.origin_col != c:
                continue
            if id(slot.cell) in selected_ids:
                continue  # already laid out as pieces
            nr0 = b_row(slot.origin_row)
            nr1 = b_row(slot.origin_row + slot.row_span) - 1
            nc0 = b_col(slot.origin_col)
            nc1 = b_col(slot.origin_col + slot.col_span) - 1
            if nr1 < nr0 or nc1 < nc0:
                return None
            # The rectangle it now covers is what changed: wear the new spans
            # (OOXML's neighbours stretch), keep the object when they did not.
            span_r = nr1 - nr0 + 1
            span_c = nc1 - nc0 + 1
            if span_r == slot.row_span and span_c == slot.col_span:
                stretched = slot.cell
            else:
                stretched = replace(
                    slot.cell,
                    col_span=span_c if span_c > 1 else None,
                    row_span=span_r if span_r > 1 else None,
                )
            if not _fill_slot(mat, origins, stretched, nr0, nc0, nr1, nc1):
                return None

    # --- verify the layout is whole, then emit each cell at its origin -----
    out: list[TableRow] = []
    for r in range(new_rows):
        cells: list[TableCell] = []
        for c in range(new_cols):
            cell = mat[r][c]
            if cell is None:
                return None  # torn grid - refuse instead of writing it
            if origins.get(id(cell)) == (r, c):
                cells.append(cell)
        if not cells:
            return None
        if r < r0:
            src_r: int | None = r
        elif r >= r1 + 1 + g_row:
            src_r = r - g_row
        else:
            src_r = None  # inside the grown band - no source row to preserve
        out.append(_rebuilt_row(grid, cells, src_r))
    return SplitPlan(rows=tuple(out), col_insert=g_col)


DeleteMode = Literal["shift_left", "shift_up"]


def delete_cells(
    grid: TableGrid,
    rect: GridRect,
    mode: DeleteMode,
    make_empty: Callable[[TableCell], TableCell],
) -> tuple[TableRow, ...] | None:
    """OOXML's "Delete Cells" SHIFT modes: drop every cell of the normalized ``rect`` and close
    the gap the way the dialog's radio buttons name it - ``shift_left`` pulls the band row's
    tail cells left, ``shift_up`` lifts the band column's cells that sit BELOW the pick (the
    mode names follow the direction the survivors move; OOXML labels the same two actions
    "Shift cells left" / "Shift cells up").

    The vacated slots - the tail columns of a shifted row, the bottom rows of a shifted column
    - become BLANK cells from ``make_empty`` (OOXML's grid is always full: a hole cannot be
    """
    r0, r1, c0, c1 = rect.r0, rect.r1, rect.c0, rect.c1
    if r0 < 0 or c0 < 0 or r1 > grid.rows - 1 or c1 > grid.cols - 1 or r1 < r0 or c1 < c0:
        return None
    for row in grid.slots:
        if any(slot is None for slot in row):
            return None  # ragged input - refuse instead of compounding it
    n_r = r1 - r0 + 1
    n_c = c1 - c0 + 1
    donor_slot = grid.slots[r0][c0]
    if donor_slot is None:
        return None
    donor = donor_slot.cell

    mat: list[list[TableCell | None]] = [[None] * grid.cols for _ in range(grid.rows)]
    origins: dict[int, tuple[int, int]] = {}

    for r in range(grid.rows):
        for c in range(grid.cols):
            slot = grid.slots[r][c]
            if slot is None or slot.origin_row != r or slot.origin_col != c:
                continue  # emit each cell once, at its origin
            # The normalized rect contains every cell touching it, so an
            # origin inside it means the WHOLE cell is deleted.
            if r0 <= r <= r1 and c0 <= c <= c1:
                continue
            nr, nc = r, c
            if mode == "shift_left" and r0 <= r <= r1 and c > c1:
                nc = c - n_c  # the band row's tail pulls into the gap
            elif mode == "shift_up" and r > r1 and c0 <= c <= c1:
                nr = r - n_r  # the band column's cells below lift up
            if not _fill_slot(
                mat, origins, slot.cell, nr, nc, nr + slot.row_span - 1, nc + slot.col_span - 1
            ):
                return None  # a merge crosses the shift - torn, refuse

    # OOXML's grid has no holes: every slot the shift vacated becomes a blank
    # cell (belt and braces - a survivor clash already refused above).
    for r in range(grid.rows):
        for c in range(grid.cols):
            if mat[r][c] is not None:
                continue
            blank = make_empty(donor)
            if not _fill_slot(mat, origins, blank, r, c, r, c):
                return None

    out: list[TableRow] = []
    for r in range(grid.rows):
        cells: list[TableCell] = []
        for c in range(grid.cols):
            cell = mat[r][c]
            if cell is None:
                return None  # unreachable after the fill - never write torn
            if origins.get(id(cell)) == (r, c):
                cells.append(cell)
        if not cells:
            return None
        out.append(_rebuilt_row(grid, cells, r))
    return tuple(out)
