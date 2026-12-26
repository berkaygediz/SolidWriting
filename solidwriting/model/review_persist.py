# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Canonical projection of a live :class:`ReviewLayer` onto exportable documents."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from unified_libs.unicode_text.utf16 import u16_slice

from solidwriting.model.change import UserInfo, user_display_name
from solidwriting.model.document import (
    CommentDef,
    Document,
    RevisionDef,
)
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import CommentThread, ReviewLayer
from solidwriting.model.review_resolve import accept_all_suggestions
from solidwriting.model.text import iter_paragraphs, text_of_runs

__all__ = [
    "ReviewWarning",
    "document_for_docx_with_review",
    "document_for_flat_export_with_review",
]

ReviewWarning = tuple[str, str | None]

PositionMap = Callable[[DocPosition], DocPosition]


def _identity(position: DocPosition) -> DocPosition:
    return position


def _warn(
    warnings: list[ReviewWarning], code: str, detail: str | None = None
) -> None:
    warnings.append((code, detail))


def _author_name(user: UserInfo) -> str:
    return user_display_name(user)


def _author_initials(user: UserInfo) -> str | None:
    parts = [
        part.strip()
        for part in (user.first_name or "", user.last_name or "")
        if part and part.strip()
    ]
    if not parts:
        return None
    return "".join(part[0].upper() for part in parts)[:4] or None


def _w3cdtf(created_at: int) -> str | None:
    try:
        moment = datetime.fromtimestamp(created_at / 1000.0, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _anchor_text(doc: Document, start: DocPosition, end: DocPosition) -> str:
    paragraphs = list(iter_paragraphs(doc))
    index_by_id = {p.id: index for index, p in enumerate(paragraphs)}
    first = index_by_id.get(start.block_id)
    last = index_by_id.get(end.block_id)
    if first is None or last is None or first > last:
        return ""
    if first == last:
        text = text_of_runs(paragraphs[first].runs)
        return u16_slice(text, start.offset, max(start.offset, end.offset))
    parts = [u16_slice(text_of_runs(paragraphs[first].runs), start.offset, None)]
    for index in range(first + 1, last):
        parts.append(text_of_runs(paragraphs[index].runs))
    parts.append(u16_slice(text_of_runs(paragraphs[last].runs), 0, end.offset))
    return "\n".join(parts)


def _comment_body(thread: CommentThread) -> str:
    return "\n".join(
        "".join(run.text for run in comment.body) for comment in thread.comments
    )


def _unique_key(prefix: str, taken: set[str]) -> str:
    if prefix not in taken:
        return prefix
    suffix = 2
    while f"{prefix}-{suffix}" in taken:
        suffix += 1
    return f"{prefix}-{suffix}"


def _map_optional(
    position: DocPosition | None, map_position: PositionMap
) -> DocPosition | None:
    return None if position is None else map_position(position)


def _base_comment_defs(
    doc: Document, map_position: PositionMap
) -> tuple[dict[str, CommentDef], set[str]]:
    out: dict[str, CommentDef] = {}
    for key, comment in (doc.comments or {}).items():
        out[key] = replace(
            comment,
            start=_map_optional(comment.start, map_position),
            end=_map_optional(comment.end, map_position),
        )
    return out, set(out)


def _base_revision_defs(
    doc: Document, map_position: PositionMap
) -> tuple[dict[str, RevisionDef], set[str]]:
    out: dict[str, RevisionDef] = {}
    for key, revision in (doc.revisions or {}).items():
        out[key] = replace(
            revision,
            start=_map_optional(revision.start, map_position),
            end=_map_optional(revision.end, map_position),
        )
    return out, set(out)


def _add_review_comments(
    review: ReviewLayer,
    map_position: PositionMap,
    comments: dict[str, CommentDef],
    taken: set[str],
    warnings: list[ReviewWarning],
) -> None:
    for thread in review.threads:
        key = _unique_key(f"review-{thread.id}", taken)
        taken.add(key)
        root = thread.comments[0] if thread.comments else None
        if root is None:
            continue
        if len(thread.comments) > 1 or thread.status != "open":
            _warn(
                warnings,
                "review-thread-metadata-flattened",
                "Replies and resolved state are flattened into the DOCX comment body.",
            )
        comments[key] = CommentDef(
            author=_author_name(root.author),
            initials=_author_initials(root.author),
            date=_w3cdtf(root.created_at),
            body=_comment_body(thread),
            start=map_position(thread.anchor.start),
            end=map_position(thread.anchor.end),
        )


def _add_review_revisions(
    source_doc: Document,
    review: ReviewLayer,
    map_position: PositionMap,
    revisions: dict[str, RevisionDef],
    taken: set[str],
    warnings: list[ReviewWarning],
    *,
    native: bool,
) -> None:
    for suggestion in review.suggestions:
        key = _unique_key(f"review-{suggestion.id}", taken)
        author = _author_name(suggestion.author)
        date = _w3cdtf(suggestion.created_at)
        if suggestion.kind == "delete":
            removed_text = _anchor_text(
                source_doc, suggestion.anchor.start, suggestion.anchor.end
            )
            point = map_position(suggestion.anchor.start)
            revisions[key] = RevisionDef(
                kind="del",
                author=author,
                date=date,
                text=removed_text,
                start=point,
                end=point,
            )
            taken.add(key)
        elif suggestion.kind == "insert":
            start = map_position(suggestion.anchor.start)
            end = map_position(suggestion.anchor.end)
            if start.block_id != end.block_id:
                _warn(
                    warnings,
                    "review-cross-block-insert-flattened",
                    "A cross-block tracked insertion is kept as live text without a native range.",
                )
                continue
            if start.offset >= end.offset:
                continue
            revisions[key] = RevisionDef(
                kind="ins",
                author=author,
                date=date,
                start=start,
                end=end,
            )
            taken.add(key)
        elif suggestion.kind == "format":
            _warn(
                warnings,
                "review-format-flattened",
                "Formatting suggestions are exported with their live formatting applied.",
            )
        elif suggestion.kind == "structural":
            _warn(
                warnings,
                "review-structural-flattened",
                "Structural suggestions are exported with their live structure applied.",
            )
        if not native and suggestion.kind == "delete":
            _warn(
                warnings,
                "review-tracked-change-flattened",
                "Tracked changes are not native in this format.",
            )


def document_for_docx_with_review(
    doc: Document, review: ReviewLayer | None
) -> tuple[Document, tuple[ReviewWarning, ...]]:
    """Return a DOCX-ready copy carrying review as native comments/revisions.

    The live ``doc`` and ``review`` are never mutated. Insertions stay in the
    live text and become ``w:ins`` ranges; deletion-suggestion text is removed
    from the exported body and stored on a ``w:del`` point record, matching
    OOXML's tracked-deletion representation.
    """
    if review is None or (not review.suggestions and not review.threads):
        return doc, ()
    warnings: list[ReviewWarning] = []
    resolution = accept_all_suggestions(doc, review)
    work_doc = doc
    maps: list[PositionMap] = []
    for op in resolution.ops:
        applied = apply_op(work_doc, op)
        work_doc = applied.doc
        maps.append(applied.map_position)

    def map_position(position: DocPosition) -> DocPosition:
        current = position
        for mapper in maps:
            current = mapper(current)
        return current

    comments, taken_comments = _base_comment_defs(doc, map_position)
    _add_review_comments(
        review, map_position, comments, taken_comments, warnings
    )
    revisions, taken_revisions = _base_revision_defs(doc, map_position)
    _add_review_revisions(
        doc,
        review,
        map_position,
        revisions,
        taken_revisions,
        warnings,
        native=True,
    )
    prepared = replace(
        work_doc,
        comments=comments or None,
        revisions=revisions or None,
    )
    return prepared, tuple(warnings)


def document_for_flat_export_with_review(
    doc: Document, review: ReviewLayer | None
) -> tuple[Document, tuple[ReviewWarning, ...]]:
    """Return a copy carrying comments/revision metadata without text edits.

    Used for formats without native tracked changes (ODT): the live document
    text is preserved verbatim, comments are attached for annotation export,
    and revision metadata is exposed so the writer can emit explicit warnings.
    """
    if review is None or (not review.suggestions and not review.threads):
        return doc, ()
    warnings: list[ReviewWarning] = []
    comments, taken_comments = _base_comment_defs(doc, _identity)
    _add_review_comments(review, _identity, comments, taken_comments, warnings)
    revisions, taken_revisions = _base_revision_defs(doc, _identity)
    _add_review_revisions(
        doc,
        review,
        _identity,
        revisions,
        taken_revisions,
        warnings,
        native=False,
    )
    prepared = replace(
        doc,
        comments=comments or None,
        revisions=revisions or None,
    )
    return prepared, tuple(warnings)


def pending_review_revision_count(review: ReviewLayer | None) -> int:
    if review is None:
        return 0
    return sum(1 for s in review.suggestions if s.kind in ("insert", "delete"))
