# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
Unlike core ops, these never move text - any two ReviewOps commute (OT between
them is the identity) and re-delivery is idempotent. The clean separation that
lets the review layer be an extension instead of a fork of the OT core: CORE
ops move text and rebase review anchors (see :mod:`solidwriting.model.review_rebase`);
REVIEW ops mutate records and never move text. Neither transforms against the
other.

:func:`apply_review_op` returns the new layer plus the op's exact INVERSE,
mirroring the core :func:`solidwriting.model.ops.apply_op` contract, so the editor's
(separate) review-undo channel is free.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from solidwriting.model.change import UserInfo
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import (
    Comment,
    CommentThread,
    Fragment,
    ReviewLayer,
    Suggestion,
    ThreadStatus,
)

__all__ = [
    "AddCommentOp",
    "AddSuggestionOp",
    "AddThreadOp",
    "EditCommentOp",
    "GrowSuggestionOp",
    "RemoveCommentOp",
    "RemoveSuggestionOp",
    "RemoveThreadOp",
    "ReviewApplyResult",
    "ReviewOp",
    "ReviewOpEnvelope",
    "SetThreadStatusOp",
    "apply_review_op",
    "apply_review_ops",
]


# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class AddSuggestionOp:

    type: Literal["addSuggestion"] = "addSuggestion"
    s: Suggestion


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoveSuggestionOp:

    type: Literal["removeSuggestion"] = "removeSuggestion"
    id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class GrowSuggestionOp:

    type: Literal["growSuggestion"] = "growSuggestion"
    id: str
    end: DocPosition


@dataclass(frozen=True, slots=True, kw_only=True)
class AddThreadOp:

    type: Literal["addThread"] = "addThread"
    t: CommentThread


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoveThreadOp:

    type: Literal["removeThread"] = "removeThread"
    id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AddCommentOp:

    type: Literal["addComment"] = "addComment"
    thread_id: str
    c: Comment


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoveCommentOp:

    type: Literal["removeComment"] = "removeComment"
    thread_id: str
    comment_id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class EditCommentOp:

    type: Literal["editComment"] = "editComment"
    thread_id: str
    comment_id: str
    body: Fragment


@dataclass(frozen=True, slots=True, kw_only=True)
class SetThreadStatusOp:

    type: Literal["setThreadStatus"] = "setThreadStatus"
    thread_id: str
    status: ThreadStatus


ReviewOp = (
    AddSuggestionOp
    | RemoveSuggestionOp
    | GrowSuggestionOp
    | AddThreadOp
    | RemoveThreadOp
    | AddCommentOp
    | RemoveCommentOp
    | EditCommentOp
    | SetThreadStatusOp
)


@dataclass(frozen=True, slots=True)
class ReviewOpEnvelope:
    """
    ``depends_on_seq`` is the core document version the op's anchor depends on
    (causal delivery - the receiver holds it until its doc has reached that
    version); ``author`` is shared by the sync client and the backend review
    store.
    """

    op: ReviewOp
    depends_on_seq: int
    author: UserInfo | None = None


@dataclass(frozen=True, slots=True)
class ReviewApplyResult:

    layer: ReviewLayer
    # Exact inverse for the review-undo channel; a no-op inverse (e.g. removing
    # a record that was already absent) round-trips to the same op so undo is
    # safe.
    inverse: ReviewOp


# ---------------------------------------------------------------------------


def _find_suggestion(layer: ReviewLayer, id: str) -> Suggestion | None:
    for s in layer.suggestions:
        if s.id == id:
            return s
    return None


def _find_thread(layer: ReviewLayer, id: str) -> CommentThread | None:
    for t in layer.threads:
        if t.id == id:
            return t
    return None


def _put_suggestion(layer: ReviewLayer, s: Suggestion) -> ReviewLayer:
    """Upsert a suggestion by id (replace if present → idempotent on re-delivery)."""
    items = list(layer.suggestions)
    for i, x in enumerate(items):
        if x.id == s.id:
            items[i] = s
            break
    else:
        items.append(s)
    return replace(layer, suggestions=tuple(items))


def _put_thread(layer: ReviewLayer, t: CommentThread) -> ReviewLayer:
    """Upsert a thread by id (replace if present → idempotent on re-delivery)."""
    items = list(layer.threads)
    for i, x in enumerate(items):
        if x.id == t.id:
            items[i] = t
            break
    else:
        items.append(t)
    return replace(layer, threads=tuple(items))


def apply_review_op(layer: ReviewLayer, op: ReviewOp) -> ReviewApplyResult:
    match op.type:
        case "addSuggestion":
            prev_s = _find_suggestion(layer, op.s.id)
            return ReviewApplyResult(
                layer=_put_suggestion(layer, op.s),
                # Re-adding over an existing record: inverse restores the prior one.
                inverse=(
                    AddSuggestionOp(s=prev_s)
                    if prev_s is not None
                    else RemoveSuggestionOp(id=op.s.id)
                ),
            )

        case "removeSuggestion":
            prev_s = _find_suggestion(layer, op.id)
            if prev_s is None:
                return ReviewApplyResult(layer=layer, inverse=RemoveSuggestionOp(id=op.id))
            return ReviewApplyResult(
                layer=replace(
                    layer, suggestions=tuple(s for s in layer.suggestions if s.id != op.id)
                ),
                inverse=AddSuggestionOp(s=prev_s),
            )

        case "growSuggestion":
            prev_s = _find_suggestion(layer, op.id)
            if prev_s is None:
                return ReviewApplyResult(
                    layer=layer, inverse=GrowSuggestionOp(id=op.id, end=op.end)
                )
            return ReviewApplyResult(
                layer=_put_suggestion(
                    layer, replace(prev_s, anchor=replace(prev_s.anchor, end=op.end))
                ),
                inverse=GrowSuggestionOp(id=op.id, end=prev_s.anchor.end),
            )

        case "addThread":
            prev_t = _find_thread(layer, op.t.id)
            return ReviewApplyResult(
                layer=_put_thread(layer, op.t),
                inverse=(
                    AddThreadOp(t=prev_t) if prev_t is not None else RemoveThreadOp(id=op.t.id)
                ),
            )

        case "removeThread":
            prev_t = _find_thread(layer, op.id)
            if prev_t is None:
                return ReviewApplyResult(layer=layer, inverse=RemoveThreadOp(id=op.id))
            return ReviewApplyResult(
                layer=replace(layer, threads=tuple(t for t in layer.threads if t.id != op.id)),
                inverse=AddThreadOp(t=prev_t),
            )

        case "addComment":
            t = _find_thread(layer, op.thread_id)
            if t is None:
                return ReviewApplyResult(
                    layer=layer,
                    inverse=RemoveCommentOp(thread_id=op.thread_id, comment_id=op.c.id),
                )
            # Idempotent: a re-delivered comment replaces in place, never duplicates.
            if any(c.id == op.c.id for c in t.comments):
                comments = tuple(op.c if c.id == op.c.id else c for c in t.comments)
            else:
                comments = (*t.comments, op.c)
            return ReviewApplyResult(
                layer=_put_thread(layer, replace(t, comments=comments)),
                inverse=RemoveCommentOp(thread_id=op.thread_id, comment_id=op.c.id),
            )

        case "removeComment":
            t = _find_thread(layer, op.thread_id)
            prev_c = (
                None
                if t is None
                else next((c for c in t.comments if c.id == op.comment_id), None)
            )
            if t is None or prev_c is None:
                return ReviewApplyResult(
                    layer=layer,
                    inverse=RemoveCommentOp(thread_id=op.thread_id, comment_id=op.comment_id),
                )
            return ReviewApplyResult(
                layer=_put_thread(
                    layer,
                    replace(t, comments=tuple(c for c in t.comments if c.id != op.comment_id)),
                ),
                inverse=AddCommentOp(thread_id=op.thread_id, c=prev_c),
            )

        case "editComment":
            t = _find_thread(layer, op.thread_id)
            prev_c = (
                None
                if t is None
                else next((c for c in t.comments if c.id == op.comment_id), None)
            )
            if t is None or prev_c is None:
                return ReviewApplyResult(
                    layer=layer,
                    inverse=EditCommentOp(
                        thread_id=op.thread_id, comment_id=op.comment_id, body=op.body
                    ),
                )
            return ReviewApplyResult(
                layer=_put_thread(
                    layer,
                    replace(
                        t,
                        comments=tuple(
                            replace(c, body=op.body) if c.id == op.comment_id else c
                            for c in t.comments
                        ),
                    ),
                ),
                inverse=EditCommentOp(
                    thread_id=op.thread_id, comment_id=op.comment_id, body=prev_c.body
                ),
            )

        case "setThreadStatus":
            t = _find_thread(layer, op.thread_id)
            if t is None:
                return ReviewApplyResult(
                    layer=layer,
                    inverse=SetThreadStatusOp(thread_id=op.thread_id, status=op.status),
                )
            return ReviewApplyResult(
                layer=_put_thread(layer, replace(t, status=op.status)),
                inverse=SetThreadStatusOp(thread_id=op.thread_id, status=t.status),
            )


def apply_review_ops(layer: ReviewLayer, ops: Sequence[ReviewOp]) -> ReviewLayer:
    out = layer
    for op in ops:
        out = apply_review_op(out, op).layer
    return out
