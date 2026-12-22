# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Review layer → paint decorations."""

from __future__ import annotations

from solidwriting.layout.geometry import GeoScope, Rect, caret_rect, selection_rects
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.change import color_for_id
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.review_model import ReviewLayer
from solidwriting.ui.renderer import ReviewDecoBox, ReviewDecorations, ReviewPin

__all__ = ["decorate"]

CHANGE_BAR_WIDTH = 2.5
CHANGE_BAR_INSET = 9.0
MIN_STRUCTURAL_BAR_HEIGHT = 6.0
POINT_COMMENT_WIDTH = 2.0
PIN_OFFSET = 12.0


def _collapsed(a: DocPosition, b: DocPosition) -> bool:
    return a.block_id == b.block_id and a.offset == b.offset


def _box(r: Rect, color: str) -> ReviewDecoBox:
    return ReviewDecoBox(
        page_index=r.page_index, x=r.x, y=r.y, width=r.width, height=r.height, color=color
    )


def decorate(
    review: ReviewLayer, tree: LayoutTree, scope: GeoScope | None = None
) -> ReviewDecorations:
    """Resolve the review overlay into page-local paint data.
    Metric-neutral: only ``selection_rects``/``caret_rect`` run, so this can
    never relayout - the caller repaints and nothing else changes."""
    comments: list[ReviewDecoBox] = []
    inserts: list[ReviewDecoBox] = []
    deletes: list[ReviewDecoBox] = []
    change_bars: list[ReviewDecoBox] = []
    pins: list[ReviewPin] = []

    # A change-bar in the left margin spanning the lines a suggestion touches
    # one bar per page the range touches.
    def add_change_bar(rects: tuple[Rect, ...] | list[Rect], color: str) -> None:
        by_page: dict[int, list[float]] = {}
        for r in rects:
            cur = by_page.get(r.page_index)
            if cur is not None:
                cur[0] = min(cur[0], r.y)
                cur[1] = max(cur[1], r.y + r.height)
            else:
                by_page[r.page_index] = [r.y, r.y + r.height]
        for page_index, (top, bot) in by_page.items():
            if not 0 <= page_index < len(tree.pages):
                continue
            page = tree.pages[page_index]
            change_bars.append(
                ReviewDecoBox(
                    page_index=page_index,
                    x=page.margin_px.left - CHANGE_BAR_INSET,
                    y=top,
                    width=CHANGE_BAR_WIDTH,
                    height=bot - top,
                    color=color,
                )
            )

    # A structural record has no text range - mark its whole block with a
    # coarse change-bar spanning the placed block's vertical extent.
    def add_structural_bar(block_id: str, color: str) -> None:
        for page in tree.pages:
            placed = next((b for b in page.blocks if b.block_id == block_id), None)
            if placed is None:
                continue
            if placed.table is not None:
                height = placed.table.height
            else:
                height = max((ln.y + ln.height for ln in placed.lines), default=0.0)
            change_bars.append(
                ReviewDecoBox(
                    page_index=page.index,
                    x=page.margin_px.left - CHANGE_BAR_INSET,
                    y=placed.y,
                    width=CHANGE_BAR_WIDTH,
                    height=max(height, MIN_STRUCTURAL_BAR_HEIGHT),
                    color=color,
                )
            )
            return

    # suggestions
    for s in review.suggestions:
        color = color_for_id(s.author.id)
        if s.kind == "structural":
            if s.structural is not None:
                add_structural_bar(s.structural.block_id, color)
            continue
        if _collapsed(s.anchor.start, s.anchor.end):
            continue
        rects = tuple(
            selection_rects(
                tree,
                DocSelection(anchor=s.anchor.start, focus=s.anchor.end),
                scope,
            )
        )
        if len(rects) == 0:
            continue
        boxes = [_box(r, color) for r in rects]
        if s.kind == "insert":
            inserts.extend(boxes)
        elif s.kind == "delete":
            deletes.extend(boxes)
        add_change_bar(rects, color)  # every tracked change gets a change bar

    # threads
    for t in review.threads:
        color = color_for_id(t.comments[0].author.id if t.comments else "thread")
        point = _collapsed(t.anchor.start, t.anchor.end)
        if point:
            c = caret_rect(tree, t.anchor.start, scope)
            thread_rects: tuple[Rect, ...] = (
                (
                    Rect(
                        page_index=c.page_index,
                        x=c.x,
                        y=c.y,
                        width=POINT_COMMENT_WIDTH,
                        height=c.height,
                    ),
                )
                if c is not None
                else ()
            )
        else:
            thread_rects = tuple(
                selection_rects(
                    tree,
                    DocSelection(anchor=t.anchor.start, focus=t.anchor.end),
                    scope,
                )
            )
            for r in thread_rects:
                comments.append(_box(r, color))
        if len(thread_rects) == 0:
            continue
        first = thread_rects[0]
        if 0 <= first.page_index < len(tree.pages):
            page = tree.pages[first.page_index]
            pins.append(
                ReviewPin(
                    page_index=first.page_index,
                    x=page.width_px - page.margin_px.right + PIN_OFFSET,
                    y=first.y,
                    color=color,
                    thread_id=t.id,
                    resolved=t.status == "resolved",
                )
            )

    return ReviewDecorations(
        comments=tuple(comments),
        inserts=tuple(inserts),
        deletes=tuple(deletes),
        change_bars=tuple(change_bars),
        pins=tuple(pins),
    )
