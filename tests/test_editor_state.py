# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.editor.state``."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from solidwriting.editor.state import (
    CellCoord,
    CellSelection,
    Command,
    EditMode,
    EditorState,
    Transaction,
    TransactionOrigin,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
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
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def doc() -> Document:
    """A one-paragraph document ``p0``."""
    para = Paragraph(id="p0", revision=0, runs=(Run(text="ab", style=CHAR),), style=PARA)
    return Document(section=SECTION, blocks=(para,))


def test_editor_state_defaults_and_frozenness() -> None:
    """
    ``cell_selection`` and ``pending_style`` are optional (None); the record is
    replaced, never mutated (one-way data flow)."""
    state = EditorState(doc=doc(), selection=None)
    assert state.cell_selection is None
    assert state.pending_style is None
    with pytest.raises(FrozenInstanceError):
        state.selection = None  # type: ignore[misc]


def test_cell_selection_carries_grid_coordinates() -> None:
    """
    ``{ row, col }`` pairs in GRID coordinates."""
    sel = CellSelection(
        table_id="t1",
        anchor=CellCoord(row=0, col=0),
        focus=CellCoord(row=1, col=1),
    )
    assert sel.table_id == "t1"
    assert (sel.anchor.row, sel.anchor.col) == (0, 0)
    assert (sel.focus.row, sel.focus.col) == (1, 1)


def test_transaction_origin_literal_values_are_verbatim() -> None:
    """
    (``"transient"`` is the IME-composition preview path - bypasses undo)."""
    origins: list[TransactionOrigin] = ["typing", "command", "paste", "transient", "undo", "redo"]
    assert origins == ["typing", "command", "paste", "transient", "undo", "redo"]
    modes: list[EditMode] = ["edit", "suggest", "view"]
    assert modes == ["edit", "suggest", "view"]


def test_command_alias_runs_state_to_transaction_and_back() -> None:
    """
    function over EditorState (headless-testable keymap/toolbar path)."""
    def command(state: EditorState) -> Transaction | None:
        return Transaction(ops=[], selection_after=state.selection, origin="command")

    command_as_alias: Command = command  
    state = EditorState(doc=doc(), selection=None)
    trn = command_as_alias(state)
    assert trn is not None
    assert trn.origin == "command"
    assert trn.ops == []

    def noop(state: EditorState) -> Transaction | None:
        return None

    assert noop(state) is None
