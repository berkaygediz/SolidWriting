# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for review resolve."""

from __future__ import annotations

from dataclasses import replace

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
    InsertBlockOp,
    Op,
    RemoveBlockOp,
    SplitParagraphOp,
    apply_op,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import (
    ReviewAnchor,
    ReviewLayer,
    StructuralChange,
    Suggestion,
    SuggestionKind,
    empty_review,
)
from solidwriting.model.review_ops import RemoveSuggestionOp
from solidwriting.model.review_resolve import (
    accept_all_suggestions,
    accept_suggestion,
    reject_all_suggestions,
    reject_suggestion,
)
from solidwriting.model.text import text_of_runs

# ---------------------------------------------------------------------------
# Fixtures.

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
ALICE = UserInfo(id="u", first_name="A", last_name="A")


def section() -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


def para(id: str, text: str) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(*ps: Paragraph) -> Document:
    return Document(section=section(), blocks=ps)


def body_text(doc: Document) -> list[str]:
    out: list[str] = []
    for b in doc.blocks:
        out.append(text_of_runs(b.runs) if isinstance(b, Paragraph) else f"<{b.kind}>")
    return out


def track_structural(
    doc: Document,
    op: Op,
    block_id: str,
    id: str = "s1",
    created_at: int = 1,
) -> tuple[Document, ReviewLayer]:
    """
    Apply the forward op to the live doc, capture its inverse, and record a
    structural suggestion. Returns the live (already-applied) doc + the layer
    the reviewer acts on.
    """
    res = apply_op(doc, op)
    structural = StructuralChange(op=op, inverse=res.inverse, block_id=block_id)
    s = Suggestion(
        id=id,
        kind="structural",
        anchor=ReviewAnchor(
            start=DocPosition(block_id=block_id, offset=0),
            end=DocPosition(block_id=block_id, offset=0),
        ),
        author=ALICE,
        created_at=created_at,
        structural=structural,
    )
    return res.doc, replace(empty_review("d"), suggestions=(s,))


def apply_all(doc: Document, ops: tuple[Op, ...]) -> Document:
    d = doc
    for op in ops:
        d = apply_op(d, op).doc
    return d


def point_anchor(block_id: str) -> ReviewAnchor:
    p = DocPosition(block_id=block_id, offset=0)
    return ReviewAnchor(start=p, end=p)


# ---------------------------------------------------------------------------


def test_reject_a_split_re_merges_the_paragraph() -> None:
    original = doc_of(para("p", "hello world"))
    doc, review = track_structural(
        original,
        SplitParagraphOp(at=DocPosition(block_id="p", offset=5), new_block_id="p2"),
        "p2",
    )
    assert body_text(doc) == ["hello", " world"]  # split applied to live doc

    r = reject_suggestion(doc, review, "s1")
    assert r is not None
    assert len(r.ops) == 1
    assert r.ops[0].type == "mergeParagraphs"
    restored = apply_all(doc, r.ops)
    assert body_text(restored) == ["hello world"]  # back to one paragraph
    assert r.review_ops == (RemoveSuggestionOp(id="s1"),)


def test_accept_a_split_is_a_pure_record_drop() -> None:
    original = doc_of(para("p", "hello world"))
    doc, review = track_structural(
        original,
        SplitParagraphOp(at=DocPosition(block_id="p", offset=5), new_block_id="p2"),
        "p2",
    )
    r = accept_suggestion(doc, review, "s1")
    assert r is not None
    assert len(r.ops) == 0  # nothing to do - already applied
    assert r.review_ops == (RemoveSuggestionOp(id="s1"),)


def test_reject_a_remove_block_re_inserts_the_block_at_its_original_index() -> None:
    original = doc_of(para("p", "keep"), para("q", "gone"), para("r", "tail"))
    doc, review = track_structural(original, RemoveBlockOp(block_id="q"), "q")
    assert body_text(doc) == ["keep", "tail"]  # q removed in live doc

    r = reject_suggestion(doc, review, "s1")
    assert r is not None
    restored = apply_all(doc, r.ops)
    assert body_text(restored) == ["keep", "gone", "tail"]  # q is back, in place


def test_reject_an_insert_block_removes_the_inserted_block() -> None:
    original = doc_of(para("p", "a"), para("q", "b"))
    fresh = para("new", "inserted")
    doc, review = track_structural(original, InsertBlockOp(index=1, block=fresh), "new")
    assert body_text(doc) == ["a", "inserted", "b"]

    r = reject_suggestion(doc, review, "s1")
    assert r is not None
    restored = apply_all(doc, r.ops)
    assert body_text(restored) == ["a", "b"]


def test_reject_all_reverses_a_split_and_insert_paste_newest_first() -> None:
    # Simulate a 2-block paste decomposed into: split at the caret, then insert a
    # block between the halves. rejectAll must undo the insert THEN the split.
    original = doc_of(para("p", "hello world"))
    split_op: Op = SplitParagraphOp(
        at=DocPosition(block_id="p", offset=5), new_block_id="p2"
    )
    r1 = apply_op(original, split_op)
    fresh = para("pasted", "PASTED")
    insert_op: Op = InsertBlockOp(index=1, block=fresh)
    r2 = apply_op(r1.doc, insert_op)
    live = r2.doc
    assert body_text(live) == ["hello", "PASTED", " world"]

    review = replace(
        empty_review("d"),
        suggestions=(
            Suggestion(
                id="split",
                kind="structural",
                anchor=point_anchor("p2"),
                author=ALICE,
                created_at=1,
                group_id="g",
                structural=StructuralChange(op=split_op, inverse=r1.inverse, block_id="p2"),
            ),
            Suggestion(
                id="ins",
                kind="structural",
                anchor=point_anchor("pasted"),
                author=ALICE,
                created_at=2,
                group_id="g",
                structural=StructuralChange(op=insert_op, inverse=r2.inverse, block_id="pasted"),
            ),
        ),
    )

    res = reject_all_suggestions(live, review)
    assert [o.type for o in res.ops] == ["removeBlock", "mergeParagraphs"]  # newest first
    restored = apply_all(live, res.ops)
    assert body_text(restored) == ["hello world"]  # fully back to baseline


# ---------------------------------------------------------------------------



def test_resolve_of_an_unknown_suggestion_id_is_none() -> None:
    doc = doc_of(para("p", "hello world"))
    review = empty_review("d")
    assert accept_suggestion(doc, review, "nope") is None
    assert reject_suggestion(doc, review, "nope") is None


def _text_sug(id: str, kind: SuggestionKind, s: int, e: int) -> Suggestion:
    return Suggestion(
        id=id,
        kind=kind,
        anchor=ReviewAnchor(
            start=DocPosition(block_id="p", offset=s), end=DocPosition(block_id="p", offset=e)
        ),
        author=ALICE,
        created_at=1,
    )


def test_accept_delete_range_suggestion_deletes_its_text() -> None:
    doc = doc_of(para("p", "hello world"))
    review = replace(empty_review("d"), suggestions=(_text_sug("s1", "delete", 0, 5),))
    r = accept_suggestion(doc, review, "s1")
    assert r is not None
    assert r.ops == (DeleteRangeOp(block_id="p", start=0, end=5),)
    assert r.review_ops == (RemoveSuggestionOp(id="s1"),)
    assert body_text(apply_all(doc, r.ops)) == [" world"]

    rejected = reject_suggestion(doc, review, "s1")
    assert rejected is not None
    assert rejected.ops == ()  # delete → keep text, drop record


def test_reject_insert_suggestion_deletes_the_inserted_text() -> None:
    doc = doc_of(para("p", "hello world"))
    review = replace(empty_review("d"), suggestions=(_text_sug("s1", "insert", 0, 5),))
    r = reject_suggestion(doc, review, "s1")
    assert r is not None
    assert r.ops == (DeleteRangeOp(block_id="p", start=0, end=5),)
    assert body_text(apply_all(doc, r.ops)) == [" world"]

    accepted = accept_suggestion(doc, review, "s1")
    assert accepted is not None
    assert accepted.ops == ()  # insert → already live, drop record


def test_reject_format_suggestion_reapplies_the_inverse_patch() -> None:
    italic = replace(CHAR, italic=True)
    doc = Document(
        section=section(),
        blocks=(
            Paragraph(
                id="p",
                revision=0,
                runs=(Run(text="hello", style=italic), Run(text=" world", style=italic)),
                style=PARA,
            ),
        ),
    )
    # The format suggestion italicized [0,5) - its exact inverse clears it again.
    s = replace(_text_sug("s1", "format", 0, 5), patch={"italic": True}, inverse={"italic": False})
    review = replace(empty_review("d"), suggestions=(s,))

    r = reject_suggestion(doc, review, "s1")
    assert r is not None
    assert len(r.ops) == 1
    assert r.ops[0].type == "setRuns"
    after = apply_all(doc, r.ops)
    block = after.blocks[0]
    assert isinstance(block, Paragraph)
    assert text_of_runs(block.runs) == "hello world"
    assert len(block.runs) == 2  # inverse patch is scoped to [0, 5)
    assert block.runs[0].style.italic is False  # inverse patch re-applied
    assert block.runs[1].style.italic is True  # outside the anchor: untouched
    assert r.review_ops == (RemoveSuggestionOp(id="s1"),)

    accepted = accept_suggestion(doc, review, "s1")
    assert accepted is not None
    assert accepted.ops == ()  # format → already applied, drop record


def test_accept_all_folds_text_records_back_to_front_in_document_order() -> None:
    doc = doc_of(para("p", "hello world"))
    review = replace(
        empty_review("d"),
        suggestions=(_text_sug("low", "delete", 0, 5), _text_sug("high", "delete", 6, 11)),
    )
    res = accept_all_suggestions(doc, review)
    # Later offsets first so earlier coordinates stay valid as ranges collapse.
    assert res.ops == (
        DeleteRangeOp(block_id="p", start=6, end=11),
        DeleteRangeOp(block_id="p", start=0, end=5),
    )
    assert body_text(apply_all(doc, res.ops)) == [" "]
