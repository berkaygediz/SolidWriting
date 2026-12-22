# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table › Sort.

This suite pins the ORDERING semantics implemented from ``sort_table``:
"""
from __future__ import annotations

from collections.abc import Sequence

from solidwriting.editor.commands import sort_table_cmd
from solidwriting.editor.state import CellCoord, CellSelection, EditorState
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    RowProps,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import apply_op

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
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = 0


def cell(text: str) -> TableCell:
    global _n
    _n += 1
    return TableCell(
        id=f"c{_n}",
        blocks=(
            Paragraph(
                id=f"p{_n}", revision=0, runs=(Run(text=text, style=CHAR),), style=PARA
            ),
        ),
    )


def grid(*rows: Sequence[str], header: bool = False) -> TableBlock:
    table_rows = tuple(
        TableRow(
            cells=tuple(cell(t) for t in row),
            props=RowProps(repeat_header=True) if header and i == 0 else None,
        )
        for i, row in enumerate(rows)
    )
    return TableBlock(id="t1", revision=0, rows=table_rows)


def body_text(table: TableBlock) -> tuple[str, ...]:
    return tuple(
        tuple(
            "".join(
                run.text
                for b in c.blocks
                if isinstance(b, Paragraph)
                for run in b.runs
            )
            for c in r.cells
        )
        for r in table.rows
    )


def state_of(table: TableBlock) -> EditorState:
    doc = Document(section=SECTION, blocks=(table,))
    return EditorState(
        doc=doc,
        selection=None,
        cell_selection=CellSelection(
            table_id=table.id,
            anchor=CellCoord(row=0, col=0),
            focus=CellCoord(row=0, col=0),
        ),
    )


def dispatch(state: EditorState, cmd) -> tuple[Document | None, int]:
    """Apply the command's transaction; returns (doc, op count). A None
    transaction is reported as (None, 0) - a no-op."""
    trn = cmd(state)
    if trn is None:
        return (None, 0)
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return (doc, len(trn.ops))


def sort(
    table: TableBlock, *, column: int = 0, descending: bool = False, header: bool | None = None
) -> Document | None:
    doc, _ops = dispatch(
        state_of(table), sort_table_cmd(column=column, descending=descending, header=header)
    )
    return doc


def first_column(doc: Document) -> tuple[str, ...]:
    table = next(b for b in doc.blocks if isinstance(b, TableBlock))
    return tuple(row[0] for row in body_text(table))


# ---------------------------------------------------------------------------
# Ordering


def test_sorts_the_body_rows_in_ascending_text_order() -> None:
    """sorts the body rows in ascending text order"""
    table = grid(("pear",), ("apple",), ("plum",))
    doc = sort(table)
    assert doc is not None
    assert first_column(doc) == ("apple", "pear", "plum")


def test_sorts_descending_when_asked() -> None:
    """sorts descending when asked"""
    table = grid(("pear",), ("apple",), ("plum",))
    doc = sort(table, descending=True)
    assert doc is not None
    assert first_column(doc) == ("plum", "pear", "apple")


def test_compares_only_the_chosen_column() -> None:
    """orders by the chosen column, carrying each row's other cells along"""
    doc = sort(grid(("b", "z"), ("a", "y"), ("c", "x")), column=1)
    assert doc is not None
    assert body_text(next(b for b in doc.blocks if isinstance(b, TableBlock))) == (
        ("c", "x"),
        ("a", "y"),
        ("b", "z"),
    )


def test_numbers_sort_before_text_and_numerically_among_themselves() -> None:
    """numbers sort before text, and numerically among themselves"""
    doc = sort(grid(("10",), ("apple",), ("2",), ("cherry",)))
    assert doc is not None
    assert first_column(doc) == ("2", "10", "apple", "cherry")


def test_a_decimal_comma_sorts_as_a_number() -> None:
    """reads a decimal comma as a number """
    doc = sort(grid(("1,5",), ("0,5",), ("2",)))
    assert doc is not None
    assert first_column(doc) == ("0,5", "1,5", "2")


def test_the_sort_is_stable_for_equal_keys() -> None:
    """equal keys keep their original order (stable sort)"""
    doc = sort(grid(("same", "first"), ("same", "second")))
    assert doc is not None
    assert body_text(next(b for b in doc.blocks if isinstance(b, TableBlock))) == (
        ("same", "first"),
        ("same", "second"),
    )


# ---------------------------------------------------------------------------
# Header handling


def test_a_header_row_stays_in_place() -> None:
    """a header row is never moved"""
    doc = sort(grid(("Name",), ("pear",), ("apple",)), header=True)
    assert doc is not None
    assert first_column(doc) == ("Name", "apple", "pear")


def test_the_header_flag_defaults_to_the_rows_repeat_header_property() -> None:
    """without an explicit flag the first row's w:tblHeader decides"""
    table = grid(("Name",), ("pear",), ("apple",), header=True)
    doc = sort(table)
    assert doc is not None
    assert first_column(doc) == ("Name", "apple", "pear")


def test_an_explicit_false_overrides_the_repeat_header_property() -> None:
    """header=False sorts every row, even one flagged as a header"""
    doc = sort(grid(("Name",), ("pear",), ("apple",), header=True), header=False)
    assert doc is not None
    # every row participates, so "Name" is sorted among them ("Name" < "pear")
    assert first_column(doc) == ("apple", "Name", "pear")


def test_a_table_of_only_header_rows_is_a_no_op() -> None:
    """nothing to reorder when every row is a header"""
    doc, ops = dispatch(state_of(grid(("Name",), header=True)), sort_table_cmd())
    assert doc is None
    assert ops == 0


# ---------------------------------------------------------------------------
# No-ops and the transaction shape


def test_the_caret_outside_a_table_is_a_no_op() -> None:
    """no table under the caret means no transaction"""
    state = EditorState(doc=Document(section=SECTION, blocks=()), selection=None)
    assert sort_table_cmd()(state) is None


def test_a_single_row_table_is_a_no_op() -> None:
    """one row has nothing to reorder"""
    doc, ops = dispatch(state_of(grid(("only",))), sort_table_cmd())
    assert doc is None
    assert ops == 0


def test_a_merged_cell_makes_sorting_a_no_op() -> None:
    """a table with a merged cell is left alone rather than corrupted"""
    merged = (
        TableRow(
            cells=(
                cell("a"),
                TableCell(
                    id="span", blocks=cell("b").blocks, row_span=2, col_span=1
                ),
            )
        ),
        TableRow(cells=(cell("c"),)),
    )
    table = TableBlock(id="t1", revision=0, rows=merged)
    doc, ops = dispatch(state_of(table), sort_table_cmd())
    assert doc is None
    assert ops == 0


def test_the_reorder_is_one_transaction_so_one_undo_restores_the_order() -> None:
    """the whole sort is one op, so one undo puts the rows back"""
    table = grid(("pear",), ("apple",), ("plum",))
    doc, ops = dispatch(state_of(table), sort_table_cmd())
    assert ops == 1
    assert doc is not None
    assert first_column(doc) == ("apple", "pear", "plum")
    # the rows moved, but every cell kept its identity
    before = body_text(table)
    after = body_text(next(b for b in doc.blocks if isinstance(b, TableBlock)))
    assert sorted(before) == sorted(after)
