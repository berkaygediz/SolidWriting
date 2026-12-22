# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for table/row/cell props.

Covers ``setCellVAlignCmd``, ``setCellTextDirectionCmd``, ``setRowPropsCmd``,
``set_row_height_at_selection_cmd``, ``set_table_props_at_selection_cmd`` and the
insert-row/column proto-format inheritance - each through the rectangular
``CellSelection`` or a caret inside a cell, with a clean undo round-trip."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from solidwriting.editor.commands import (
    insert_table_column_cmd,
    insert_table_row_cmd,
    set_cell_text_direction_cmd,
    set_cell_v_align_cmd,
    set_row_height_at_selection_cmd,
    set_row_props_cmd,
    set_table_defaults_at_selection_cmd,
    set_table_props_at_selection_cmd,
)
from solidwriting.editor.state import CellCoord, CellSelection, EditorState
from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    CellMargin,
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
    TableBorders,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import Op, TablePropsPatch, apply_op
from solidwriting.model.position import DocPosition, DocSelection

# --- builders --------------------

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


def table_of(doc: Document) -> TableBlock:
    block = doc.blocks[0]
    assert isinstance(block, TableBlock)
    return block


def sel(table_id: str, a: tuple[int, int], f: tuple[int, int]) -> CellSelection:
    return CellSelection(
        table_id=table_id,
        anchor=CellCoord(row=a[0], col=a[1]),
        focus=CellCoord(row=f[0], col=f[1]),
    )


def apply_with_undo(
    state: EditorState, cmd: object
) -> tuple[Document, Callable[[], Document]]:
    """Apply with undo."""
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "command produced no transaction"
    doc = state.doc
    inverses: list[Op] = []
    for op in trn.ops:
        res = apply_op(doc, op)
        doc = res.doc
        inverses.insert(0, res.inverse)

    def undo() -> Document:
        d = doc
        for inv in inverses:
            d = apply_op(d, inv).doc
        return d

    return doc, undo


def caret_in_cell(table: TableBlock, ri: int, ci: int) -> EditorState:
    p = table.rows[ri].cells[ci].blocks[0]
    pos = DocPosition(block_id=p.id, offset=0)
    return EditorState(
        doc=doc_with(table),
        selection=DocSelection(anchor=pos, focus=pos),
        cell_selection=None,
    )


def with_row_props(table: TableBlock, ri: int, props: RowProps | None) -> TableBlock:
    rows = list(table.rows)
    rows[ri] = replace(rows[ri], props=props)
    return replace(table, rows=tuple(rows))




def test_sets_v_align_on_every_cell_in_a_range_and_undoes_cleanly() -> None:
    """sets vAlign on every cell in a range and undoes cleanly"""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 1))
    )
    doc, undo = apply_with_undo(state, set_cell_v_align_cmd("center"))
    assert table_of(doc).rows[0].cells[0].v_align == "center"
    assert table_of(doc).rows[1].cells[1].v_align == "center"
    back = undo()
    assert table_of(back).rows[0].cells[0].v_align is None
    assert table_of(back).rows[1].cells[1].v_align is None


def test_clears_the_field_when_set_to_the_default_top() -> None:
    """'clears the field when set to the default "top"'"""
    table = grid2x2()
    set, _ = apply_with_undo(
        EditorState(
            doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
        ),
        set_cell_v_align_cmd("bottom"),
    )
    assert table_of(set).rows[0].cells[0].v_align == "bottom"
    cleared, _ = apply_with_undo(
        EditorState(
            doc=set, selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
        ),
        set_cell_v_align_cmd("top"),
    )
    assert table_of(cleared).rows[0].cells[0].v_align is None


def test_preserves_a_row_s_height_props_when_editing_a_cell() -> None:
    """preserves a row's height props when editing a cell"""
    table = with_row_props(
        grid2x2(), 0, RowProps(height=RowHeight(value=60, rule="atLeast"))
    )
    doc, _ = apply_with_undo(
        EditorState(
            doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 1))
        ),
        set_cell_v_align_cmd("center"),
    )
    props = table_of(doc).rows[0].props
    assert props is not None
    assert props.height == RowHeight(value=60, rule="atLeast")




def test_sets_and_clears_text_direction_over_the_caret_cell() -> None:
    """sets and clears textDirection over the caret cell"""
    table = grid2x2()
    set, _ = apply_with_undo(
        caret_in_cell(table, 0, 0), set_cell_text_direction_cmd("tbRl")
    )
    assert table_of(set).rows[0].cells[0].text_direction == "tbRl"
    cleared, _ = apply_with_undo(
        caret_in_cell(table_of(set), 0, 0), set_cell_text_direction_cmd("lrTb")
    )
    assert table_of(cleared).rows[0].cells[0].text_direction is None




def test_toggles_cant_split_repeat_header_and_undoes() -> None:
    """toggles cantSplit / repeatHeader and undoes"""
    table = grid2x2()
    doc, undo = apply_with_undo(
        caret_in_cell(table, 0, 0), set_row_props_cmd({"repeat_header": True})
    )
    props = table_of(doc).rows[0].props
    assert props is not None and props.repeat_header is True
    assert table_of(undo()).rows[0].props is None


def test_clearing_the_only_flag_drops_the_props_object() -> None:
    """clearing the only flag drops the props object"""
    table = grid2x2()
    set, _ = apply_with_undo(
        caret_in_cell(table, 0, 0), set_row_props_cmd({"cant_split": True})
    )
    props = table_of(set).rows[0].props
    assert props is not None and props.cant_split is True
    cleared, _ = apply_with_undo(
        caret_in_cell(table_of(set), 0, 0), set_row_props_cmd({"cant_split": False})
    )
    assert table_of(cleared).rows[0].props is None


def test_keeps_an_existing_height_when_toggling_a_flag() -> None:
    """keeps an existing height when toggling a flag"""
    table = with_row_props(grid2x2(), 0, RowProps(height=RowHeight(value=50, rule="exact")))
    set, _ = apply_with_undo(
        caret_in_cell(table, 0, 0), set_row_props_cmd({"cant_split": True})
    )
    props = table_of(set).rows[0].props
    assert props == RowProps(height=RowHeight(value=50, rule="exact"), cant_split=True)




def test_sets_the_row_height_over_a_multi_row_selection_and_undoes() -> None:
    """sets the row height over a multi-row selection and undoes"""
    table = grid2x2()
    doc, undo = apply_with_undo(
        EditorState(
            doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (1, 0))
        ),
        set_row_height_at_selection_cmd(RowHeight(value=80, rule="atLeast")),
    )
    props0 = table_of(doc).rows[0].props
    props1 = table_of(doc).rows[1].props
    assert props0 is not None and props0.height == RowHeight(value=80, rule="atLeast")
    assert props1 is not None and props1.height == RowHeight(value=80, rule="atLeast")
    undone = table_of(undo()).rows[0].props
    assert undone is None or undone.height is None


def test_clears_the_height_with_none() -> None:
    """Clears the height with None."""
    table = with_row_props(grid2x2(), 0, RowProps(height=RowHeight(value=80, rule="atLeast")))
    cleared, _ = apply_with_undo(
        caret_in_cell(table, 0, 0), set_row_height_at_selection_cmd(None)
    )
    props = table_of(cleared).rows[0].props
    assert props is None or props.height is None




def test_sets_table_indent_and_undoes() -> None:
    """sets table indent and undoes"""
    table = grid2x2()
    doc, undo = apply_with_undo(
        caret_in_cell(table, 0, 0), set_table_props_at_selection_cmd(TablePropsPatch(indent_px=48))
    )
    assert table_of(doc).indent_px == 48
    assert table_of(undo()).indent_px is None


def test_sets_and_clears_the_table_level_default_shading_borders_cell_margin() -> None:
    """sets and clears the table-level default shading / borders / cell margin"""
    table = grid2x2()
    set, _ = apply_with_undo(
        caret_in_cell(table, 0, 0),
        set_table_props_at_selection_cmd(
            TablePropsPatch(
                default_shading="#eef",
                default_borders=TableBorders(top=CellBorder(color="#123456", width_px=1)),
                default_cell_margin=CellMargin(top=2, right=7, bottom=2, left=7),
            )
        ),
    )
    assert table_of(set).default_shading == "#eef"
    borders = table_of(set).default_borders
    assert borders is not None and borders.top is not None
    assert borders.top.color == "#123456"
    assert table_of(set).default_cell_margin == CellMargin(top=2, right=7, bottom=2, left=7)
    cleared, _ = apply_with_undo(
        caret_in_cell(table_of(set), 0, 0),
        set_table_props_at_selection_cmd(
            TablePropsPatch(
                default_shading=None, default_borders=None, default_cell_margin=None
            )
        ),
    )
    assert cleared.blocks[0].kind == "table"
    assert table_of(cleared).default_shading is None
    assert table_of(cleared).default_borders is None
    assert table_of(cleared).default_cell_margin is None




def fmt_cell(text: str) -> TableCell:
    return replace(
        cell(text),
        shading="#ffeeee",
        borders=CellBorders(
            top=CellBorder(color="#ff0000", width_px=1),
            bottom=CellBorder(color="#ff0000", width_px=1),
        ),
        margin=CellMargin(top=2, right=8, bottom=2, left=8),
        v_align="center",
    )


def test_insert_row_below_copies_borders_shading_margin_v_align_into_the_new_row() -> None:
    """Insert Row Below copies borders/shading/margin/vAlign into the new row"""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(TableRow(cells=(fmt_cell("a"), fmt_cell("b"))),),
    )
    doc, undo = apply_with_undo(caret_in_cell(table, 0, 0), insert_table_row_cmd("below"))
    t = table_of(doc)
    assert len(t.rows) == 2
    for c in t.rows[1].cells:
        assert c.shading == "#ffeeee"
        assert c.borders is not None
        assert c.margin == CellMargin(top=2, right=8, bottom=2, left=8)
        assert c.v_align == "center"
    # Deep-cloned - neither the borders container NOR its nested edge objects may
    # be shared with the proto row (a shallow copy would leak edges).

    # back - ``CellBorder`` is frozen in Python, so object non-identity of the
    # nested edge is the same guarantee.
    proto = t.rows[0].cells[0]
    added = t.rows[1].cells[0]
    assert added.borders is not None and proto.borders is not None
    assert added.borders is not proto.borders
    assert added.margin is not proto.margin
    assert added.borders.top is not proto.borders.top
    assert proto.borders.top.color == "#ff0000"
    assert len(table_of(undo()).rows) == 1


def test_insert_column_right_copies_the_proto_column_s_format_into_every_new_cell() -> None:
    """Insert Column Right copies the proto column's format into every new cell"""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(cells=(fmt_cell("a"),)),
            TableRow(cells=(fmt_cell("c"),)),
        ),
    )
    doc, _ = apply_with_undo(caret_in_cell(table, 0, 0), insert_table_column_cmd("right"))
    t = table_of(doc)
    assert all(len(r.cells) == 2 for r in t.rows)
    for r in t.rows:
        added = r.cells[1]
        assert added.shading == "#ffeeee"
        assert added.margin == CellMargin(top=2, right=8, bottom=2, left=8)
        assert added.v_align == "center"
        assert added.borders is not None


def test_a_plain_cell_with_no_format_yields_a_plain_new_cell_no_spurious_props() -> None:
    """a plain cell with no format yields a plain new cell (no spurious props)"""
    doc, _ = apply_with_undo(caret_in_cell(grid2x2(), 0, 0), insert_table_row_cmd("below"))
    added = table_of(doc).rows[1].cells[0]
    assert added.shading is None
    assert added.borders is None
    assert added.margin is None


# --- table defaults bake (set_table_defaults_at_selection_cmd) ----------------- The dialog's
# "Table defaults" section patches w:tblBorders / w:shd / w:tblCellMar, but the renderer
# paints each cell's OWN borders/shading/margin (the import pipeline collapses the OOXML
# cascade onto the cells - see io.docx.map_to_model; model.sample_doc.table_defaults_table
# bakes the same way "so the canvas renderer draws the blue grid"). The plain
# set_table_props_at_selection_cmd patches only the table-level EXPORT CARRIER, so alone it is
# invisible on the canvas. These tests pin the SEAM that keeps those controls visible: the new
# command emits BOTH setTableProps (carrier + its inverse) and setTableStructure (the baked

_UNIFORM = CellBorder(color="#1a73e8", width_px=1.0)
_INSIDE_H = CellBorder(color="#ff0000", width_px=1.0)
_INSIDE_V = CellBorder(color="#00ff00", width_px=1.0)


def _defaults_patch(**over: object) -> TablePropsPatch:
    """A six-edge default spec (distinct interior edges) + fill + margins."""
    base: dict[str, object] = {
        "default_borders": TableBorders(
            top=_UNIFORM, right=_UNIFORM, bottom=_UNIFORM, left=_UNIFORM,
            inside_h=_INSIDE_H, inside_v=_INSIDE_V,
        ),
        "default_shading": "#eef5ff",
        "default_cell_margin": CellMargin(top=6, right=10, bottom=6, left=10),
    }
    base.update(over)
    return TablePropsPatch(**base)  # type: ignore[arg-type]


def test_applying_table_defaults_bakes_the_cascade_onto_every_cell() -> None:
    """The default borders/shading/margins repaint the canvas: the command emits
    BOTH the table-level carrier and the baked cell copies, and undo unwinds
    both. A second identical apply degrades to the carrier op alone."""
    table = grid2x2()
    state = EditorState(
        doc=doc_with(table), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    cmd = set_table_defaults_at_selection_cmd(_defaults_patch())
    # The FIRST dispatch shows both ops; the helper below replays it for undo.
    assert [op.type for op in cmd(state).ops] == ["setTableProps", "setTableStructure"]  # type: ignore[union-attr]
    doc, undo = apply_with_undo(state, cmd)
    t = table_of(doc)
    # The export carrier survives for the DOCX round-trip.
    assert t.default_shading == "#eef5ff"
    assert t.default_borders is not None and t.default_borders.top is _UNIFORM
    # Bake: fill + margins land on every cell; borders map by grid position.
    for row in t.rows:
        for c in row.cells:
            assert c.shading == "#eef5ff"
            assert c.margin == CellMargin(top=6, right=10, bottom=6, left=10)
    a = t.rows[0].cells[0]
    d = t.rows[1].cells[1]
    assert a.borders is not None
    assert a.borders.top is _UNIFORM and a.borders.left is _UNIFORM  # outer boundary
    assert a.borders.bottom is _INSIDE_H and a.borders.right is _INSIDE_V  # interior
    assert d.borders is not None
    assert d.borders.bottom is _UNIFORM and d.borders.right is _UNIFORM  # outer boundary
    assert d.borders.top is _INSIDE_H and d.borders.left is _INSIDE_V  # interior
    # Undo unwinds BOTH ops: carrier AND baked cells return to the plain grid.
    bt = table_of(undo())
    assert bt.default_shading is None and bt.default_borders is None
    for row in bt.rows:
        for c in row.cells:
            assert c.borders is None and c.shading is None and c.margin is None
    # Idempotent re-apply: cells already match the bake, so only the carrier op
    # fires (no redundant structure op).
    baked_state = caret_in_cell(table_of(doc), 0, 0)
    again = set_table_defaults_at_selection_cmd(_defaults_patch())(baked_state)
    assert again is not None and [op.type for op in again.ops] == ["setTableProps"]


def test_clearing_table_defaults_clears_the_carrier_and_every_cell_copy() -> None:
    """``None`` clears the table field AND the baked cell copies: borders fall
    to an empty ``CellBorders`` (the dialog's "None" preset shape), shading and
    margin to ``None``; undo restores the seeded bake."""
    set, _ = apply_with_undo(
        caret_in_cell(grid2x2(), 0, 0), set_table_defaults_at_selection_cmd(_defaults_patch())
    )
    cleared, undo = apply_with_undo(
        caret_in_cell(table_of(set), 0, 0),
        set_table_defaults_at_selection_cmd(
            TablePropsPatch(default_borders=None, default_shading=None,
                            default_cell_margin=None)
        ),
    )
    t = table_of(cleared)
    assert t.default_borders is None and t.default_shading is None
    assert t.default_cell_margin is None
    for row in t.rows:
        for c in row.cells:
            assert c.borders == CellBorders()  # present, every edge None
            assert c.shading is None and c.margin is None
    back = table_of(undo())
    assert back.default_shading == "#eef5ff"  # the seed step's carrier returns
    restored = back.rows[0].cells[0]
    assert restored.shading == "#eef5ff"
    assert restored.borders is not None and restored.borders.top is _UNIFORM


def test_a_merged_cell_bakes_by_its_spanned_grid_boundary() -> None:
    """A col-span cell takes the OUTER edge on every boundary its span REACHES
    and the interior edge between cells elsewhere (grid-position mapping)."""
    wide = TableBlock(
        id="t1", revision=0,
        rows=(
            TableRow(cells=(replace(cell("hdr"), col_span=2),)),  # spans both cols
            TableRow(cells=(cell("l"), cell("r"))),
        ),
    )
    doc, _ = apply_with_undo(
        caret_in_cell(wide, 1, 0), set_table_defaults_at_selection_cmd(_defaults_patch())
    )
    t = table_of(doc)
    hdr = t.rows[0].cells[0]
    assert hdr.borders is not None
    # The header reaches the table's RIGHT boundary through its span, so left,
    # top and right are all outer edges; only its bottom is interior.
    assert hdr.borders.top is _UNIFORM and hdr.borders.left is _UNIFORM
    assert hdr.borders.right is _UNIFORM and hdr.borders.bottom is _INSIDE_H
    r = t.rows[1].cells[1]
    assert r.borders is not None
    assert r.borders.right is _UNIFORM and r.borders.bottom is _UNIFORM
    assert r.borders.left is _INSIDE_V and r.borders.top is _INSIDE_H


def test_an_indent_only_patch_is_left_to_the_pure_table_props_command() -> None:
    """The bake command honors ONLY the three default_* keys; ``indent_px``
    already renders through the layout engine and stays with
    ``set_table_props_at_selection_cmd``, so here it yields no transaction."""
    state = EditorState(
        doc=doc_with(grid2x2()), selection=None, cell_selection=sel("t1", (0, 0), (0, 0))
    )
    assert set_table_defaults_at_selection_cmd(TablePropsPatch(indent_px=48))(state) is None
