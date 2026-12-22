# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: Backspace/Delete with a cross-container selection no-ops.

One gesture never produces a selection that spans two containers, but the
controller can: ``selection_controller.on_mouse_move`` drags the anchor out of
a table without a container fix-up, and ``editor_panes._select_table`` anchors
across cells. There ``delete_range_ops`` returns ``None`` (no structural merge
across a cell boundary), so the non-empty assertion fired and Backspace
crashed with ``AssertionError``.

The guard mirrors the one ``insert_text`` already uses: treat the impossible
shape as a no-op instead of asserting."""
from __future__ import annotations

from solidwriting.editor.commands import delete_backward, delete_forward, with_selection_deleted
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.position import DocPosition, DocSelection

CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _para(pid: str, text: str) -> Paragraph:
    return Paragraph(id=pid, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def _doc() -> Document:
    """A body paragraph next to a one-cell table (two containers)."""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id="t1-r0c0", blocks=(_para("t1-r0c0-p", "cell text"),)),
                )
            ),
        ),
    )
    return Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        ),
        blocks=(_para("b1", "body text"), table),
    )


def _sel(anchor: str, anchor_off: int, focus: str, focus_off: int) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=anchor, offset=anchor_off),
        focus=DocPosition(block_id=focus, offset=focus_off),
    )


def test_backspace_on_a_body_to_cell_selection_is_a_documented_no_op() -> None:
    """The anchor sits in the body, the focus inside a table cell: no ops
    exist for that shape, so ``delete_backward`` returns ``None`` instead of
    raising ``AssertionError`` (the crash the guard prevents)."""
    state = EditorState(doc=_doc(), selection=_sel("b1", 2, "t1-r0c0-p", 3))
    # The precondition the guard is built on: the shape genuinely yields None.
    assert with_selection_deleted(state) is None
    assert delete_backward()(state) is None


def test_delete_forward_on_a_body_to_cell_selection_is_a_documented_no_op() -> None:
    """Delete forward on a body to cell selection is a documented no op."""
    state = EditorState(doc=_doc(), selection=_sel("b1", 2, "t1-r0c0-p", 3))
    assert delete_forward()(state) is None


def test_backspace_with_a_stale_block_id_selection_is_a_documented_no_op() -> None:
    """A selection endpoint pointing at a block the document not has
    (undo raced a drag) is the other ``delete_range_ops`` → ``None`` shape."""
    state = EditorState(doc=_doc(), selection=_sel("b1", 1, "missing-block", 1))
    assert delete_backward()(state) is None


def test_backspace_inside_one_paragraph_still_deletes_the_previous_grapheme() -> None:
    """Control: the ordinary collapsed-caret path is untouched by the guard."""
    state = EditorState(doc=_doc(), selection=_sel("b1", 6, "b1", 6))
    txn = delete_backward()(state)
    assert txn is not None
    assert [(op.type, op.block_id, op.start, op.end) for op in txn.ops] == [
        ("deleteRange", "b1", 5, 6)
    ]
    assert txn.selection_after is not None
    assert txn.selection_after.focus.offset == 5


def test_a_range_ending_on_a_table_block_is_refused_before_any_op_is_built() -> None:
    """Both ends are checked before the first edit.

    A range whose far end is the TABLE block itself (same top-level container,
    so the cross-container guard does not fire) would build
    ``[deleteRange p0, mergeParagraphs p0]``. ``mergeParagraphs`` then raised
    ``no next paragraph`` (the next block is a table), and because
    ``run_ops`` applies in place the body paragraph was left half-deleted
    with no undo entry. Refuse the shape instead: no ops, document intact.
    """
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="t1-r0c0", blocks=(_para("t1-r0c0-p", "c"),)),)),),
    )
    doc = Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        ),
        blocks=(_para("b1", "one"), table),
    )
    state = EditorState(doc=doc, selection=_sel("b1", 1, "t1", 0))
    assert with_selection_deleted(state) is None
    assert delete_backward()(state) is None
    # The document is untouched - the pre-fix failure left b1 as "o".
    assert "".join(r.text for r in doc.blocks[0].runs) == "one"  # type: ignore[union-attr]


def test_a_range_starting_on_a_table_block_is_refused_before_any_op_is_built() -> None:
    """The mirror shape (table at the NEAR end) is refused by the same check."""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="t1-r0c0", blocks=(_para("t1-r0c0-p", "c"),)),)),),
    )
    doc = Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        ),
        blocks=(table, _para("b1", "after")),
    )
    state = EditorState(doc=doc, selection=_sel("t1", 0, "b1", 2))
    assert with_selection_deleted(state) is None


def test_a_body_to_body_range_spanning_a_table_still_deletes_and_merges() -> None:
    """Control: the ordinary two-paragraph range around a table is untouched -
    the middle table is removed and the ends merge."""
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="t1-r0c0", blocks=(_para("t1-r0c0-p", "c"),)),)),),
    )
    doc = Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        ),
        blocks=(_para("b1", "one"), table, _para("b2", "two")),
    )
    state = EditorState(doc=doc, selection=_sel("b1", 1, "b2", 1))
    deleted = with_selection_deleted(state)
    assert deleted is not None
    assert [op.type for op in deleted.ops] == [
        "deleteRange",
        "deleteRange",
        "removeBlock",
        "mergeParagraphs",
    ]
