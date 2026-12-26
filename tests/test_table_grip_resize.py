# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table grip resize + table move commits (the host side of both pointer seams).

``EditorApp._end_column_drag`` / ``_end_row_drag`` are the ``deps.end_column_drag``
/ ``end_row_drag`` seams wired in ``create_selection_controller``: they turn the
release position into ONE undoable transaction. The corner move handle
follows the same split through ``_end_table_move`` - drop index first, then the
reorder command. The methods only touch
``self.runtime.doc`` / ``self.runtime.dispatch``, so a bare namespace stands in
for the app (the dispatch records the Command; the command is then applied to a
minimal state to read the ops back - every commit in this feature must be
revertible by a single Ctrl+Z)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from solidwriting.editor.commands import resize_table_corner_cmd
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import (
    ColumnBoundaryHit,
    RowBoundaryHit,
    TableCornerHit,
)
from solidwriting.layout.layout_tree import PlacedBlock
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    PageMargins,
    Paragraph,
    RowHeight,
    RowProps,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import apply_op, effective_fractions
from solidwriting.model.sample_doc import sample_doc
from solidwriting.ui.main_window import EditorApp


def _app() -> tuple[Any, list[Any]]:
    doc = sample_doc()
    dispatched: list[Any] = []
    app = EditorApp.__new__(EditorApp)
    app.runtime = SimpleNamespace(  # type: ignore[attr-defined]
        doc=doc, dispatch=dispatched.append
    )
    return app, dispatched


def _ops(command: Any) -> list[Any]:
    """Apply a dispatched Command to a minimal state and read its ops back."""
    tx = command(SimpleNamespace(selection=None))
    assert tx is not None
    return list(tx.ops)


def _col_hit(table_id: str, **over: object) -> ColumnBoundaryHit:
    base: dict[str, object] = dict(
        table_id=table_id,
        boundary_index=0,
        x=250.0,  # edge at 150px into a 300px grid (table_x 100)
        table_x=100.0,
        table_width=300.0,
        page_index=0,
        table_y=50.0,
        table_height=60.0,
        col_widths=(150.0, 150.0),
        bidi_visual=False,
    )
    base.update(over)
    return ColumnBoundaryHit(**base)  # type: ignore[arg-type]


def test_a_column_drag_commits_the_two_bordering_widths_with_the_total_kept() -> None:
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    app._end_column_drag(_col_hit(table.id), 280.0)  # +30px right
    assert len(dispatched) == 1
    ops = _ops(dispatched[0])
    assert len(ops) == 1 and ops[0].type == "setTableColFractions"
    fractions = ops[0].fractions
    # The boundary moved +30 in a 300px grid: col0 150->180, col1 150->120,
    # and the FRACTIONS must sum to 1 (the table keeps its total width).
    assert abs(fractions[0] - 0.6) < 1e-9
    assert abs(fractions[1] - 0.4) < 1e-9
    assert abs(sum(fractions) - 1.0) < 1e-9


def test_a_bidi_visual_drag_flips_the_delta_sign() -> None:
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    # Rightward drag under w:bidiVisual SHRINKS the model column left of the
    # boundary (the grid paints mirrored) - col0 150->120, not 180.
    app._end_column_drag(_col_hit(table.id, bidi_visual=True), 280.0)
    ops = _ops(dispatched[0])
    fractions = ops[0].fractions
    assert abs(fractions[0] - 0.4) < 1e-9
    assert abs(fractions[1] - 0.6) < 1e-9


def test_a_drag_on_an_autofit_table_freezes_to_fixed_in_the_same_op() -> None:
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(
        b
        for b in doc.blocks
        if isinstance(b, TableBlock) and b.width_mode in ("autofitContents", "autofitWindow")
    )
    app._end_column_drag(_col_hit(table.id), 280.0)
    ops = _ops(dispatched[0])
    types = [op.type for op in ops]
    # One transaction: the freeze (fractions) AND the mode switch, so one undo
    # reverts both (set_table_width_mode_cmd's freeze_fractions contract).
    assert types == ["setTableColFractions", "setTableWidthMode"]
    assert ops[1].mode == "fixed"
    assert abs(sum(ops[0].fractions) - 1.0) < 1e-9


def test_a_row_drag_sets_that_rows_height_to_the_dragged_edge() -> None:
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock) and b.rows)
    row_index = 0
    hit = RowBoundaryHit(
        table_id=table.id,
        row_index=row_index,
        y=140.0,  # rendered edge
        row_top=100.0,  # gives a rendered height of 40
        page_index=0,
        table_x=100.0,
        table_width=300.0,
    )
    app._end_row_drag(hit, 165.0)  # +25px down
    ops = _ops(dispatched[0])
    assert len(ops) == 1 and ops[0].type == "setRowHeight"
    height = ops[0].height
    assert isinstance(height, RowHeight)
    assert height.value == 65.0  # 40 + 25
    assert height.rule in ("atLeast", "exact")  # the row's own rule is kept


def test_an_out_of_range_column_boundary_commits_nothing() -> None:
    app, dispatched = _app()
    app._end_column_drag(_col_hit("no-such-table", boundary_index=9), 280.0)
    # boundary past the grid (ci+1 out of range): the guard fires BEFORE any
    # dispatch, so no transaction (and no undo entry) is created.
    assert dispatched == []


def test_an_interior_drag_touches_neither_the_mode_nor_the_preferred_width() -> None:
    # Regression guard for the outer branch: an interior boundary still
    # redistributes the same total and writes nothing else - no w:tblW, no
    # w:tblLayout - so the table keeps spanning exactly what it spanned.
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    app._end_column_drag(_col_hit(table.id), 280.0)  # +30px interior shift
    ops = _ops(dispatched[0])
    assert [op.type for op in ops] == ["setTableColFractions"]
    assert abs(sum(ops[0].fractions) - 1.0) < 1e-9


def test_the_outer_right_border_resizes_the_whole_table_and_writes_its_width() -> None:
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    # The table's RIGHT border (outer="end", sentinel boundary_index=-1) dragged
    # +60px: the WHOLE grid grows, so the new total must be written as the
    # preferred px width - a fixed table without one snaps back to the content
    # span on the next layout (engine resolve_table_width(pref=None)).
    app._end_column_drag(
        _col_hit(table.id, outer="end", boundary_index=-1, x=400.0), 460.0
    )
    assert len(dispatched) == 1
    ops = _ops(dispatched[0])
    assert [op.type for op in ops] == [
        "setTableColFractions",
        "setTablePreferredWidth",
    ]
    assert ops[1].width.type == "px"
    assert ops[1].width.value == 360.0  # 300px grid + the 60px drag
    fractions = ops[0].fractions
    assert abs(sum(fractions) - 1.0) < 1e-9
    # The column TOUCHING the border (the last one, LTR) absorbs the delta, the
    # other keeps its width - so every other column stays put on screen.
    assert abs(fractions[0] - 150.0 / 360.0) < 1e-9
    assert abs(fractions[1] - 210.0 / 360.0) < 1e-9


def test_an_outer_border_drag_never_crosses_the_page_edge() -> None:
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    app._end_column_drag(
        _col_hit(table.id, outer="end", boundary_index=-1, x=400.0), 5000.0
    )
    ops = _ops(dispatched[0])
    # page_limit = 816 (page) - 100 (table_x) = 716: the total stops there even
    # though the pointer is far past the paper - a table may bleed into the
    # margin, never off the page (the same ceiling OOXML's drag honours).
    assert ops[1].width.value == 716.0
    fractions = ops[0].fractions
    assert abs(sum(fractions) - 1.0) < 1e-9
    assert abs(fractions[0] - 150.0 / 716.0) < 1e-9  # the far column is untouched


def test_an_outer_drag_on_an_autofit_table_exits_autofit_in_the_same_op() -> None:
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(
        b
        for b in doc.blocks
        if isinstance(b, TableBlock) and b.width_mode in ("autofitContents", "autofitWindow")
    )
    app._end_column_drag(
        _col_hit(table.id, outer="end", boundary_index=-1, x=400.0), 430.0
    )
    ops = _ops(dispatched[0])
    # ONE transaction (three ops): the freeze, the mode switch back to fixed,
    # and the new total - a single Ctrl+Z restores AutoFit AND the old widths.
    assert [op.type for op in ops] == [
        "setTableColFractions",
        "setTableWidthMode",
        "setTablePreferredWidth",
    ]
    assert ops[1].mode == "fixed"
    assert ops[2].width.type == "px" and ops[2].width.value == 330.0
    assert abs(sum(ops[0].fractions) - 1.0) < 1e-9


def test_the_left_outer_edge_is_not_a_resize_grip_yet() -> None:
    # outer="start" (the left border) is never produced: the move affordance
    # shipped as the table's CORNER handle instead (see the move-handle tests
    # below), and the commit still refuses the left edge rather than resizing
    # from the wrong one (the grid is anchored there - engine _place_table).
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    app._end_column_drag(
        _col_hit(table.id, outer="start", boundary_index=-1, x=100.0), 60.0
    )
    assert dispatched == []


def test_a_row_drag_stops_at_the_page_bottom() -> None:
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock) and b.rows)
    hit = RowBoundaryHit(
        table_id=table.id,
        row_index=0,
        y=1040.0,  # rendered edge
        row_top=1000.0,  # gives a rendered height of 40
        page_index=0,
        table_x=100.0,
        table_width=300.0,
    )
    app._end_row_drag(hit, 1300.0)  # far past the page bottom
    ops = _ops(dispatched[0])
    assert len(ops) == 1 and ops[0].type == "setRowHeight"
    # page_limit = 1056 (page) - 1000 (row_top) = 56: the row may fill the rest
    # of the paper, never run off it.
    assert ops[0].height.value == 56.0


def test_the_content_floor_stops_an_interior_shrink_at_the_longest_word() -> None:
    # OOXML's autofit solve never squeezes a text column below what its longest
    # unbreakable word needs (engine _autofit_col_min_max); the interior grip
    # honours the same floor, and the preview guide clamps identically so the
    # drop never cuts the width the guide promised (preview == commit).
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    app._table_col_mins = lambda _tid: (200.0, 50.0)  # type: ignore[method-assign]
    app._end_column_drag(_col_hit(table.id), 140.0)  # raw left = 40px < floor
    ops = _ops(dispatched[0])
    fractions = ops[0].fractions
    # col0 stops at its 200px floor (not 40), col1 absorbs the difference -
    # and the total still sums to 1 (the table keeps its width).
    assert abs(fractions[0] - 200.0 / 300.0) < 1e-9
    assert abs(fractions[1] - 100.0 / 300.0) < 1e-9
    assert abs(sum(fractions) - 1.0) < 1e-9


def test_content_floors_that_already_fill_the_grid_pin_the_boundary() -> None:
    # Floors totalling more than the grid (320 > 300): clamping one side would
    # starve the other below ITS floor, so the boundary simply stays put.
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    app._table_col_mins = lambda _tid: (200.0, 120.0)  # type: ignore[method-assign]
    app._end_column_drag(_col_hit(table.id), 140.0)
    ops = _ops(dispatched[0])
    fractions = ops[0].fractions
    assert abs(fractions[0] - 0.5) < 1e-9
    assert abs(fractions[1] - 0.5) < 1e-9


def test_an_empty_floor_map_falls_back_to_the_bare_grip_minimum() -> None:
    # No floors (unknown table): the bare 12px grip floor applies, exactly the
    # pre-floor behaviour - a headless host with table_col_mins unset gets this.
    app, dispatched = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    app._table_col_mins = lambda _tid: ()  # type: ignore[method-assign]
    app._end_column_drag(_col_hit(table.id), 110.0)  # raw left = 10px < 12
    ops = _ops(dispatched[0])
    fractions = ops[0].fractions
    assert abs(fractions[0] - 12.0 / 300.0) < 1e-9
    assert abs(fractions[1] - 288.0 / 300.0) < 1e-9


def test_the_content_floor_reads_the_cells_longest_word_plus_padding() -> None:
    # Real measurement path: install a long unbreakable word in the first cell
    # and the floor for that column becomes the word's own measured width plus
    # the default cell padding (DEFAULT_CELL_MARGIN left+right = 14.4px).
    from dataclasses import replace

    from solidwriting.layout.clones import char_style_to_font
    from solidwriting.layout.metrics import measure_text_width
    from solidwriting.model.sample_doc import cell_para

    app, _ = _app()
    doc = app.runtime.doc
    table = next(b for b in doc.blocks if isinstance(b, TableBlock) and b.rows)
    para = cell_para("Unbrokenlongword", {})
    cell = replace(table.rows[0].cells[0], blocks=(para,))
    row = replace(table.rows[0], cells=(cell, *table.rows[0].cells[1:]))
    new_table = replace(table, rows=(row, *table.rows[1:]))
    app.runtime = SimpleNamespace(  # type: ignore[attr-defined]
        doc=replace(
            doc, blocks=tuple(new_table if b is table else b for b in doc.blocks)
        ),
        dispatch=[],
    )
    floors = app._table_col_mins(table.id)
    assert len(floors) == len(effective_fractions(table))
    word = measure_text_width("Unbrokenlongword", char_style_to_font(para.runs[0].style))
    assert floors[0] >= word  # word + padding lands at or above the word alone
    assert floors[0] <= word + 20.0  # ...and not wildly above it


# ---- table move handle (OOXML's top-left corner icon) -------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def _para(block_id: str, text: str) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )


def _flow() -> Document:
    """``[intro, table, middle, outro]`` - a four-block reorder playground."""
    table = TableBlock(
        id="tbl",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="f0", blocks=(_para("cell", "alpha"),)),)),),
    )
    return Document(
        section=_SECTION,
        blocks=(
            _para("intro", "first paragraph"),
            table,
            _para("middle", "second paragraph"),
            _para("outro", "third paragraph"),
        ),
    )


def _flow_app() -> tuple[Any, list[Any]]:
    """Like ``_app`` but with the flow fixture, laid out so drop positions are real."""
    dispatched: list[Any] = []
    app = EditorApp.__new__(EditorApp)
    app.runtime = SimpleNamespace(  # type: ignore[attr-defined]
        doc=_flow(), dispatch=dispatched.append
    )
    app.tree = create_layout_engine().layout(app.runtime.doc)  # type: ignore[attr-defined]
    return app, dispatched


def _placed(app: Any, block_id: str) -> PlacedBlock:
    for page in app.tree.pages:
        for block in page.blocks:
            if block.block_id == block_id:
                return block
    raise AssertionError(f"{block_id} was never laid out")


def _extent(block: PlacedBlock) -> tuple[float, float]:
    """``(top, bottom)`` read straight off the tree.

    This is an independent check of the production helper the drop index uses.
    """
    if block.table is not None:
        return (block.y, block.table.y + block.table.height)
    return (block.y, block.y + max(ln.y + ln.height for ln in block.lines))


def _center(app: Any, block_id: str) -> float:
    top, bottom = _extent(_placed(app, block_id))
    return (top + bottom) / 2.0


def _order_after(app: Any, command: Any) -> list[str]:
    """Run the dispatched command over the flow document, read the id order back."""
    tx = command(SimpleNamespace(doc=app.runtime.doc, selection=None))
    assert tx is not None, "expected a transaction"
    doc = app.runtime.doc
    for op in tx.ops:
        doc = apply_op(doc, op).doc
    return [b.id for b in doc.blocks]


def test_a_table_move_drop_lands_the_table_after_the_block_it_passed() -> None:
    app, dispatched = _flow_app()
    # Dropping on the MIDDLE paragraph's centre puts the table right behind it.
    app._end_table_move("tbl", 0, _center(app, "middle"))
    assert len(dispatched) == 1
    tx = dispatched[0](SimpleNamespace(doc=app.runtime.doc, selection=None))
    assert tx is not None
    # ONE undoable step: remove the block, re-insert it at the new slot.
    assert [op.type for op in tx.ops] == ["removeBlock", "insertBlock"]
    assert _order_after(app, dispatched[0]) == ["intro", "middle", "tbl", "outro"]


def test_a_table_move_drop_above_the_first_block_lands_first() -> None:
    app, dispatched = _flow_app()
    app._end_table_move("tbl", 0, _center(app, "intro") - 40.0)
    assert _order_after(app, dispatched[0]) == ["tbl", "intro", "middle", "outro"]


def test_a_table_move_drop_below_the_last_block_lands_last() -> None:
    app, dispatched = _flow_app()
    app._end_table_move("tbl", 0, _center(app, "outro") + 40.0)
    assert _order_after(app, dispatched[0]) == ["intro", "middle", "outro", "tbl"]


def test_a_table_move_drop_inside_its_own_slot_commits_nothing() -> None:
    # The handle is grabbed at the table's own corner, so a drag that never
    # left the table's slot must not shuffle it by one place.
    app, dispatched = _flow_app()
    app._end_table_move("tbl", 0, _placed(app, "tbl").y)
    assert len(dispatched) == 1  # the seam fired...
    tx = dispatched[0](SimpleNamespace(doc=app.runtime.doc, selection=None))
    assert tx is None  # ...but the slot did not change: nothing to undo


def test_a_move_for_a_table_the_document_never_had_dispatches_nothing() -> None:
    app, dispatched = _flow_app()
    app._end_table_move("no-such-table", 0, 500.0)
    assert dispatched == []


# ---- bottom-corner resize (the diagonal drag's host half) -------------------

_CORNER_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def _corner_table(width_mode: str | None = None) -> TableBlock:
    """A fixed 2x3 grid (cols 150+150, rows 40/50/50) - every corner commit
    assertion reads its KNOWN geometry instead of a laid-out tree."""

    def _cell(cid: str, text: str) -> TableCell:
        return TableCell(id=cid, blocks=(_para(cid, text),))

    return TableBlock(
        id="tcorner",
        revision=0,
        col_fractions=(0.5, 0.5),
        width_mode=width_mode,  # type: ignore[arg-type]
        rows=(
            TableRow(cells=(_cell("r0c0", "alpha"), _cell("r0c1", "beta"))),
            TableRow(cells=(_cell("r1c0", "gamma"), _cell("r1c1", "delta"))),
            TableRow(cells=(_cell("r2c0", "epsilon"), _cell("r2c1", "zeta"))),
        ),
    )


def _corner_app(width_mode: str | None = None) -> tuple[Any, list[Any]]:
    dispatched: list[Any] = []
    app = EditorApp.__new__(EditorApp)
    app.runtime = SimpleNamespace(  # type: ignore[attr-defined]
        doc=Document(section=_CORNER_SECTION, blocks=(_corner_table(width_mode),)),
        dispatch=dispatched.append,
    )
    return app, dispatched


def _corner_hit(table_id: str, **over: object) -> TableCornerHit:
    base: dict[str, object] = dict(
        table_id=table_id,
        page_index=0,
        corner="end",
        x=400.0,  # the painted corner: table_x 100 + grid 300
        y=190.0,  # ...and table_y 50 + height 140
        table_x=100.0,
        table_y=50.0,
        table_width=300.0,
        table_height=140.0,
        col_widths=(150.0, 150.0),
        bidi_visual=False,
        row_indices=(0, 1, 2),
        row_heights=(40.0, 50.0, 50.0),
    )
    base.update(over)
    return TableCornerHit(**base)  # type: ignore[arg-type]


def test_a_bottom_corner_drag_commits_the_grid_and_every_row_height_in_one_txn() -> None:
    # The bottom-RIGHT corner drags width AND height: the grid scales
    # ORANALLY (fractions untouched) with the new total written as the
    # preferred px width, and every row scales by the ONE height ratio -
    # all as a single undo step, exactly what the live ghost previewed.
    app, dispatched = _corner_app()
    app._end_table_corner(_corner_hit("tcorner"), 400.0, 190.0, 460.0, 220.0)
    assert len(dispatched) == 1
    ops = _ops(dispatched[0])
    assert [op.type for op in ops] == [
        "setTableColFractions",
        "setTablePreferredWidth",
        "setRowHeight",
        "setRowHeight",
        "setRowHeight",
    ]
    fractions = ops[0].fractions
    assert fractions == (0.5, 0.5)  # the pre-drag fractions ARE the scale
    assert abs(sum(fractions) - 1.0) < 1e-9
    # +60px on a 300px grid: the new total is the w:tblW so the resize sticks
    # instead of snapping back to the content span on the next layout.
    assert ops[1].width.type == "px"
    assert ops[1].width.value == 360.0
    ratio = 170.0 / 140.0  # +30px on a 140px table
    for op, old in zip(ops[2:], (40.0, 50.0, 50.0), strict=True):
        assert op.height.value == pytest.approx(old * ratio)
        assert op.height.rule == "atLeast"  # a rule-less row gains the default


def test_a_bottom_left_corner_drag_scales_the_height_only() -> None:
    # The bottom-LEFT corner is height-only: the grid is anchored at the
    # table's LEFT edge, so no width op is written at all - just the rows.
    app, dispatched = _corner_app()
    hit = _corner_hit("tcorner", corner="start", x=100.0)
    app._end_table_corner(hit, 100.0, 190.0, 100.0, 220.0)
    assert len(dispatched) == 1
    ops = _ops(dispatched[0])
    assert [op.type for op in ops] == ["setRowHeight"] * 3
    ratio = 170.0 / 140.0
    for op, old in zip(ops, (40.0, 50.0, 50.0), strict=True):
        assert op.height.value == pytest.approx(old * ratio)


def test_a_corner_drag_is_clamped_to_the_page_edge_and_the_commit_matches() -> None:
    # The drop can never land where the ghost refused to go: the border stops
    # at the paper's edge (page width - table_x = 716) and the HEIGHT stops at
    # the page bottom (1056 - table_y = 1006), same clamps the preview ran.
    app, dispatched = _corner_app()
    app._end_table_corner(
        _corner_hit("tcorner"), 400.0, 190.0, 400.0 + 1000.0, 190.0 + 2000.0
    )
    assert len(dispatched) == 1
    ops = _ops(dispatched[0])
    assert ops[1].width.value == 716.0
    ratio = 1006.0 / 140.0
    assert ops[2].height.value == pytest.approx(40.0 * ratio)


def test_a_corner_drag_clamped_back_to_the_start_commits_nothing() -> None:
    # A release the clamps pulled back onto the start position writes NO
    # transaction (and no undo entry) - resize_table_corner_cmd's None path.
    app, dispatched = _corner_app()
    app._end_table_corner(_corner_hit("tcorner"), 400.0, 190.0, 400.0, 190.0)
    assert dispatched == []


def test_an_autofit_table_freezes_to_fixed_in_the_same_corner_txn() -> None:
    # Same freeze contract the outer border grip has: the freeze (fractions),
    # the w:tblLayout switch and the resize share one Ctrl+Z.
    app, dispatched = _corner_app(width_mode="autofitContents")
    app._end_table_corner(_corner_hit("tcorner"), 400.0, 190.0, 460.0, 220.0)
    ops = _ops(dispatched[0])
    assert [op.type for op in ops] == [
        "setTableColFractions",
        "setTableWidthMode",
        "setTablePreferredWidth",
        "setRowHeight",
        "setRowHeight",
        "setRowHeight",
    ]
    assert ops[1].mode == "fixed"
    assert abs(sum(ops[0].fractions) - 1.0) < 1e-9


def test_the_corner_commit_preserves_each_rows_height_rule() -> None:
    # The row-grip contract, kept at corner scale: an exact row stays exact,
    # a rule-less row keeps the atLeast default.
    from dataclasses import replace

    app, dispatched = _corner_app()
    doc = app.runtime.doc
    table = doc.blocks[0]
    exact = TableRow(
        cells=table.rows[1].cells,
        props=RowProps(height=RowHeight(value=50.0, rule="exact")),
    )
    app.runtime = SimpleNamespace(  # type: ignore[attr-defined]
        doc=replace(doc, blocks=(replace(table, rows=(table.rows[0], exact, table.rows[2])),)),
        dispatch=dispatched.append,
    )
    app._end_table_corner(_corner_hit("tcorner"), 400.0, 190.0, 460.0, 220.0)
    ops = _ops(dispatched[0])
    heights = {op.row_index: op.height for op in ops if op.type == "setRowHeight"}
    assert heights[0].rule == "atLeast"
    assert heights[1].rule == "exact"  # the authored w:trPr rule survives
    assert heights[2].rule == "atLeast"


def test_resize_table_corner_cmd_with_nothing_to_write_is_none() -> None:
    # The no-op sentinel: all halves None builds no empty transaction, so a
    # clamped-back release dispatches nothing to undo.
    cmd = resize_table_corner_cmd("tcorner", None, None, None, None)
    assert cmd is not None
    assert cmd(SimpleNamespace(selection=None)) is None
