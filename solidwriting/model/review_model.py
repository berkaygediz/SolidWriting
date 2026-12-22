# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Attributed, anchored review overlay on the core document."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from solidwriting.model.change import UserInfo
from solidwriting.model.document import Run
from solidwriting.model.ops import Op
from solidwriting.model.position import DocPosition

__all__ = [
    "Comment",
    "CommentThread",
    "Fragment",
    "ReviewAnchor",
    "ReviewLayer",
    "StructuralChange",
    "Suggestion",
    "SuggestionKind",
    "ThreadStatus",
    "empty_review",
    "is_collapsed_anchor",
]

Fragment = tuple[Run, ...]


@dataclass(frozen=True, slots=True)
class ReviewAnchor:
    """
    ``start``/``end`` are (blockId, offset) positions - identical shape to
    :class:`solidwriting.model.document.BookmarkRange` - and ride ``map_position`` on every
    edit, so the range tracks its text through inserts/deletes/splits.
    ``start == end`` is a point (a caret-anchored comment, or a collapsed/dead
    range awaiting GC). May span blocks.
    """

    start: DocPosition
    end: DocPosition


SuggestionKind = Literal["insert", "delete", "format", "structural"]


@dataclass(frozen=True, slots=True)
class StructuralChange:
    """
    The forward ``op`` was ALREADY applied to the live core doc when the
    suggestion was recorded; reject applies ``inverse`` to undo it. Both are
    captured at intercept time (the inverse is harvested from ``apply_op``'s
    exact inverse), so resolve never reconstructs it. ``block_id`` is the doc
    block this record hangs on - when that block not exists the record is
    dead (GC drops it), mirroring how a collapsed text anchor signals a dead
    insert/delete record.
    """

    op: Op
    inverse: Op
    block_id: str


@dataclass(frozen=True, slots=True)
class Suggestion:

    # Client-minted, globally unique (freshId).
    id: str
    kind: SuggestionKind
    # Covers text PRESENT in the doc (see the module invariant).
    anchor: ReviewAnchor
    # Attribution. The embedder owns identity; the layer just presents it.
    author: UserInfo
    # Wall-clock ms; display/sort only, never ordering.
    created_at: int
    # format only: the char-style patch this suggestion applied, plus its exact
    # inverse so reject can undo it (captured via applyStylePatchToRuns).
    patch: Mapping[str, Any] | None = None
    inverse: Mapping[str, Any] | None = None
    # structural only: the applied core op + its inverse + the block the record
    # hangs on. The `anchor` of a structural record is a degenerate point on its
    # block (no text range to highlight) - paint draws a block-level
    # change-bar instead.
    structural: StructuralChange | None = None
    # Optional grouping: one continuous authoring action (typing a word) is one
    # suggestion that grows; groupId lets the reviewer accept/reject related
    # records as a unit.
    group_id: str | None = None

    def __post_init__(self) -> None:
        # Patch payloads: copy-on-construct, then treat as immutable (style
        # contract - an inverse must snapshot values, never alias them).
        for name in ("patch", "inverse"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, dict(value))


@dataclass(frozen=True, slots=True)
class Comment:

    id: str
    author: UserInfo
    # Rich-text body (Fragment = Run[]).
    body: Fragment
    created_at: int
    edited_at: int | None = None
    # Users @-mentioned in this comment (structured, for notifications). The
    # body text carries the "@Display Name" spans; this is the resolved
    # identity list, drawn from the editor's `knownUsers`.
    mentions: tuple[UserInfo, ...] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "body", tuple(self.body))
        if self.mentions is not None:
            object.__setattr__(self, "mentions", tuple(self.mentions))


ThreadStatus = Literal["open", "resolved"]


@dataclass(frozen=True, slots=True)
class CommentThread:

    id: str
    # Highlighted span; start == end ⇒ point comment.
    anchor: ReviewAnchor
    status: ThreadStatus
    # Ordered; comments[0] is the root, the rest are replies.
    comments: tuple[Comment, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "comments", tuple(self.comments))


@dataclass(frozen=True, slots=True)
class ReviewLayer:

    doc_id: str
    # The core document version (recorder/SyncClient seq) these anchors were
    # last rebased to. A late joiner whose doc is newer fast-forwards anchors by
    # replaying core ops from base_version to head through the position mapper.
    base_version: int
    suggestions: tuple[Suggestion, ...]
    threads: tuple[CommentThread, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "suggestions", tuple(self.suggestions))
        object.__setattr__(self, "threads", tuple(self.threads))


def empty_review(doc_id: str, base_version: int = 0) -> ReviewLayer:
    return ReviewLayer(
        doc_id=doc_id,
        base_version=base_version,
        suggestions=(),
        threads=(),
    )


def is_collapsed_anchor(a: ReviewAnchor) -> bool:
    """
    A point comment is legitimately collapsed; a collapsed *suggestion* means
    its text was removed and the record is dead (GC drops it).
    """
    return a.start.block_id == a.end.block_id and a.start.offset == a.end.offset
