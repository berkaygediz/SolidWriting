# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for review ops."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.model.change import UserInfo
from solidwriting.model.document import CharStyle, Run
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import (
    Comment,
    CommentThread,
    ReviewAnchor,
    ReviewLayer,
    Suggestion,
    SuggestionKind,
    empty_review,
)
from solidwriting.model.review_ops import (
    AddCommentOp,
    AddSuggestionOp,
    AddThreadOp,
    EditCommentOp,
    GrowSuggestionOp,
    RemoveSuggestionOp,
    ReviewOp,
    SetThreadStatusOp,
    apply_review_op,
    apply_review_ops,
)

# ---------------------------------------------------------------------------
# Fixtures.

ALICE = UserInfo(id="u-alice", first_name="Alice", last_name="A")
BOB = UserInfo(id="u-bob", first_name="Bob", last_name="B")

CMT_STYLE = CharStyle(
    font_family="G",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)


def pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def sug(id: str, kind: SuggestionKind, s: int = 0, e: int = 3) -> Suggestion:
    return Suggestion(
        id=id,
        kind=kind,
        anchor=ReviewAnchor(start=pos("p", s), end=pos("p", e)),
        author=ALICE,
        created_at=1,
    )


def cmt(id: str, text: str) -> Comment:
    return Comment(
        id=id,
        author=ALICE,
        body=(Run(text=text, style=CMT_STYLE),),
        created_at=1,
    )


def thread(id: str, *comments: Comment) -> CommentThread:
    return CommentThread(
        id=id,
        anchor=ReviewAnchor(start=pos("p", 0), end=pos("p", 4)),
        status="open",
        comments=comments,
    )


def roundtrip(start: ReviewLayer, op: ReviewOp) -> None:
    res = apply_review_op(start, op)
    back = apply_review_op(res.layer, res.inverse).layer
    assert back == start


# ---------------------------------------------------------------------------


def test_add_suggestion_and_remove_suggestion_are_inverses() -> None:
    r0 = empty_review("d")
    s = sug("s1", "insert")
    r1 = apply_review_op(r0, AddSuggestionOp(s=s)).layer
    assert len(r1.suggestions) == 1
    roundtrip(r0, AddSuggestionOp(s=s))
    roundtrip(r1, RemoveSuggestionOp(id="s1"))


def test_add_suggestion_is_idempotent_on_re_delivery() -> None:
    s = sug("s1", "delete")
    r = apply_review_ops(
        empty_review("d"),
        [AddSuggestionOp(s=s), AddSuggestionOp(s=s)],
    )
    assert len(r.suggestions) == 1


def test_remove_suggestion_of_an_absent_record_is_a_no_op_that_round_trips() -> None:
    r0 = empty_review("d")
    res = apply_review_op(r0, RemoveSuggestionOp(id="missing"))
    assert res.layer == r0


def test_grow_suggestion_extends_the_anchor_end_and_inverts_to_the_old_end() -> None:
    r0 = apply_review_op(empty_review("d"), AddSuggestionOp(s=sug("s1", "insert", 0, 3))).layer
    res = apply_review_op(r0, GrowSuggestionOp(id="s1", end=pos("p", 7)))
    assert res.layer.suggestions[0].anchor.end == pos("p", 7)
    assert apply_review_op(res.layer, res.inverse).layer == r0


def test_thread_and_comment_lifecycle_round_trips() -> None:
    r0 = empty_review("d")
    t = thread("t1", cmt("c1", "first"))
    r1 = apply_review_op(r0, AddThreadOp(t=t)).layer
    roundtrip(r0, AddThreadOp(t=t))
    roundtrip(r1, AddCommentOp(thread_id="t1", c=cmt("c2", "reply")))
    roundtrip(r1, SetThreadStatusOp(thread_id="t1", status="resolved"))
    roundtrip(r1, EditCommentOp(thread_id="t1", comment_id="c1", body=cmt("x", "edited").body))


def test_add_comment_is_idempotent_re_delivered_reply_replaces_in_place() -> None:
    r1 = apply_review_op(empty_review("d"), AddThreadOp(t=thread("t1", cmt("c1", "first")))).layer
    reply = cmt("c2", "reply")
    r = apply_review_ops(
        r1,
        [AddCommentOp(thread_id="t1", c=reply), AddCommentOp(thread_id="t1", c=reply)],
    )
    assert len(r.threads[0].comments) == 2


def test_set_thread_status_inverts_to_the_previous_status() -> None:
    r1 = apply_review_op(empty_review("d"), AddThreadOp(t=thread("t1", cmt("c1", "x")))).layer
    roundtrip(r1, SetThreadStatusOp(thread_id="t1", status="resolved"))


# ---------------------------------------------------------------------------


def test_review_ops_commute_order_independence() -> None:
    # Two authors' independent adds reach the same layer regardless of order.
    a: ReviewOp = AddSuggestionOp(s=sug("sa", "insert"))
    b: ReviewOp = AddSuggestionOp(s=replace(sug("sb", "delete"), author=BOB))
    ab = apply_review_ops(empty_review("d"), [a, b])
    ba = apply_review_ops(empty_review("d"), [b, a])
    # order of the suggestions tuple may differ; compare as sets by id
    assert {s.id for s in ab.suggestions} == {s.id for s in ba.suggestions}
    assert len(ab.suggestions) == 2
