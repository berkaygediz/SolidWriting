# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for editor table commands.

Covers ``mergeCellsCmd`` (rectangular merge + inverse unmerge round-trip),
``setCellsBordersCmd`` (Outside/Inside/None edge presets), ``setCellsShadingCmd``
(fill + clear), and ``toggle_list`` inside a table cell - all driven through the
rectangular ``CellSelection`` (``state.cell_selection``)."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import (
    BorderEdgeFlags,
    delete_cells_cmd,
    distribute_columns_cmd,
    distribute_rows_cmd,
    merge_cells_cmd,
    move_table_block_cmd,
    set_cells_borders_cmd,
    set_cells_shading_cmd,
    split_cells_cmd,
    toggle_list,
    unmerge_cell_cmd,
)
from solidwriting.editor.state import CellCoord, CellSelection, EditorState
from solidwriting.model.document import (
    CellBorder,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.table_grid import TableGrid, build_table_grid

# --- builders --------------------------

_n = 0

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def cell(text: str) -> TableCell:
    global _n
    cid = f"c{_n}"
    _n += 1
    pid = f"p{_n}"
    _n += 1
    return TableCell(
        id=cid,
        blocks=(
            Paragraph(id=pid, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA),
        ),
    )


SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def grid2x2() -> TableBlock:
    return TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(cells=(cell("a"), cell("b"))),
            TableRow(cells=(cell("c"), cell("d"))),
        ),
    )


def doc_with(table: TableBlock) -> Document:
    return Document(section=SECTION, blocks=(table,))


def run_cmd(state: EditorState, cmd: object) -> Document:
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "command produced no transaction"
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return doc


def sel(table_id: str, a: tuple[int, int], f: tuple[int, int]) -> CellSelection:
    return CellSelection(
        table_id=table_id,
        anchor=CellCoord(row=a[0], col=a[1]),
        focus=CellCoord(row=f[0], col=f[1]),
    )


def caret(block_id: str, offset: int) -> DocSelection:
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)




def test_merges_a_full_2x2_block_into_one_spanning_cell_carrying_all_content() -> None:
    """merges a full 2x2 block into one spanning cell carrying all content"""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 1))
    )
    doc = run_cmd(state, merge_cells_cmd())
    g = build_table_grid(doc.blocks[0])
    assert isinstance(doc.blocks[0], TableBlock)
    # One cell owns the whole grid now.
    slot00 = g.slots[0][0]
    assert slot00 is not None
    owner = slot00.cell
    assert (owner.col_span, owner.row_span) == (2, 2)
    slot11 = g.slots[1][1]
    assert slot11 is not None
    assert slot11.cell is owner
    texts = [
        "".join(r.text for r in b.runs) if isinstance(b, Paragraph) else ""
        for b in owner.blocks
    ]
    assert texts == ["a", "b", "c", "d"]


def test_merges_a_vertical_pair_row_span_and_empties_the_covered_row_s_column() -> None:
    """merges a vertical pair (rowSpan) and empties the covered row's column"""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 0))
    )
    doc = run_cmd(state, merge_cells_cmd())
    t = doc.blocks[0]
    assert isinstance(t, TableBlock)
    g = build_table_grid(t)
    slot10 = g.slots[1][0]
    slot00 = g.slots[0][0]
    assert slot10 is not None and slot00 is not None
    assert slot10.cell is slot00.cell  # col 0 continues down
    assert slot00.row_span == 2
    assert slot00.col_span == 1  
    # row 1 now has just its column-1 cell.
    assert len(t.rows[1].cells) == 1


def test_is_a_no_op_for_a_single_cell_selection() -> None:
    """is a no-op for a single-cell selection"""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    assert merge_cells_cmd()(state) is None


# --- -------------------

BLUE = CellBorder(color="#0000ff", width_px=1)


def grid3x3() -> TableBlock:
    return TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(cells=(cell("a"), cell("b"), cell("c"))),
            TableRow(cells=(cell("d"), cell("e"), cell("f"))),
            TableRow(cells=(cell("g"), cell("h"), cell("i"))),
        ),
    )


def table_of(doc: Document) -> TableBlock:
    block = doc.blocks[0]
    assert isinstance(block, TableBlock)
    return block


def grid_of(doc: Document) -> TableGrid:
    return build_table_grid(table_of(doc))




def test_outside_applies_only_to_the_perimeter_edges_of_the_2x2_selection() -> None:
    """Outside applies only to the perimeter edges of the 2x2 selection"""
    table = grid3x3()
    edges = BorderEdgeFlags(top=True, right=True, bottom=True, left=True)  # Outside
    doc = run_cmd(
        EditorState(
            doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 1))
        ),
        set_cells_borders_cmd(BLUE, edges),
    )
    rows = table_of(doc).rows
    # (0,0): outer top + outer left, NOT right/bottom (interior)
    tl = rows[0].cells[0]
    assert tl.borders is not None
    assert tl.borders.top is not None and tl.borders.top.color == "#0000ff"
    assert tl.borders.left is not None and tl.borders.left.color == "#0000ff"
    assert tl.borders.right is None
    assert tl.borders.bottom is None
    # (1,1): outer right + outer bottom only
    br = rows[1].cells[1]
    assert br.borders is not None
    assert br.borders.right is not None and br.borders.right.color == "#0000ff"
    assert br.borders.bottom is not None and br.borders.bottom.color == "#0000ff"
    assert br.borders.top is None
    assert br.borders.left is None
    # A cell outside the selection is untouched.
    assert rows[2].cells[2].borders is None


def test_inside_applies_only_to_the_shared_interior_edges() -> None:
    """Inside applies only to the shared interior edges"""
    table = grid3x3()
    doc = run_cmd(
        EditorState(
            doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 1))
        ),
        set_cells_borders_cmd(BLUE, BorderEdgeFlags(inside_h=True, inside_v=True)),
    )
    rows = table_of(doc).rows
    # interior edges of (0,0) are its right + bottom
    tl = rows[0].cells[0]
    assert tl.borders is not None
    assert tl.borders.right is not None and tl.borders.right.color == "#0000ff"
    assert tl.borders.bottom is not None and tl.borders.bottom.color == "#0000ff"
    assert tl.borders.top is None  # perimeter - untouched by Inside
    assert tl.borders.left is None


def test_a_none_spec_with_all_flags_clears_edges_but_keeps_explicit_borders_object() -> None:
    """None (spec=None, all flags) clears edges but keeps an explicit borders object."""
    table = grid3x3()
    all_ = BorderEdgeFlags(
        top=True, right=True, bottom=True, left=True, inside_h=True, inside_v=True
    )
    bordered = run_cmd(
        EditorState(
            doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 1))
        ),
        set_cells_borders_cmd(BLUE, all_),
    )
    cleared = run_cmd(
        EditorState(
            doc=bordered, selection=None, cell_selection=sel("t1", (0, 0), (1, 1))
        ),
        set_cells_borders_cmd(None, all_),
    )
    tl = table_of(cleared).rows[0].cells[0]
    assert tl.borders is not None  # present - suppresses the gray default grid
    assert tl.borders.top is None
    assert tl.borders.right is None




def test_fills_every_cell_in_the_range_and_clears_with_none() -> None:
    """Fills every cell in the range and clears with None."""
    table = grid3x3()
    filled = run_cmd(
        EditorState(
            doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 1))
        ),
        set_cells_shading_cmd("#ffff00"),
    )
    assert table_of(filled).rows[0].cells[0].shading == "#ffff00"
    assert table_of(filled).rows[1].cells[1].shading == "#ffff00"
    assert table_of(filled).rows[2].cells[2].shading is None  # outside the range
    cleared = run_cmd(
        EditorState(
            doc=filled, selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
        ),
        set_cells_shading_cmd(None),
    )
    assert table_of(cleared).rows[0].cells[0].shading is None




def test_toggle_list_applies_a_list_to_a_paragraph_inside_a_cell() -> None:
    """toggle_list applies a list to a paragraph inside a cell"""
    table = grid2x2()
    cell_para = table.rows[0].cells[0].blocks[0]
    pid = cell_para.id if isinstance(cell_para, Paragraph) else ""
    state = EditorState(
        doc=doc_with(table),
        selection=caret(pid, 0),
        cell_selection=None,
    )
    doc = run_cmd(state, toggle_list("bullet"))
    para = table_of(doc).rows[0].cells[0].blocks[0]
    assert isinstance(para, Paragraph)
    assert para.style.list is not None
    assert para.style.list.list_id == "bullets"
    assert doc.lists is not None and "bullets" in doc.lists  # definition materialized




def test_round_trips_a_2x2_merge_back_to_four_single_cells() -> None:
    """round-trips a 2x2 merge back to four single cells"""
    table = grid2x2()
    merged = run_cmd(
        EditorState(
            doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 1))
        ),
        merge_cells_cmd(),
    )
    split = run_cmd(
        EditorState(
            doc=merged, selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
        ),
        unmerge_cell_cmd(),
    )
    g = grid_of(split)
    assert (g.rows, g.cols) == (2, 2)
    for r in range(2):
        for c in range(2):
            slot = g.slots[r][c]
            assert slot is not None
            assert slot.col_span == 1
            assert slot.row_span == 1
    # Content stayed in the top-left.
    slot00 = g.slots[0][0]
    assert slot00 is not None
    tl = [
        "".join(r.text for r in b.runs) if isinstance(b, Paragraph) else ""
        for b in slot00.cell.blocks
    ]
    assert tl == ["a", "b", "c", "d"]


# ---- split_cells_cmd (OOXML "Split Cells…") ----------------------------------


def texts_of(c: TableCell) -> list[str]:
    return ["".join(r.text for r in b.runs) if isinstance(b, Paragraph) else "" for b in c.blocks]


def wide_cell(text: str, span: int) -> TableCell:
    """``cell(text)`` wearing a colspan - the guard fixture's merged cell."""
    return replace(cell(text), col_span=span)


def test_split_cells_cmd_grows_the_grid_by_one_column_for_a_1x1_cell() -> None:
    """splits a 1x1 cell into two columns and grows the grid inside the pick"""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    doc = run_cmd(state, split_cells_cmd())
    t = table_of(doc)
    g = build_table_grid(t)
    assert (g.rows, g.cols) == (2, 3)
    left, right = g.slots[0][0], g.slots[0][1]
    assert left is not None and right is not None
    assert left.cell is not right.cell
    assert (left.col_span, right.col_span) == (1, 1)
    # OOXML: the cell BELOW the split stretches across the new band - no ragged row.
    below0, below1 = g.slots[1][0], g.slots[1][1]
    assert below0 is not None and below1 is not None
    assert below0.cell is below1.cell and below0.col_span == 2
    # "b" rode to the third column with its identity intact.
    top_right = g.slots[0][2]
    assert top_right is not None and top_right.cell is t.rows[0].cells[2]


def test_split_cells_cmd_re_carves_col_fractions_so_the_table_width_survives() -> None:
    """re-carves col_fractions: the region's width, shared by its new columns"""
    table = replace(grid2x2(), col_fractions=(0.5, 0.5))
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    doc = run_cmd(state, split_cells_cmd())
    t = table_of(doc)
    assert t.col_fractions == (0.25, 0.25, 0.5)
    assert abs(sum(t.col_fractions or ()) - 1.0) < 1e-9


def test_split_cells_cmd_carves_up_an_existing_span_and_keeps_the_grid() -> None:
    """carves a 2-colspan cell into two cells without touching the grid size"""
    merged = run_cmd(
        EditorState(
            doc=doc_with(grid2x2()), selection=None, cell_selection=sel("t1", (0, 0), (0, 1))
        ),
        merge_cells_cmd(),
    )
    doc = run_cmd(
        EditorState(doc=merged, selection=None, cell_selection=sel("t1", (0, 0), (0, 0))),
        split_cells_cmd(),
    )
    t = table_of(doc)
    g = build_table_grid(t)
    assert (g.rows, g.cols) == (2, 2)  # pure span carving - the grid is untouched
    left, right = g.slots[0][0], g.slots[0][1]
    assert left is not None and right is not None
    assert left.cell is not right.cell
    assert (left.col_span, right.col_span) == (1, 1)
    # The merged content stayed in the top-left; the new half starts empty.
    assert texts_of(left.cell) == ["a", "b"]
    assert texts_of(right.cell) == [""]
    # The untouched second row survived.
    below = g.slots[1][0]
    assert below is not None and texts_of(below.cell) == ["c"]


def test_split_cells_cmd_grows_the_table_by_a_row_when_asked_for_two_rows() -> None:
    """splits a 1x1 cell into two rows; the neighbour beside it stretches over"""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    doc = run_cmd(state, split_cells_cmd(cols=1, rows=2))
    t = table_of(doc)
    g = build_table_grid(t)
    assert (g.rows, g.cols) == (3, 2)
    top, second = g.slots[0][0], g.slots[1][0]
    assert top is not None and second is not None
    assert top.cell is not second.cell
    # OOXML: the cell to the RIGHT of the split spans the two new rows.
    right0, right1 = g.slots[0][1], g.slots[1][1]
    assert right0 is not None and right1 is not None
    assert right0.cell is right1.cell and right0.row_span == 2
    # The old second row slid down intact.
    old_c = g.slots[2][0]
    assert old_c is not None and old_c.cell is t.rows[2].cells[0]
    assert texts_of(old_c.cell) == ["c"]


def test_split_cells_cmd_keeps_the_original_content_in_the_top_left_piece() -> None:
    """keeps content and id in the top-left piece, the rest start empty"""
    table = grid2x2()
    original_id = table.rows[0].cells[0].id
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    doc = run_cmd(state, split_cells_cmd())
    g = build_table_grid(table_of(doc))
    left, right = g.slots[0][0], g.slots[0][1]
    assert left is not None and right is not None
    assert left.cell.id == original_id  # the id followed the content
    assert texts_of(left.cell) == ["a"]
    assert texts_of(right.cell) == [""]
    assert left.cell.id != right.cell.id


def test_split_cells_cmd_splits_every_cell_of_a_multi_cell_selection() -> None:
    """splits EVERY selected cell, not just the anchor"""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 0))
    )
    doc = run_cmd(state, split_cells_cmd())
    t = table_of(doc)
    g = build_table_grid(t)
    assert (g.rows, g.cols) == (2, 3)
    pieces = [
        g.slots[r][c].cell if g.slots[r][c] is not None else None
        for r in range(2)
        for c in range(2)
    ]
    assert all(p is not None for p in pieces)
    assert len({id(p) for p in pieces}) == 4  # four distinct pieces
    # The untouched right column slid to index 2 with identity intact.
    tr0, tr1 = g.slots[0][2], g.slots[1][2]
    assert tr0 is not None and tr0.cell is t.rows[0].cells[2]
    assert tr1 is not None and tr1.cell is t.rows[1].cells[2]


def test_split_cells_cmd_works_from_a_caret_inside_a_cell() -> None:
    """works from the caret alone - the context menu's pick"""
    table = grid2x2()
    cell_para = table.rows[0].cells[0].blocks[0]
    pid = cell_para.id if isinstance(cell_para, Paragraph) else ""
    state = EditorState(doc=doc_with(table), selection=caret(pid, 0), cell_selection=None)
    doc = run_cmd(state, split_cells_cmd())
    g = build_table_grid(table_of(doc))
    assert (g.rows, g.cols) == (2, 3)


def test_split_cells_cmd_is_one_invertible_transaction() -> None:
    """emits one setTableStructure op - a single Ctrl+Z step round-trips"""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    trn = split_cells_cmd()(state)
    assert trn is not None
    assert trn.origin == "command"
    assert len(trn.ops) == 1  # one op -> one undo step
    applied = apply_op(state.doc, trn.ops[0])
    restored = table_of(apply_op(applied.doc, applied.inverse).doc)
    original = table_of(state.doc)
    # The inverse restores the structure exactly (table revision is monotonic
    # by design, so whole-document equality would be the wrong check).
    assert restored.rows == original.rows
    assert restored.col_fractions == original.col_fractions


def test_split_cells_cmd_is_a_noop_without_a_table_under_the_pick() -> None:
    """is a no-op outside a table and with no pick at all"""
    para_doc = Document(
        section=SECTION,
        blocks=(
            Paragraph(id="loose", revision=0, runs=(Run(text="hi", style=CHAR),), style=PARA),
        ),
    )
    outside = EditorState(doc=para_doc, selection=caret("loose", 0), cell_selection=None)
    assert split_cells_cmd()(outside) is None
    no_pick = EditorState(doc=doc_with(grid2x2()), selection=None, cell_selection=None)
    assert split_cells_cmd()(no_pick) is None


def test_split_cells_cmd_is_a_noop_when_asked_for_one_by_one() -> None:
    """is a no-op when asked to split into 1x1 (nothing to do)"""
    state = EditorState(
        doc=doc_with(grid2x2()), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    assert split_cells_cmd(cols=1, rows=1)(state) is None


def test_split_cells_cmd_refuses_a_selection_that_cannot_tile_one_grid() -> None:
    """refuses (None) instead of tearing a grid its pieces cannot tile"""
    # Row 0 is one 3-wide cell; row 1 is 1+2. Splitting EVERY cell into 2
    # columns wants 3 slots in one band row and 4 in the other - no shared
    # grid exists, so the command must decline rather than write a torn table.
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(cells=(wide_cell("m", 3),)),
            TableRow(cells=(cell("x"), wide_cell("y", 2))),
        ),
    )
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 2))
    )
    assert split_cells_cmd()(state) is None



#
# OOXML's "Delete Cells" dialog (its four radio buttons) and the two
# "Distribute Rows/Columns Evenly" menu commands were rebuilt Python-side
# (``delete_cells_cmd`` over ``table_grid.delete_cells``; the distribute pair
# over SetRowHeight / SetTableColFractions), so - like the split section above



def shape_grid(rows: int, cols: int) -> TableBlock:
    """A plain ``rows x cols`` table of ``f"{r}{c}"`` cells (the G4 playground)."""
    return TableBlock(
        id="t1",
        revision=0,
        rows=tuple(
            TableRow(cells=tuple(cell(f"{r}{c}") for c in range(cols))) for r in range(rows)
        ),
    )


def table_texts(t: TableBlock) -> list[list[str]]:
    """First-paragraph text of every cell, row by row (the G4 shape checker)."""
    out: list[list[str]] = []
    for row in t.rows:
        line: list[str] = []
        for c in row.cells:
            parts = texts_of(c)
            line.append(parts[0] if parts else "")
        out.append(line)
    return out


def run_txn(state: EditorState, cmd: object) -> tuple[int, Document]:
    """``(op count, applied document)`` - the count is the one-undo-step check."""
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "command produced no transaction"
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return len(trn.ops), doc


def caret_state(
    table: TableBlock, pick: tuple[int, int], focus: tuple[int, int] | None = None
) -> EditorState:
    """Cell pick AND a caret inside the anchor cell - what the app really has."""
    para = table.rows[pick[0]].cells[pick[1]].blocks[0]
    assert isinstance(para, Paragraph)
    return EditorState(
        doc=doc_with(table),
        selection=caret(para.id, 0),
        cell_selection=sel("t1", pick, focus or pick),
    )


def test_delete_cells_shift_left_pulls_the_row_together_and_blanks_the_tail() -> None:
    """OOXML's "Shift cells left" radio: the rest of the band's row slides into
    the gap, the vacated tail slot becomes a FRESH blank cell, and the grid
    keeps its size (row count + column count are untouched)."""
    state = EditorState(
        doc=doc_with(shape_grid(2, 2)),
        selection=None,
        cell_selection=sel("t1", (0, 0), (0, 0)),
    )
    ops, doc = run_txn(state, delete_cells_cmd("shift_left"))
    assert ops == 1  # one setTableStructure op -> one Ctrl+Z step
    t = table_of(doc)
    g = build_table_grid(t)
    assert (g.rows, g.cols) == (2, 2)
    assert table_texts(t) == [["01", ""], ["10", "11"]]
    ids = [c.id for c in t.rows[0].cells]
    assert len(set(ids)) == 2  # the blank is a NEW cell, not a duplicated id


def test_delete_cells_shift_left_refuses_a_merge_reaching_across_the_band() -> None:
    """A survivor that would have to step OUTSIDE the shifting band (a rowspan
    dipping below it) makes the shift tear the grid - so the command declines
    (None) instead of writing a torn table."""
    merged = run_cmd(
        EditorState(
            doc=doc_with(shape_grid(2, 2)),
            selection=None,
            cell_selection=sel("t1", (0, 1), (1, 1)),
        ),
        merge_cells_cmd(),
    )
    pick = EditorState(
        doc=merged, selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    assert delete_cells_cmd("shift_left")(pick) is None


def test_delete_cells_shift_up_lifts_the_column_and_blanks_the_bottom() -> None:
    """OOXML's "Shift cells up" radio - the column mirror of shift left: the
    cell below the pick rises into it and the last slot of the column blanks."""
    state = EditorState(
        doc=doc_with(shape_grid(2, 2)),
        selection=None,
        cell_selection=sel("t1", (0, 0), (0, 0)),
    )
    ops, doc = run_txn(state, delete_cells_cmd("shift_up"))
    assert ops == 1
    t = table_of(doc)
    assert (build_table_grid(t).rows, build_table_grid(t).cols) == (2, 2)
    assert table_texts(t) == [["10", "01"], ["", "11"]]


def test_delete_cells_delete_rows_drops_the_band_rows_in_one_invertible_step() -> None:
    """OOXML's "Delete entire rows": every row of the band leaves in ONE
    transaction (one Ctrl+Z step), each surviving row keeps ITS OWN props, and
    the inverse puts the deleted row - props and all - back exactly."""
    rows = (
        TableRow(
            cells=tuple(cell(f"0{c}") for c in range(3)),
            props=RowProps(cant_split=True),
        ),
        TableRow(
            cells=tuple(cell(f"1{c}") for c in range(3)),
            props=RowProps(repeat_header=True),
        ),
        TableRow(cells=tuple(cell(f"2{c}") for c in range(3))),
    )
    table = TableBlock(id="t1", revision=0, rows=rows)
    state = EditorState(
        doc=doc_with(table),
        selection=None,
        cell_selection=sel("t1", (1, 1), (1, 1)),
    )
    trn = delete_cells_cmd("delete_rows")(state)
    assert trn is not None and len(trn.ops) == 1  # ONE op per band line, one undo
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    t = table_of(doc)
    assert table_texts(t) == [["00", "01", "02"], ["20", "21", "22"]]
    props0 = t.rows[0].props
    assert props0 is not None and props0.cant_split is True  # row 0 never moved
    assert t.rows[1].props is None  # the old last row kept its (absent) props
    applied = apply_op(state.doc, trn.ops[0])
    back = table_of(apply_op(applied.doc, applied.inverse).doc)
    assert back.rows == table.rows


def test_delete_cells_delete_columns_rescales_the_column_fractions() -> None:
    """OOXML's "Delete entire columns": the band's columns leave, and the
    remaining fractions keep their proportions rescaled to sum to 1 - the
    table's physical width survives the removal."""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(cells=(cell("00"), cell("01"), cell("02"))),
            TableRow(cells=(cell("10"), cell("11"), cell("12"))),
        ),
        col_fractions=(0.2, 0.3, 0.5),
    )
    state = EditorState(
        doc=doc_with(table),
        selection=None,
        cell_selection=sel("t1", (0, 1), (1, 1)),
    )
    ops, doc = run_txn(state, delete_cells_cmd("delete_columns"))
    assert ops == 1  # one RemoveTableColumnOp per column, still one undo step
    t = table_of(doc)
    assert table_texts(t) == [["00", "02"], ["10", "12"]]
    fr = t.col_fractions
    assert fr is not None
    assert abs(sum(fr) - 1.0) < 1e-9
    # removeTableColumn's own rule: 0.2 : 0.5 rescaled onto 1
    assert abs(fr[0] - 2 / 7) < 1e-9 and abs(fr[1] - 5 / 7) < 1e-9


def test_delete_cells_of_the_whole_table_delegates_to_delete_table_cmd() -> None:
    """Deleting the last row(s)/column(s) is DELETE TABLE - the very commands
    OOXML falls back to. The delegation rides ``cell_context``, which needs the
    caret inside a cell (the app always has one), so the pick alone is None."""
    for mode in ("delete_rows", "delete_columns"):
        table = shape_grid(2, 2)
        # no caret -> no cell context -> the delegation declines
        no_caret = EditorState(
            doc=doc_with(table),
            selection=None,
            cell_selection=sel("t1", (0, 0), (1, 1)),
        )
        assert delete_cells_cmd(mode)(no_caret) is None, mode
        _ops, doc = run_txn(caret_state(table, (0, 0), (1, 1)), delete_cells_cmd(mode))
        assert doc.blocks == (), mode  # the table is gone


def test_distribute_rows_evenly_shares_the_band_height_in_one_transaction() -> None:
    """OOXML's "Distribute Rows Evenly": the band's combined height split over
    its rows (rows without an explicit ``w:trHeight`` count at the engine's
    auto height), every row on the "atLeast" rule so nothing clips, and the
    whole thing is ONE transaction - one Ctrl+Z step."""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(
                cells=(cell("00"), cell("01")),
                props=RowProps(height=RowHeight(value=30.0, rule="exact")),
            ),
            TableRow(cells=(cell("10"), cell("11"))),
        ),
    )
    state = EditorState(
        doc=doc_with(table),
        selection=None,
        cell_selection=sel("t1", (0, 0), (1, 1)),
    )
    trn = distribute_rows_cmd()(state)
    assert trn is not None and len(trn.ops) == 2  # one SetRowHeight per row
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    t = table_of(doc)
    for r in (0, 1):
        props = t.rows[r].props
        h = props.height if props is not None else None
        assert h is not None and h.rule == "atLeast"
        assert abs(h.value - 24.5) < 1e-9  # (30 + auto 19) / 2
    # row 1 had no props of its own before, and the inverse restores exactly
    applied = apply_op(state.doc, trn.ops[0])
    back0 = table_of(apply_op(applied.doc, applied.inverse).doc)
    assert back0.rows[0].props == table.rows[0].props
    assert back0.rows[1].props is None


def test_distribute_rows_is_a_noop_below_two_rows_and_without_a_table() -> None:
    """Nothing to even out: a single row band, a caret-only pick (one cell) and
    a document with no table at all all decline with None."""
    table = shape_grid(2, 2)
    one_row = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 1))
    )
    assert distribute_rows_cmd()(one_row) is None
    para = table.rows[0].cells[0].blocks[0]
    assert isinstance(para, Paragraph)
    caret_only = EditorState(
        doc=doc_with(table), selection=caret(para.id, 0), cell_selection=None
    )
    assert distribute_rows_cmd()(caret_only) is None
    empty = EditorState(
        doc=Document(section=SECTION, blocks=()), selection=None, cell_selection=None
    )
    assert distribute_rows_cmd()(empty) is None


def test_distribute_columns_evenly_evens_the_band_and_keeps_the_total_width() -> None:
    """OOXML's "Distribute Columns Evenly": the band's columns take equal
    shares of the band's width, the OUTSIDE columns keep theirs, and the
    fractions still sum to 1 so the table's physical width survives - one op,
    one Ctrl+Z step, exact inverse."""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(cells=(cell("00"), cell("01"), cell("02"))),
            TableRow(cells=(cell("10"), cell("11"), cell("12"))),
        ),
        col_fractions=(0.2, 0.3, 0.5),
    )
    state = EditorState(
        doc=doc_with(table),
        selection=None,
        cell_selection=sel("t1", (0, 0), (0, 1)),
    )
    trn = distribute_columns_cmd()(state)
    assert trn is not None and len(trn.ops) == 1  # one setTableColFractions op
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    fr = table_of(doc).col_fractions
    assert fr is not None
    assert abs(fr[0] - 0.25) < 1e-9 and abs(fr[1] - 0.25) < 1e-9
    assert abs(fr[2] - 0.5) < 1e-9  # the column outside the band untouched
    assert abs(sum(fr) - 1.0) < 1e-9
    applied = apply_op(state.doc, trn.ops[0])
    back = table_of(apply_op(applied.doc, applied.inverse).doc)
    assert back.col_fractions == (0.2, 0.3, 0.5)


def test_distribute_columns_writes_fractions_a_table_did_not_have() -> None:
    """A table sized by the DEFAULT columns (no ``col_fractions`` at all)
    rebases cleanly: the band is evened onto its share of the whole, and the
    result materializes as real fractions that still sum to 1 - the physical
    width never moves."""
    table = shape_grid(2, 3)
    assert table.col_fractions is None  # equal columns, implicit
    state = EditorState(
        doc=doc_with(table),
        selection=None,
        cell_selection=sel("t1", (0, 0), (0, 2)),
    )
    _ops, doc = run_txn(state, distribute_columns_cmd())
    fr = table_of(doc).col_fractions
    assert fr is not None  # the spread is now EXPLICIT in the table
    assert len(fr) == 3
    assert all(abs(f - 1 / 3) < 1e-9 for f in fr)
    assert abs(sum(fr) - 1.0) < 1e-9


def test_distribute_columns_is_a_noop_below_two_columns_and_without_a_table() -> None:
    """The mirror guards of Distribute Rows: a single column band, a caret-only
    pick (one cell) and a table-less document all decline with None."""
    table = shape_grid(2, 2)
    one_col = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 0))
    )
    assert distribute_columns_cmd()(one_col) is None
    para = table.rows[0].cells[0].blocks[0]
    assert isinstance(para, Paragraph)
    caret_only = EditorState(
        doc=doc_with(table), selection=caret(para.id, 0), cell_selection=None
    )
    assert distribute_columns_cmd()(caret_only) is None
    empty = EditorState(
        doc=Document(section=SECTION, blocks=()), selection=None, cell_selection=None
    )
    assert distribute_columns_cmd()(empty) is None


# ---- move_table_block_cmd (the corner move handle's commit) -------------


def flow_doc() -> Document:
    """``[before, table, after]`` - the reorder playground of the move handle."""
    return Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="before", revision=0, runs=(Run(text="before", style=CHAR),), style=PARA
            ),
            grid2x2(),
            Paragraph(id="after", revision=0, runs=(Run(text="after", style=CHAR),), style=PARA),
        ),
    )


def id_order(doc: Document) -> list[str]:
    return [b.id for b in doc.blocks]


def test_move_table_block_cmd_drops_the_table_at_the_requested_slot() -> None:
    """drops the table at the requested slot as one remove+insert transaction"""
    state = EditorState(doc=flow_doc(), selection=None, cell_selection=None)
    trn = move_table_block_cmd("t1", 2)(state)
    assert trn is not None
    assert [op.type for op in trn.ops] == ["removeBlock", "insertBlock"]
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    assert id_order(doc) == ["before", "after", "t1"]


def test_move_table_block_cmd_refuses_a_block_that_is_not_a_table() -> None:
    """refuses any block that is not a table"""
    state = EditorState(doc=flow_doc(), selection=None, cell_selection=None)
    # A stale handle must never yank a paragraph around, and neither must a
    # table id the document not holds.
    assert move_table_block_cmd("before", 2)(state) is None
    assert move_table_block_cmd("no-such-block", 0)(state) is None


def test_move_table_block_cmd_dropping_into_its_own_slot_commits_nothing() -> None:
    """dropping into its own slot commits nothing"""
    state = EditorState(doc=flow_doc(), selection=None, cell_selection=None)
    # ``t1`` already sits at index 1: same slot = no transaction = no undo entry.
    assert move_table_block_cmd("t1", 1)(state) is None
