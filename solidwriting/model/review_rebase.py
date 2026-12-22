# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Rebase review anchors across document edits."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

from solidwriting.model.document import Document
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import ReviewAnchor, ReviewLayer, is_collapsed_anchor
from solidwriting.model.text import block_exists

__all__ = [
    "MapPosition",
    "gc_review_layer",
    "gc_structural_review_layer",
    "map_review_anchors",
    "map_review_anchors_all",
    "rebase_review",
]

MapPosition = Callable[[DocPosition], DocPosition]


def _map_anchor(a: ReviewAnchor, map_position: MapPosition) -> ReviewAnchor:
    return ReviewAnchor(start=map_position(a.start), end=map_position(a.end))


def map_review_anchors(layer: ReviewLayer, map_position: MapPosition) -> ReviewLayer:
    """
    Pure; returns a new layer (cheap - only anchors change).
    """
    return replace(
        layer,
        suggestions=tuple(
            replace(s, anchor=_map_anchor(s.anchor, map_position))
            for s in layer.suggestions
        ),
        threads=tuple(
            replace(t, anchor=_map_anchor(t.anchor, map_position)) for t in layer.threads
        ),
    )


def map_review_anchors_all(
    layer: ReviewLayer, mappers: Sequence[MapPosition]
) -> ReviewLayer:
    """
    Late-join / batch fast-forward of anchors through core ops the receiver
    applied since ``base_version``.
    """
    out = layer
    for m in mappers:
        out = map_review_anchors(out, m)
    return out


def gc_review_layer(layer: ReviewLayer) -> ReviewLayer:
    """
    A suggestion whose anchor collapsed to a point means its underlying text
    was removed by an edit, so the record can never resolve to anything -
    remove it. Threads are NOT GC'd by length: a collapsed thread anchor is a
    legitimate point comment (and removeBlock maps it to a neighbor, same as
    bookmarks), so comments survive. Structural records carry no text range -
    their anchor is a degenerate point on a block, so a collapsed anchor is
    NORMAL for them, not death. They are GC'd by block existence instead
    (gc_structural_review_layer), so skip them here.
    """
    if not layer.suggestions:
        return layer
    suggestions = tuple(
        s for s in layer.suggestions if s.kind == "structural" or not is_collapsed_anchor(s.anchor)
    )
    if len(suggestions) == len(layer.suggestions):
        return layer
    return replace(layer, suggestions=suggestions)


def gc_structural_review_layer(layer: ReviewLayer, doc: Document) -> ReviewLayer:
    """
    Drop structural records whose anchored block not exists in the doc
    (e.g. a paste's inserted block was rejected/removed, killing the record).
    Keyed on whole-block identity, not a text offset, so it needs the live doc -
    the runtime runs it after applying core ops, next to gcReviewLayer.
    """
    if not layer.suggestions or not any(
        s.kind == "structural" and s.structural is not None for s in layer.suggestions
    ):
        return layer
    suggestions = tuple(
        s
        for s in layer.suggestions
        if s.kind != "structural"
        or s.structural is None
        or block_exists(doc, s.structural.block_id)
    )
    if len(suggestions) == len(layer.suggestions):
        return layer
    return replace(layer, suggestions=suggestions)


def rebase_review(layer: ReviewLayer, map_position: MapPosition) -> ReviewLayer:
    """
    The per-op pairing the runtime uses next to rebaseBookmarks.
    """
    return gc_review_layer(map_review_anchors(layer, map_position))
