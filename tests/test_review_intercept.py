# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for `` - the commit-boundary rewrite."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.intercept import intercept
from solidwriting.editor.state import Transaction
from solidwriting.model.change import UserInfo
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import (
    DeleteRangeOp,
    InsertRunsOp,
    InsertTextOp,
    MergeParagraphsOp,
    RemoveBlockOp,
    SetRunsOp,
    SplitParagraphOp,
    apply_op,
    apply_style_patch_to_runs,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.review_model import ReviewAnchor, ReviewLayer, Suggestion, empty_review
from solidwriting.model.review_ops import apply_review_ops
from solidwriting.model.review_resolve import reject_all_suggestions
from solidwriting.model.text import text_of_runs

# ---------------------------------------------------------------------------
# Fixtures.


def section() -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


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
ALICE = UserInfo(id="u-alice", first_name="Alice", last_name="A")
BOB = UserInfo(id="u-bob", first_name="Bob", last_name="B")


def para(id: str, text: str) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(*ps: Paragraph) -> Document:
    return Document(section=section(), blocks=ps)


def pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def caret(block_id: str, offset: int) -> DocSelection:
    p = pos(block_id, offset)
    return DocSelection(anchor=p, focus=p)


def tr(
    ops: list,
    block_id: str,
    offset: int,
    origin: str = "typing",
) -> Transaction:
    return Transaction(
        ops=list(ops),
        selection_after=caret(block_id, offset),
        origin=origin,  # type: ignore[arg-type]
    )


def insert_record(
    id: str,
    block_id: str,
    s: int,
    e: int,
    author: UserInfo = ALICE,
) -> Suggestion:
    return Suggestion(
        id=id,
        kind="insert",
        anchor=ReviewAnchor(start=pos(block_id, s), end=pos(block_id, e)),
        author=author,
        created_at=1,
    )


def with_suggestions(*ss: Suggestion) -> ReviewLayer:
    return replace(empty_review("d"), suggestions=ss)


# ---------------------------------------------------------------------------


def test_fresh_insertion_point_creates_one_insert_suggestion_in_post_insert_coords() -> None:
    """fresh insertion point creates one insert suggestion in post-insert coords"""
    doc = doc_of(para("p", "hello"))
    t = tr([InsertTextOp(at=pos("p", 5), text="XYZ")], "p", 8)
    r = intercept(t, empty_review("d"), doc, ALICE, 100)
    assert r.core.ops == t.ops  # text still really inserted
    assert len(r.review_ops) == 1
    op = r.review_ops[0]
    assert op.type == "addSuggestion"
    assert op.s.kind == "insert"
    assert op.s.anchor == ReviewAnchor(start=pos("p", 5), end=pos("p", 8))
    assert op.s.author.id == "u-alice"


def test_typing_at_the_end_of_the_authors_own_insertion_adds_no_new_record() -> None:
    """typing at the end of the author's own insertion adds NO new record (rebase grows it)"""
    doc = doc_of(para("p", "helloXYZ"))
    # 'XYZ' already an insert record
    layer = with_suggestions(insert_record("s1", "p", 5, 8))
    t = tr([InsertTextOp(at=pos("p", 8), text="Q")], "p", 9)
    r = intercept(t, layer, doc, ALICE, 100)
    assert r.core.ops == t.ops
    assert len(r.review_ops) == 0


def test_typing_into_the_middle_of_someone_elses_insertion_records_for_the_author() -> None:
    """typing into the middle of someone else's insertion still creates the author's own record"""
    doc = doc_of(para("p", "helloXYZ"))
    layer = with_suggestions(insert_record("s1", "p", 5, 8, BOB))
    t = tr([InsertTextOp(at=pos("p", 6), text="Q")], "p", 7)
    r = intercept(t, layer, doc, ALICE, 100)
    assert len(r.review_ops) == 1  # not Alice's insert → new record


# ---------------------------------------------------------------------------


def test_deleting_original_text_is_non_destructive_drops_the_core_delete() -> None:
    """deleting original text is non-destructive: drops the core delete, marks deleted"""
    doc = doc_of(para("p", "hello world"))
    t = tr([DeleteRangeOp(block_id="p", start=0, end=5)], "p", 0)
    r = intercept(t, empty_review("d"), doc, ALICE, 100)
    assert len(r.core.ops) == 0  # text stays
    assert r.core.selection_after == caret("p", 0)
    assert len(r.review_ops) == 1
    op = r.review_ops[0]
    assert op.type == "addSuggestion"
    assert op.s.kind == "delete"
    assert op.s.anchor == ReviewAnchor(start=pos("p", 0), end=pos("p", 5))


def test_deleting_the_authors_own_pending_insertion_is_a_real_delete() -> None:
    """deleting the author's OWN pending insertion is a real delete """ \
        """(no record; rebase shrinks it)"""
    doc = doc_of(para("p", "helloXYZ"))
    layer = with_suggestions(insert_record("s1", "p", 5, 8))  # alice inserted 'XYZ'
    t = tr([DeleteRangeOp(block_id="p", start=5, end=8)], "p", 5)
    r = intercept(t, layer, doc, ALICE, 100)
    assert r.core.ops == t.ops  # really deleted
    assert len(r.review_ops) == 0


def test_a_mixed_delete_marks_the_whole_range_deleted() -> None:
    """A mixed delete (own insert + original) marks the whole range deleted."""
    doc = doc_of(para("p", "helloXYZworld"))
    layer = with_suggestions(insert_record("s1", "p", 5, 8))
    # covers XYZ + 'world'
    t = tr([DeleteRangeOp(block_id="p", start=5, end=13)], "p", 5)
    r = intercept(t, layer, doc, ALICE, 100)
    assert len(r.core.ops) == 0  # not fully covered → non-destructive
    assert len(r.review_ops) == 1


# ---------------------------------------------------------------------------


def test_a_style_only_setruns_becomes_a_format_suggestion_with_patch_and_inverse() -> None:
    """a style-only setRuns becomes a format suggestion with patch + inverse"""
    doc = doc_of(para("p", "hello world"))
    b0 = doc.blocks[0]
    new_runs = apply_style_patch_to_runs(
        b0.runs if isinstance(b0, Paragraph) else (), 0, 5, {"bold": True}
    )
    t = tr([SetRunsOp(block_id="p", runs=new_runs)], "p", 5, "command")
    r = intercept(t, empty_review("d"), doc, ALICE, 100)
    assert r.core.ops == t.ops  # restyle applied as-is
    assert len(r.review_ops) == 1
    op = r.review_ops[0]
    assert op.type == "addSuggestion"
    assert op.s.kind == "format"
    assert op.s.anchor == ReviewAnchor(start=pos("p", 0), end=pos("p", 5))
    assert op.s.patch == {"bold": True}
    assert op.s.inverse == {"bold": False}


# ---------------------------------------------------------------------------


def test_splitparagraph_stays_in_core_and_yields_one_structural_suggestion() -> None:
    """splitParagraph stays in core and yields one structural suggestion carrying op + inverse"""
    doc = doc_of(para("p", "hello"))
    t = tr([SplitParagraphOp(at=pos("p", 2), new_block_id="p2")], "p2", 0)
    r = intercept(t, empty_review("d"), doc, ALICE, 100)
    assert r.core.ops == t.ops  # split really applied (doc stays live)
    assert len(r.review_ops) == 1
    op = r.review_ops[0]
    assert op.type == "addSuggestion"
    assert op.s.kind == "structural"
    assert op.s.structural is not None
    assert op.s.structural.op == t.ops[0]
    assert op.s.structural.block_id == "p2"  # hangs on the created block
    assert op.s.structural.inverse == MergeParagraphsOp(first_block_id="p")


def test_removeblock_keeps_the_text_in_core_and_tracks_it() -> None:
    """removeBlock keeps the text in core (no destructive op dropped) and tracks it"""
    doc = doc_of(para("p", "keep"), para("q", "gone"))
    t = tr([RemoveBlockOp(block_id="q")], "p", 0)
    r = intercept(t, empty_review("d"), doc, ALICE, 100)
    # The remove still runs in core; rejecting re-inserts via the stored inverse.
    assert r.core.ops == t.ops
    op = r.review_ops[0]
    assert op.type == "addSuggestion"
    assert op.s.kind == "structural"
    assert op.s.structural is not None
    assert op.s.structural.block_id == "q"
    assert op.s.structural.inverse.type == "insertBlock"


def test_a_structural_op_on_a_missing_block_passes_through_untracked() -> None:
    """a structural op on a missing block passes through untracked"""
    doc = doc_of(para("p", "hello"))
    t = tr([MergeParagraphsOp(first_block_id="nope")], "p", 0)
    r = intercept(t, empty_review("d"), doc, ALICE, 100)
    assert r.core is t
    assert len(r.review_ops) == 0


# Mirror the runtime commit: apply the rewritten core ops to the doc (the
# review layer is review-op-only here, so no anchor rebase is needed beyond what
# intercept already baked in), then apply the emitted review ops. Returns the
# committed doc + layer the reviewer acts on.
def commit_intercept_result(
    doc: Document, r
) -> tuple[Document, ReviewLayer]:
    d = doc
    for op in r.core.ops:
        d = apply_op(d, op).doc
    review = apply_review_ops(empty_review("d"), r.review_ops)
    return d, review


def body_text(d: Document) -> list[str]:
    return [
        text_of_runs(b.runs) if isinstance(b, Paragraph) else f"<{b.kind}>"
        for b in d.blocks
    ]


def run(text: str) -> Run:
    return Run(text=text, style=CHAR)


# ---------------------------------------------------------------------------


def test_a_multi_block_paste_applies_structure_and_text_to_core_with_grouped_suggestions() -> None:
    """a multi-block paste applies structure+text to core and emits grouped suggestions"""
    doc = doc_of(para("p", "hello world"))
    # Paste "FOO\nBAR" at offset 5: split, insert into the new tail, then more.
    t = tr(
        [
            SplitParagraphOp(at=pos("p", 5), new_block_id="p2"),
            InsertRunsOp(at=pos("p", 5), runs=(run("FOO"),)),
            InsertRunsOp(at=pos("p2", 0), runs=(run("BAR"),)),
        ],
        "p2",
        3,
    )
    r = intercept(t, empty_review("d"), doc, ALICE, 100)
    assert len(r.core.ops) == 3  # all structure+text really applied
    assert len(r.review_ops) == 3  # one structural + two inserts
    groups = {
        op.s.group_id if op.type == "addSuggestion" else None
        for op in r.review_ops
    }
    assert len(groups) == 1  # one shared groupId - accept/reject as a unit
    assert next(iter(groups))


def test_paste_then_reject_all_restores_the_original_single_paragraph() -> None:
    """paste then reject-all restores the original single paragraph"""
    original = doc_of(para("p", "hello world"))
    t = tr(
        [
            SplitParagraphOp(at=pos("p", 5), new_block_id="p2"),
            InsertRunsOp(at=pos("p", 5), runs=(run("FOO"),)),
            InsertRunsOp(at=pos("p2", 0), runs=(run("BAR"),)),
        ],
        "p2",
        3,
    )
    r = intercept(t, empty_review("d"), original, ALICE, 100)
    doc, review = commit_intercept_result(original, r)
    assert body_text(doc) == ["helloFOO", "BAR world"]  # pasted live

    res = reject_all_suggestions(doc, review)
    d = doc
    for op in res.ops:
        d = apply_op(d, op).doc
    assert body_text(d) == ["hello world"]  # fully reverted


def test_cross_paragraph_delete_is_tracked_and_reject_all_leaves_the_text() -> None:
    """cross-paragraph delete is tracked: text stays, reject-all is a no-op leaving it"""
    # Select from p:2 to q:2 and delete: deleteRange p[2..5], deleteRange q[0..2],
    # mergeParagraphs(p). Tracked → text kept, paragraphs unmerged in core.
    original = doc_of(para("p", "hello"), para("q", "world"))
    t = tr(
        [
            DeleteRangeOp(block_id="p", start=2, end=5),
            DeleteRangeOp(block_id="q", start=0, end=2),
            MergeParagraphsOp(first_block_id="p"),
        ],
        "p",
        2,
    )
    r = intercept(t, empty_review("d"), original, ALICE, 100)
    # Both deletes became overlay records (dropped from core); only the merge runs.
    adds = [op for op in r.review_ops if op.type == "addSuggestion"]
    assert len(adds) == 3  # two delete records + one structural (merge)
    kinds = sorted(op.s.kind for op in adds)
    assert kinds == ["delete", "delete", "structural"]

    doc, review = commit_intercept_result(original, r)
    # Merge ran (one paragraph) but no text was destroyed.
    assert body_text(doc) == ["helloworld"]

    res = reject_all_suggestions(doc, review)
    d = doc
    for op in res.ops:
        d = apply_op(d, op).doc
    assert body_text(d) == ["hello", "world"]  # structure + text restored
