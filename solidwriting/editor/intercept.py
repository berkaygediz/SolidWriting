# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Suggestion-mode interceptor - the commit-boundary rewrite."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace
from typing import Any

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.state import Transaction
from solidwriting.model.change import UserInfo
from solidwriting.model.document import CharStyle, Document, Run
from solidwriting.model.ids import fresh_id
from solidwriting.model.ops import Op, apply_op
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import (
    ReviewAnchor,
    ReviewLayer,
    StructuralChange,
    Suggestion,
    SuggestionKind,
)
from solidwriting.model.review_ops import AddSuggestionOp, ReviewOp, apply_review_op
from solidwriting.model.review_rebase import MapPosition, rebase_review
from solidwriting.model.text import block_by_id, text_of_runs

__all__ = ["InterceptResult", "intercept"]


@dataclass(frozen=True, slots=True)
class InterceptResult:

    # The rewritten transaction the runtime commits (the ORIGINAL one when the
    # op was untracked - identity preserved, see
    # intercept's single-op fast path).
    core: Transaction
    # Review-layer ops applied AFTER the core ops (post-core coordinates).
    review_ops: tuple[ReviewOp, ...]


@dataclass(frozen=True, slots=True)
class _Interval:

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _FormatDelta:

    start: int
    end: int
    patch: dict[str, Any]
    inverse: dict[str, Any]


def _pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def _author_inserts_in(
    review: ReviewLayer, block_id: str, author_id: str
) -> list[_Interval]:
    out: list[_Interval] = []
    for s in review.suggestions:
        if (
            s.kind == "insert"
            and s.author.id == author_id
            and s.anchor.start.block_id == block_id
            and s.anchor.end.block_id == block_id
        ):
            out.append(_Interval(start=s.anchor.start.offset, end=s.anchor.end.offset))
    return out


def _fully_covered(s: int, e: int, intervals: Sequence[_Interval]) -> bool:
    """
    Sweep: sort, merge, check a single merged interval contains [s, e).
    """
    if s >= e:
        return True
    cursor = s
    for iv in sorted(intervals, key=lambda x: x.start):
        if iv.start > cursor:
            break  # gap before cursor -> not covered
        if iv.end > cursor:
            cursor = iv.end
        if cursor >= e:
            return True
    return cursor >= e


def _extends_author_insert(
    review: ReviewLayer, block_id: str, offset: int, author_id: str
) -> bool:
    """
    Does the insert offset extend an existing author insertion (so rebase will
    grow it and we must NOT add a duplicate record)? True when O is inside
    ``(start, end]`` - at-end (append, the typing case) or strictly inside.
    """
    return any(
        iv.start < offset <= iv.end
        for iv in _author_inserts_in(review, block_id, author_id)
    )


def _style_at_char(runs: Sequence[Run], i: int) -> CharStyle | None:
    """Returns the style of the run containing ``i``; past the end, the last run's
    style."""
    cum = 0
    for r in runs:
        end = cum + u16_len(r.text)  # r.text.length is UTF-16
        if cum <= i < end:
            return r.style
        cum = end
    return runs[-1].style if runs else None


def _strict_neq(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is not b
    if isinstance(a, (str, bool, int, float)) and isinstance(b, (str, bool, int, float)):
        return a != b
    return a is not b


def _style_delta(old_s: CharStyle, new_s: CharStyle) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    The keys whose values differ between two styles, with old (inverse) + new
    (patch) values. Approximate for mixed-style ranges (uses the style at the
    range start) - exact for the common uniform-format case.
    """
    patch: dict[str, Any] = {}
    inverse: dict[str, Any] = {}
    names: list[str] = []
    seen: set[str] = set()
    for f in fields(old_s) + fields(new_s):
        if f.name not in seen:
            seen.add(f.name)
            names.append(f.name)
    for name in names:
        old_v = getattr(old_s, name)
        new_v = getattr(new_s, name)
        if _strict_neq(old_v, new_v):
            patch[name] = new_v
            inverse[name] = old_v
    return patch, inverse


def _detect_format(old_runs: Sequence[Run], new_runs: Sequence[Run]) -> _FormatDelta | None:
    """
    Returns the covered ``[first, last)`` range + the style delta, or None if
    it's a text change (or the runs are identical).
    """
    old_text = text_of_runs(old_runs)
    if old_text != text_of_runs(new_runs):
        return None  # not a pure restyle
    length = u16_len(old_text)  # run text is UTF-16
    first = -1
    last = -1
    for i in range(length):
        a = _style_at_char(old_runs, i)
        b = _style_at_char(new_runs, i)
        if a is None or b is None:
            continue
        if _style_delta(a, b)[0]:
            if first < 0:
                first = i
            last = i + 1
    if first < 0:
        return None  # identical
    a = _style_at_char(old_runs, first)
    b = _style_at_char(new_runs, first)
    if a is None or b is None:
        return None
    patch, inverse = _style_delta(a, b)
    return _FormatDelta(start=first, end=last, patch=patch, inverse=inverse)


def _mk_suggestion(
    kind: SuggestionKind,
    block_id: str,
    s: int,
    e: int,
    author: UserInfo,
    now: int,
    *,
    group_id: str | None = None,
    patch: Mapping[str, Any] | None = None,
    inverse: Mapping[str, Any] | None = None,
    structural: StructuralChange | None = None,
) -> Suggestion:
    return Suggestion(
        id=fresh_id(),
        kind=kind,
        anchor=ReviewAnchor(start=_pos(block_id, s), end=_pos(block_id, e)),
        author=author,
        created_at=now,
        patch=patch,
        inverse=inverse,
        structural=structural,
        group_id=group_id,
    )


def _structural_block_id(op: Op) -> str | None:
    """
    The block a structural op hangs on for GC (its disappearance kills the
    record). For removeBlock that's the still-present (text kept) block; for the
    others it's the created / merged-into / host-table block.
    """
    match op.type:
        case "splitParagraph":
            return op.new_block_id
        case "mergeParagraphs":
            return op.first_block_id
        case "insertBlock":
            return op.block.id
        case "removeBlock":
            return op.block_id
        case (
            "insertTableRow"
            | "removeTableRow"
            | "insertTableColumn"
            | "removeTableColumn"
        ):
            return op.table_id
        case _:
            return None


def _mk_structural(
    op: Op,
    doc: Document,
    author: UserInfo,
    now: int,
    group_id: str | None = None,
) -> Suggestion | None:
    """
    Build a structural suggestion for an already-buildable core op, harvesting
    the op's EXACT inverse from apply_op (run against the pre-op doc - the result
    doc is discarded; we only keep the inverse). The forward op stays in core so
    the doc stays live; reject re-applies the stored inverse.
    """
    block_id = _structural_block_id(op)
    if block_id is None:
        return None
    try:
        inverse = apply_op(doc, op).inverse
    except Exception:  # noqa: BLE001
        return None
    structural = StructuralChange(op=op, inverse=inverse, block_id=block_id)
    # Degenerate point anchor on the block; paint uses a block-level change-bar.
    return _mk_suggestion(
        "structural", block_id, 0, 0, author, now, group_id=group_id, structural=structural
    )


def _pass_through(trn: Transaction) -> InterceptResult:
    return InterceptResult(core=trn, review_ops=())


@dataclass(frozen=True, slots=True)
class _OpRewrite:

    # The core ops to actually run (the op itself, or () when it became a
    # non-destructive overlay).
    core_ops: tuple[Op, ...]
    # The review ops to emit, in CURRENT running-doc coordinates (the driver
    # rebases them forward through later ops).
    review_ops: tuple[ReviewOp, ...]


def _intercept_one(
    op: Op,
    review: ReviewLayer,
    doc: Document,
    author: UserInfo,
    now: int,
    group_id: str | None = None,
) -> _OpRewrite:
    """
    Route ONE op through the tracked/structural logic against the running doc +
    running review. Pure: returns the rewrite; the driver advances the run
    state. ``group_id`` (multi-op transactions) bundles every record from one
    user action.
    """
    match op.type:
        case "insertText" | "insertRuns":
            block_id = op.at.block_id
            offset = op.at.offset
            if block_by_id(doc, block_id) is None:
                return _OpRewrite(core_ops=(op,), review_ops=())  # dangling target
            if op.type == "insertText":
                length = u16_len(op.text)
            else:
                length = u16_len(text_of_runs(op.runs))
            if length == 0:
                return _OpRewrite(core_ops=(op,), review_ops=())
            # Contiguous typing extends an existing record via rebase - no new record.
            if _extends_author_insert(review, block_id, offset, author.id):
                return _OpRewrite(core_ops=(op,), review_ops=())
            # Fresh insertion point: anchor is the inserted span in POST-insert coords.
            s = _mk_suggestion(
                "insert", block_id, offset, offset + length, author, now, group_id=group_id
            )
            return _OpRewrite(core_ops=(op,), review_ops=(AddSuggestionOp(s=s),))

        case "deleteRange":
            if op.start >= op.end or block_by_id(doc, op.block_id) is None:
                return _OpRewrite(core_ops=(op,), review_ops=())
            if _fully_covered(
                op.start, op.end, _author_inserts_in(review, op.block_id, author.id)
            ):
                # Deleting only the author's own pending insertion → REAL delete; rebase
                # shrinks/drops those insertion records automatically.
                return _OpRewrite(core_ops=(op,), review_ops=())
            # Touches original / others' text → non-destructive: drop the core delete,
            # keep the text, mark it deleted.
            s = _mk_suggestion(
                "delete", op.block_id, op.start, op.end, author, now, group_id=group_id
            )
            return _OpRewrite(core_ops=(), review_ops=(AddSuggestionOp(s=s),))

        case "setRuns":
            block = block_by_id(doc, op.block_id)
            if block is None:
                return _OpRewrite(core_ops=(op,), review_ops=())
            fmt = _detect_format(block.runs, op.runs)
            if fmt is None:
                return _OpRewrite(core_ops=(op,), review_ops=())  # text change (case/sdt)
            s = _mk_suggestion(
                "format",
                op.block_id,
                fmt.start,
                fmt.end,
                author,
                now,
                group_id=group_id,
                patch=fmt.patch,
                inverse=fmt.inverse,
            )
            return _OpRewrite(core_ops=(op,), review_ops=(AddSuggestionOp(s=s),))

        case (
            "splitParagraph"
            | "mergeParagraphs"
            | "insertBlock"
            | "removeBlock"
            | "insertTableRow"
            | "removeTableRow"
            | "insertTableColumn"
            | "removeTableColumn"
        ):
            # Structural edits stay in core (the doc stays live) and are tracked as a
            # structural suggestion carrying the op + its exact inverse. Reject
            # re-applies the inverse; accept just drops the record.
            st = _mk_structural(op, doc, author, now, group_id)
            if st is None:
                return _OpRewrite(core_ops=(op,), review_ops=())
            return _OpRewrite(core_ops=(op,), review_ops=(AddSuggestionOp(s=st),))

        case _:
            # setParaStyle, table-structure, props…: untracked.
            return _OpRewrite(core_ops=(op,), review_ops=())


def _rebase_review_op(rop: ReviewOp, map_position: MapPosition) -> ReviewOp:
    """
    Rebase an addSuggestion review op's anchor forward through a core op's
    position-mapper. Only addSuggestion carries an anchor that drifts; the others
    are id-keyed and immune.
    """
    if rop.type != "addSuggestion":
        return rop
    a = rop.s.anchor
    return replace(
        rop,
        s=replace(
            rop.s,
            anchor=ReviewAnchor(
                start=map_position(a.start), end=map_position(a.end)
            ),
        ),
    )


def intercept(
    trn: Transaction,
    review: ReviewLayer,
    doc: Document,
    author: UserInfo,
    now: int,
) -> InterceptResult:
    """
    Rewrite one transaction for suggest mode: ``core`` is what really runs,
    ``review_ops`` are the overlay records emitted alongside.
    """
    if len(trn.ops) == 0:
        return _pass_through(trn)

    # Single-op fast path: no coordinate drift, no group needed - keep the
    # original transaction object so callers/tests that identity-compare
    # ``r.core`` still see it.
    if len(trn.ops) == 1:
        op = trn.ops[0]
        rw = _intercept_one(op, review, doc, author, now)
        if len(rw.review_ops) == 0 and len(rw.core_ops) == 1 and rw.core_ops[0] is op:
            return _pass_through(trn)  # untracked → unchanged transaction
        return InterceptResult(
            core=Transaction(
                ops=list(rw.core_ops),
                selection_after=trn.selection_after,
                origin=trn.origin,
            ),
            review_ops=rw.review_ops,
        )

    # Multi-op (paste, cross-paragraph delete): decompose. Route each op through
    # the SAME logic against a RUNNING doc + review so later ops see earlier
    # ones' post-state, and rebase already-emitted record anchors forward through
    # each applied core op (coordinate drift - mirrors commit_core's per-op
    # rebase). One shared groupId bundles the whole transaction into a single
    # accept/reject unit.
    group_id = fresh_id()
    run_doc = doc
    run_review = review
    core_ops: list[Op] = []
    review_ops: list[ReviewOp] = []

    for op in trn.ops:
        rw = _intercept_one(op, run_review, run_doc, author, now, group_id)
        # Advance the running doc by the CORE ops this op contributed (a dropped
        # delete leaves the text in place - run_doc must not move past it). Rebase
        # the EARLIER-emitted records through each - but NOT this op's own new
        # records: _intercept_one already expressed those in post-core coordinates.
        for cop in rw.core_ops:
            res = apply_op(run_doc, cop)
            run_doc = res.doc
            run_review = rebase_review(run_review, res.map_position)
            review_ops = [
                _rebase_review_op(r, res.map_position) for r in review_ops
            ]
            core_ops.append(cop)
        # Now stage this op's new records (post-core coords) into both accumulators.
        for rop in rw.review_ops:
            run_review = apply_review_op(run_review, rop).layer
        review_ops.extend(rw.review_ops)

    return InterceptResult(
        core=Transaction(
            ops=core_ops,
            selection_after=trn.selection_after,
            origin=trn.origin,
        ),
        review_ops=tuple(review_ops),
    )
