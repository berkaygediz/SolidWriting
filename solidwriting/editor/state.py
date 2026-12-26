# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Data records shared by the editor runtime, commands and undo."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from solidwriting.model.document import Document, Paragraph
from solidwriting.model.ops import Op
from solidwriting.model.position import DocSelection

__all__ = [
    "CellCoord",
    "CellSelection",
    "Command",
    "EditMode",
    "EditorState",
    "Transaction",
    "TransactionOrigin",
]


@dataclass(frozen=True, slots=True)
class CellCoord:

    row: int
    col: int


@dataclass(frozen=True, slots=True)
class CellSelection:
    """
    A rectangular block of table cells selected by dragging across them, in GRID
    coordinates (span-aware; see shared/table_grid). Drives merge and the Borders &
    Shading editor. Distinct from the text ``selection`` - only one is active at a
    time. Body tables only for now.
    """

    table_id: str
    anchor: CellCoord
    focus: CellCoord


EditMode = Literal["edit", "suggest", "view"]


@dataclass(frozen=True, slots=True)
class EditorState:

    doc: Document
    selection: DocSelection | None
    # Active rectangular table-cell selection, if any (suppresses text selection).
    cell_selection: CellSelection | None = None
    # Style toggled at a collapsed caret - applied to the NEXT typed text and
    # dropped when the caret moves (OOXML behavior).
    pending_style: Mapping[str, Any] | None = None
    # The paragraph the most recent local edit produced at the caret, when the
    # runtime still has it. Commands use it to avoid rebuilding the whole
    # paragraph index for an id that was just created (Enter's new tail).
    focus_block: Paragraph | None = None


TransactionOrigin = Literal[
    "typing",  # coalesces into one undo step
    "command",
    "paste",
    "transient",  # IME composition preview - bypasses the undo stack
    "undo",
    "redo",
]


@dataclass(frozen=True, slots=True)
class Transaction:

    ops: list[Op]
    selection_after: DocSelection | None
    origin: TransactionOrigin


Command = Callable[[EditorState], Transaction | None]
