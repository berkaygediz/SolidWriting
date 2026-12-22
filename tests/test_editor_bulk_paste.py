# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bulk range delete and the paste that follows it.

A whole-document replace would emit one ``RemoveBlockOp`` per deleted block,
and ``apply_op`` rebuilds the document for every structural op - quadratic work
that froze the editor for minutes on a 192k-block document. ``with_selection_deleted``
now replays such a delete in a single pass and hands the resulting document to
the paste, so both steps are one ``SetDocumentOp``. The tests compare the fast
path with the op chain so the two can never drift apart.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import (
    _BULK_DELETE_MIN_OPS,
    delete_range_ops,
    insert_fragment,
    ordered_range,
    with_selection_deleted,
)
from solidwriting.editor.state import EditorState
from solidwriting.input.clipboard import DocFragment, FragmentBlock
from solidwriting.model.document import (
    Block,
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import Op, SetDocumentOp, apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_block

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


def para(block_id: str, text: str, **extra: Any) -> Paragraph:
    runs = (Run(text=text, style=CHAR),) if text else ()
    return Paragraph(id=block_id, revision=0, runs=runs, style=replace(PARA, **extra))


def doc_of(*blocks: Block) -> Document:
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    return Document(section=section, blocks=tuple(blocks))


def lines_doc(count: int) -> Document:
    return doc_of(*(para(f"p{i}", f"line {i}") for i in range(count)))


def select_all(doc: Document) -> DocSelection:
    first = doc.blocks[0]
    last = doc.blocks[-1]
    end = u16_len(text_of_block(doc, last.id)) if last.kind == "paragraph" else 0
    return DocSelection(
        anchor=DocPosition(block_id=first.id, offset=0),
        focus=DocPosition(block_id=last.id, offset=end),
    )


def apply_all(doc: Document, ops: Sequence[Op]) -> Document:
    for op in ops:
        doc = apply_op(doc, op).doc
    return doc


def fragment(texts: Sequence[str]) -> DocFragment:
    blocks = tuple(FragmentBlock(runs=(Run(text=t, style=CHAR),), style=PARA) for t in texts)
    return DocFragment(blocks=blocks, inline=len(blocks) == 1)


def report_counters(doc: Document) -> list[str]:
    return [f"{b.kind}:{text_of_block(doc, b.id)}:{b.revision}" for b in doc.blocks]


def test_a_large_range_delete_matches_the_op_path() -> None:
    doc = lines_doc(200)
    state = EditorState(doc=doc, selection=select_all(doc))
    start, end = ordered_range(state, state.selection)
    reference = apply_all(doc, delete_range_ops(state, start, end) or [])
    deleted = with_selection_deleted(state)
    assert deleted is not None
    assert deleted.doc is not None
    assert report_counters(apply_all(doc, deleted.ops)) == report_counters(reference)


def test_a_large_range_delete_is_one_set_document_op() -> None:
    doc = lines_doc(200)
    state = EditorState(doc=doc, selection=select_all(doc))
    deleted = with_selection_deleted(state)
    assert deleted is not None
    assert len(deleted.ops) == 1
    assert isinstance(deleted.ops[0], SetDocumentOp)
    assert deleted.ops[0].doc is deleted.doc
    # Select-All leaves one empty paragraph, and it is the first block's id so a
    # following paste can still address the caret.
    after = deleted.doc
    assert after is not None
    assert [b.id for b in after.blocks] == ["p0"]
    assert text_of_block(after, "p0") == ""


def test_a_large_range_delete_rebases_bookmarks_in_one_pass() -> None:
    doc = replace(
        lines_doc(200),
        bookmarks={
            "inside": BookmarkRange(
                start=DocPosition(block_id="p10", offset=0),
                end=DocPosition(block_id="p20", offset=0),
            )
        },
    )
    state = EditorState(doc=doc, selection=select_all(doc))
    start, end = ordered_range(state, state.selection)
    reference = apply_all(doc, delete_range_ops(state, start, end) or [])
    deleted = with_selection_deleted(state)
    assert deleted is not None
    # A document full of TOC bookmarks not falls back to one op per block:
    # the range delete still happens in a single pass, and the bookmark ranges
    # are swept through the same collapses the op chain would perform.
    assert deleted.doc is not None
    assert len(deleted.ops) == 1
    assert report_counters(deleted.doc) == report_counters(reference)
    assert deleted.doc.bookmarks == {
        "inside": BookmarkRange(
            start=DocPosition(block_id="p0", offset=0),
            end=DocPosition(block_id="p0", offset=0),
        )
    }


def test_a_large_range_delete_keeps_a_bookmark_outside_the_range() -> None:
    doc = replace(
        lines_doc(200),
        bookmarks={
            "before": BookmarkRange(
                start=DocPosition(block_id="p0", offset=0),
                end=DocPosition(block_id="p0", offset=2),
            )
        },
    )
    start, end = DocPosition(block_id="p10", offset=0), DocPosition(block_id="p150", offset=0)
    state = EditorState(doc=doc, selection=DocSelection(anchor=start, focus=end))
    deleted = with_selection_deleted(state)
    assert deleted is not None
    assert deleted.doc is not None
    # The range starts after the bookmark, so its endpoints do not move.
    assert deleted.doc.bookmarks == doc.bookmarks


def test_a_large_range_delete_uses_one_pass_when_no_marker_is_covered() -> None:
    doc = replace(lines_doc(200), footnotes={"fn_a": (para("na", "A"),)})
    state = EditorState(doc=doc, selection=select_all(doc))
    deleted = with_selection_deleted(state)
    assert deleted is not None
    # A footnote registry alone is not a reason to replay one op per block; only a
    # marker inside the range needs the fine-grained cleanup.
    assert deleted.doc is not None
    assert len(deleted.ops) == 1


def test_a_large_range_delete_preserves_a_hidden_anchor_paragraph() -> None:
    blocks: list[Block] = [para(f"p{i}", f"line {i}") for i in range(200)]
    blocks[100] = Paragraph(
        id="p100",
        revision=0,
        runs=(Run(text="anchor", style=replace(CHAR, hidden=True)),),
        style=PARA,
    )
    doc = doc_of(*blocks)
    state = EditorState(doc=doc, selection=select_all(doc))
    start, end = ordered_range(state, state.selection)
    reference = apply_all(doc, delete_range_ops(state, start, end) or [])
    deleted = with_selection_deleted(state)
    assert deleted is not None and deleted.doc is not None
    after = apply_all(doc, deleted.ops)
    assert report_counters(after) == report_counters(reference)
    assert [b.id for b in after.blocks] == ["p0", "p100", "p199"]


def test_a_small_range_delete_keeps_the_op_path() -> None:
    doc = lines_doc(4)
    state = EditorState(
        doc=doc,
        selection=DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p3", offset=u16_len("line 3")),
        ),
    )
    start, end = ordered_range(state, state.selection)
    ops = delete_range_ops(state, start, end) or []
    assert len(ops) < _BULK_DELETE_MIN_OPS
    deleted = with_selection_deleted(state)
    assert deleted is not None
    assert deleted.doc is None


def test_paste_after_a_large_range_delete_is_one_op() -> None:
    doc = lines_doc(200)
    state = EditorState(doc=doc, selection=select_all(doc))
    txn = insert_fragment(fragment(["A", "B"]))(state)
    assert txn is not None
    assert len(txn.ops) == 1
    assert isinstance(txn.ops[0], SetDocumentOp)
    after = apply_all(doc, txn.ops)
    assert [text_of_block(after, b.id) for b in after.blocks] == ["A", "B"]
    assert txn.selection_after is not None
    focus = txn.selection_after.focus
    assert after.blocks[1].id == focus.block_id
    assert focus.offset == 1


def test_pasting_at_the_end_still_takes_the_bulk_path() -> None:
    doc = lines_doc(3)
    l3 = u16_len("line 2")
    state = EditorState(
        doc=doc,
        selection=DocSelection(
            anchor=DocPosition(block_id="p2", offset=l3),
            focus=DocPosition(block_id="p2", offset=l3),
        ),
    )
    txn = insert_fragment(fragment(["X", "Y"]))(state)
    assert txn is not None
    assert len(txn.ops) == 1
    after = apply_all(doc, txn.ops)
    # The caret paragraph keeps its id and absorbs the first pasted block; the
    # last pasted block shares a paragraph with the post-caret text.
    texts = [text_of_block(after, b.id) for b in after.blocks]
    assert texts == ["line 0", "line 1", "line 2X", "Y"]


def test_a_multi_block_paste_after_a_delete_consumes_the_deleted_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Force the fine-grained delete path (a bookmark) and check that the pasted
    # result does not depend on whether the delete was bulk or not.
    doc = lines_doc(200)
    state = EditorState(doc=doc, selection=select_all(doc))
    fast = insert_fragment(fragment(["A", "B"]))(state)
    monkeypatch.setattr("solidwriting.editor.commands._BULK_DELETE_MIN_OPS", 10**9)
    slow = insert_fragment(fragment(["A", "B"]))(state)
    assert fast is not None and slow is not None
    fast_doc = apply_all(doc, fast.ops)
    slow_doc = apply_all(doc, slow.ops)
    assert [text_of_block(fast_doc, b.id) for b in fast_doc.blocks] == [
        text_of_block(slow_doc, b.id) for b in slow_doc.blocks
    ]
