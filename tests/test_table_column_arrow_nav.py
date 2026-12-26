# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Up/Down inside a table cell walks the column, not reading order.

The ordinary line step moves one line entry in document order, and cell lines
are indexed ``row → cell → block → line``, so ArrowDown from the last line of
cell (r, c) lands on the first line of cell (r, c+1). OOXML keeps the caret in
its column there, and this implementation deliberately deviates:

Measurement: same autouse fixture as ``test_input_selection_controller`` (the
deterministic metrics shim): the content box starts at x = 96, so ``goal_x``
96 is the left edge of every line and every returned offset is UTF-16 0.
``Harness`` and ``para`` are re-used from that module, so the controller test
below drives the REAL ``create_selection_controller`` over a real layout tree."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Literal

import pytest
from test_input_selection_controller import Harness, para

from solidwriting.layout.geometry import position_in_table_column, position_on_adjacent_line
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import TableBlock, TableCell, TableRow
from solidwriting.model.position import DocPosition

#: The deterministic content-box left edge - the ``goal_x`` every step takes.
LEFT = 96.0


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """Pin the deterministic metrics context (same contract as the source
    module's autouse fixture) and restore the process-wide one after."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


def _cell(cell_id: str, text: str) -> TableCell:
    """One cell holding a single short (single-line) paragraph."""
    return TableCell(id=cell_id, blocks=(para(f"{cell_id}-p", text),))


def _table() -> TableBlock:
    """A 2x2 grid - four cells, one line each, reading order r0c0 → r1c1."""
    return TableBlock(
        id="t",
        revision=0,
        rows=(
            TableRow(cells=(_cell("r0c0", "a"), _cell("r0c1", "b"))),
            TableRow(cells=(_cell("r1c0", "c"), _cell("r1c1", "d"))),
        ),
    )


def _harness() -> Harness:
    """``p0`` before the table and ``p1`` after it - the two exit targets.

    The index the engine builds walks the blocks in document order, so its
    line entries are: ``p0``, ``r0c0``, ``r0c1``, ``r1c0``, ``r1c1``, ``p1``.
    """
    return Harness((para("p0", "before"), _table(), para("p1", "after")))


def test_position_in_table_column_walks_cells() -> None:
    """Position in table column walks cells."""
    tree = _harness().tree

    def step(block_id: str, direction: Literal["up", "down"]) -> str | None:
        nxt = position_in_table_column(
            tree, DocPosition(block_id=block_id, offset=0), direction, LEFT
        )
        return None if nxt is None else nxt.block_id

    # Down the column - NOT across to the next cell in reading order.
    assert step("r0c0-p", "down") == "r1c0-p"
    assert step("r0c1-p", "down") == "r1c1-p"
    # …and back up it.
    assert step("r1c0-p", "up") == "r0c0-p"
    assert step("r1c1-p", "up") == "r0c1-p"
    # Last row → exit below the table; first row → exit above it.
    assert step("r1c0-p", "down") == "p1"
    assert step("r1c1-p", "down") == "p1"
    assert step("r0c0-p", "up") == "p0"
    assert step("r0c1-p", "up") == "p0"

    assert step("p0", "down") is None
    assert step("p1", "up") is None

    # line of r0c0 lands on the FIRST line of r0c1 - the reading-order hop.
    faithful = position_on_adjacent_line(
        tree, DocPosition(block_id="r0c0-p", offset=0), "down", LEFT
    )
    assert faithful is not None and faithful.block_id == "r0c1-p"


def test_arrow_keys_walk_the_table_column() -> None:
    """The controller route (``solidwriting.input.selection_controller`` ArrowUp/ArrowDown,
): ask ``position_in_table_column`` first, fall back to
    ``position_on_adjacent_line`` only when it answers ``None``."""
    h = _harness()
    h.set_sel("r0c0-p", 0)

    def focus() -> str:
        assert h.selection is not None
        return h.selection.focus.block_id

    # Inside the cell: column steps.
    assert h.key("ArrowDown").prevented_default
    assert focus() == "r1c0-p"
    assert h.key("ArrowUp").prevented_default
    assert focus() == "r0c0-p"

    # Last row → the caret leaves the table downward…
    h.key("ArrowDown")  # r0c0-p → r1c0-p
    h.key("ArrowDown")  # → p1
    assert focus() == "p1"


    # so the fallback runs): the previous line in READING order is r1c1.
    h.key("ArrowUp")
    assert focus() == "r1c1-p"
    # Back inside the cell now: the column rule applies again (r1c1 → r0c1),

    h.key("ArrowUp")
    assert focus() == "r0c1-p"
    # First row → exits above the table onto p0…
    h.key("ArrowUp")
    assert focus() == "p0"

    # guard), while the key is still consumed.
    assert h.key("ArrowUp").prevented_default
    assert focus() == "p0"
