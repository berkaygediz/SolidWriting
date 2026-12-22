# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Resolve review operations into visible document state."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.model.document import Document, Paragraph
from solidwriting.model.missing import is_missing
from solidwriting.model.ops import (
    DeleteRangeOp,
    MergeParagraphsOp,
    Op,
    RemoveBlockOp,
    SetRunsOp,
    apply_op,
    apply_style_patch_to_runs,
    container_blocks,
    container_of,
)
from solidwriting.model.review_model import ReviewLayer, Suggestion
from solidwriting.model.review_ops import RemoveSuggestionOp, ReviewOp, apply_review_op
from solidwriting.model.review_rebase import rebase_review
from solidwriting.model.text import (
    block_by_id,
    block_index_of,
    is_hidden_paragraph,
    text_of_block,
)

__all__ = [
    "Resolution",
    "accept_all_suggestions",
    "accept_suggestion",
    "reject_all_suggestions",
    "reject_suggestion",
]

_ORDER_SCALE = 10_000_000
_ORDER_FALLBACK = 100_000


@dataclass(frozen=True, slots=True)
class Resolution:

    ops: tuple[Op, ...]
    review_ops: tuple[ReviewOp, ...]


def _delete_anchor_op(doc: Document, s: Suggestion) -> tuple[Op, ...]:
    """Delete ops for a suggestion anchor, including cross-block ranges.

    Within one paragraph the range trims that paragraph. Across blocks in the
    same container, interior blocks are removed and the end paragraphs are
    trimmed and merged, matching the editor's ``delete_range_ops`` semantics.
    Containers that cannot be merged safely (e.g. different table cells)
    degrade to per-block trims, never to a destructive no-op.
    """
    start, end = s.anchor.start, s.anchor.end
    if start.block_id == end.block_id:
        if start.offset >= end.offset:
            return ()
        block = block_by_id(doc, start.block_id)
        if block is not None:
            return (
                DeleteRangeOp(block_id=start.block_id, start=start.offset, end=end.offset),
            )
        return ()
    start_container = container_of(doc, start.block_id)
    end_container = container_of(doc, end.block_id)
    if (
        start_container is None
        or end_container is None
        or start_container.where != end_container.where
        or start_container.index > end_container.index
    ):
        # Nested/table-cell ranges: trim the two ends only, deterministically.
        ops: list[Op] = []
        start_len = u16_len(text_of_block(doc, start.block_id))
        if start.offset < start_len and block_by_id(doc, start.block_id) is not None:
            ops.append(
                DeleteRangeOp(
                    block_id=start.block_id, start=start.offset, end=start_len
                )
            )
        if end.offset > 0 and block_by_id(doc, end.block_id) is not None:
            ops.append(DeleteRangeOp(block_id=end.block_id, start=0, end=end.offset))
        return tuple(ops)
    where = start_container.where
    blocks = container_blocks(doc, where)
    first_index = start_container.index
    last_index = end_container.index
    paragraph_indices = [
        index
        for index in range(first_index, last_index + 1)
        if blocks[index].kind == "paragraph"
    ]
    if not paragraph_indices:
        return tuple(
            RemoveBlockOp(block_id=blocks[index].id)
            for index in range(first_index, last_index + 1)
        )
    first_paragraph_index = paragraph_indices[0]
    last_paragraph_index = paragraph_indices[-1]
    ops_list: list[Op] = []
    ops_list.extend(
        RemoveBlockOp(block_id=blocks[index].id)
        for index in range(first_index, first_paragraph_index)
    )
    ops_list.extend(
        RemoveBlockOp(block_id=blocks[index].id)
        for index in range(last_paragraph_index + 1, last_index + 1)
    )
    first_paragraph = blocks[first_paragraph_index]
    first_start = start.offset if start.block_id == first_paragraph.id else 0
    first_length = u16_len(text_of_block(doc, first_paragraph.id))
    first_end = (
        end.offset
        if first_paragraph_index == last_paragraph_index
        and end.block_id == first_paragraph.id
        else first_length
    )
    if first_start < first_end:
        ops_list.append(
            DeleteRangeOp(
                block_id=first_paragraph.id, start=first_start, end=first_end
            )
        )
    last_paragraph = blocks[last_paragraph_index]
    if last_paragraph_index != first_paragraph_index:
        last_end = (
            end.offset
            if end.block_id == last_paragraph.id
            else u16_len(text_of_block(doc, last_paragraph.id))
        )
        if last_end > 0:
            ops_list.append(
                DeleteRangeOp(block_id=last_paragraph.id, start=0, end=last_end)
            )
    hidden_between = False
    for index in range(first_paragraph_index + 1, last_paragraph_index):
        middle_block = blocks[index]
        if (
            middle_block.kind == "paragraph"
            and is_hidden_paragraph(middle_block)
        ):
            hidden_between = True
        else:
            ops_list.append(RemoveBlockOp(block_id=middle_block.id))
    if not hidden_between and first_paragraph_index != last_paragraph_index:
        ops_list.append(MergeParagraphsOp(first_block_id=first_paragraph.id))
    return tuple(ops_list)


def _format_patch(patch: Mapping[str, Any]) -> dict[str, Any]:
    """Patch keys are CharStyle field names: an ABSENT key leaves the field,
    :data:`MISSING` (the patch "leave unchanged" sentinel) is dropped here, and
    ``None`` clears the field."""
    return {k: v for k, v in patch.items() if not is_missing(v)}


def _format_reject_op(doc: Document, s: Suggestion) -> tuple[Op, ...]:
    """
    Re-applies a format suggestion's inverse patch over its anchor (reject).
    Works within one block and across ordered blocks in the same container.
    """
    start, end = s.anchor.start, s.anchor.end
    if s.inverse is None:
        return ()
    patch = _format_patch(s.inverse)
    if start.block_id == end.block_id:
        if start.offset >= end.offset:
            return ()
        block = block_by_id(doc, start.block_id)
        if block is None:
            return ()
        return (
            SetRunsOp(
                block_id=block.id,
                runs=apply_style_patch_to_runs(
                    block.runs, start.offset, end.offset, patch
                ),
            ),
        )
    start_container = container_of(doc, start.block_id)
    end_container = container_of(doc, end.block_id)
    if (
        start_container is None
        or end_container is None
        or start_container.where != end_container.where
        or start_container.index > end_container.index
    ):
        return ()
    blocks = container_blocks(doc, start_container.where)
    ops: list[Op] = []
    for index in range(start_container.index, end_container.index + 1):
        candidate = blocks[index]
        if not isinstance(candidate, Paragraph):
            continue
        length = u16_len(text_of_block(doc, candidate.id))
        left = start.offset if index == start_container.index else 0
        right = end.offset if index == end_container.index else length
        if left >= right:
            continue
        runs = apply_style_patch_to_runs(candidate.runs, left, right, patch)
        if runs != candidate.runs:
            ops.append(SetRunsOp(block_id=candidate.id, runs=runs))
    return tuple(ops)


def _drop(id: str) -> RemoveSuggestionOp:
    return RemoveSuggestionOp(id=id)


def accept_suggestion(doc: Document, review: ReviewLayer, id: str) -> Resolution | None:
    s = next((x for x in review.suggestions if x.id == id), None)
    if s is None:
        return None
    # structural + format + insert are already applied to the live doc → accept is
    # a pure record drop. Only a tracked DELETE still needs its destructive op.
    ops = _delete_anchor_op(doc, s) if s.kind == "delete" else ()
    return Resolution(ops=ops, review_ops=(_drop(id),))


def reject_suggestion(doc: Document, review: ReviewLayer, id: str) -> Resolution | None:
    s = next((x for x in review.suggestions if x.id == id), None)
    if s is None:
        return None
    if s.kind == "insert":
        return Resolution(ops=_delete_anchor_op(doc, s), review_ops=(_drop(id),))
    if s.kind == "format":
        return Resolution(ops=_format_reject_op(doc, s), review_ops=(_drop(id),))
    # structural reject re-applies the exact inverse captured at intercept time.
    if s.kind == "structural":
        ops = () if s.structural is None else (s.structural.inverse,)
        return Resolution(ops=ops, review_ops=(_drop(id),))
    return Resolution(ops=(), review_ops=(_drop(id),))  # delete → keep text, drop record


def _order_key(doc: Document, s: Suggestion) -> int:
    """
    Structural records are NOT ordered this way - their anchored block
    moved/changed shape, so a positional key is meaningless; they fold by
    creation order instead (see resolve_all).
    """
    bi = block_index_of(doc, s.anchor.start.block_id)
    if bi < 0:
        top = container_of(doc, s.anchor.start.block_id)
        bi = top.index if top is not None else _ORDER_FALLBACK
    return bi * _ORDER_SCALE + s.anchor.start.offset


def _resolve_all(
    doc: Document,
    review: ReviewLayer,
    one: Callable[[Document, ReviewLayer, str], Resolution | None],
) -> Resolution:
    """
    ``one`` is accept/reject for a single suggestion
    ``(doc, review, id) -> Resolution | None``.
    """
    # STRUCTURAL records first, newest-first: each structural op was applied on
    # the post-state of the previous (a paste = split then insert), so its
    # inverse must unwind in reverse creation order - exactly like undo. Doing
    # them before the text records keeps block indices/identities the text
    # anchors reference valid (a structural reject can re-add or remove whole
    # blocks).
    structural = sorted(
        (s for s in review.suggestions if s.kind == "structural"),
        key=lambda s: (s.created_at, s.id),
        reverse=True,
    )
    # TEXT records back-to-front in document order so earlier ranges stay valid
    # as later ones collapse; the id tie-break makes equal positions stable.
    text = sorted(
        (s for s in review.suggestions if s.kind != "structural"),
        key=lambda s: (_order_key(doc, s), s.id),
        reverse=True,
    )
    order = [s.id for s in (*structural, *text)]

    # Resolve against a RUNNING doc + review: each resolution's core ops are
    # applied to the running doc and the remaining record anchors are rebased
    # through them (mirroring the commit pipeline). This is what makes a
    # structural reject - which re-merges/re-inserts whole blocks - compose with
    # the text rejects whose anchors live on those blocks (e.g. rejecting a
    # multi-block paste). One Transaction is still emitted: the ops accumulate in
    # resolution order.
    run_doc = doc
    run_review = review
    ops: list[Op] = []
    review_ops: list[ReviewOp] = []
    for id in order:
        r = one(run_doc, run_review, id)
        if r is None:
            continue
        for op in r.ops:
            res = apply_op(run_doc, op)
            run_doc = res.doc
            run_review = rebase_review(run_review, res.map_position)  # remaining anchors travel
            ops.append(op)
        for rop in r.review_ops:
            run_review = apply_review_op(run_review, rop).layer
        review_ops.extend(r.review_ops)
    return Resolution(ops=tuple(ops), review_ops=tuple(review_ops))


def accept_all_suggestions(doc: Document, review: ReviewLayer) -> Resolution:
    return _resolve_all(doc, review, accept_suggestion)


def reject_all_suggestions(doc: Document, review: ReviewLayer) -> Resolution:
    return _resolve_all(doc, review, reject_suggestion)
