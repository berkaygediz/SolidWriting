# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Pure guide, ghost, and handle records shared by input and rendering."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ColumnGuide:
    """A column-resize hover guide on one page."""

    page_index: int
    x: float
    y: float
    height: float


@dataclass(frozen=True, slots=True)
class RowGuide:
    """A row-resize hover guide on one page."""

    page_index: int
    y: float
    x: float
    width: float


@dataclass(frozen=True, slots=True)
class TableMoveGhost:
    """A translucent table-move preview rectangle with grid lines."""

    x: float
    y: float
    width: float
    height: float
    col_lines: tuple[float, ...] = ()
    row_lines: tuple[float, ...] = ()


@dataclass(frozen=True, slots=True)
class TableMoveHandle:
    """A table-move handle on one page, optionally showing a ghost."""

    page_index: int
    x: float
    y: float
    width: float
    height: float
    ghost: TableMoveGhost | None = None
    cursor: str = "move"
