# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.review_decorate`` - review overlay → paint decorations.

Harness: only the LAST test needs Qt (session ``qapp`` + ``mount_editor``);
the rest are pure geometry over a real ``create_layout_engine().layout(doc)``
tree - the same 816x1056 / Georgia 16px fixture the rest of the suite uses."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import Rect, selection_rects
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.change import UserInfo, color_for_id
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import InsertBlockOp, RemoveBlockOp
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.review_model import (
    Comment,
    CommentThread,
    ReviewAnchor,
    ReviewLayer,
    StructuralChange,
    Suggestion,
    SuggestionKind,
    ThreadStatus,
    empty_review,
)
from solidwriting.ui.renderer import EMPTY_REVIEW_DECOS, ReviewDecoBox
from solidwriting.ui.review_decorate import (
    CHANGE_BAR_INSET,
    CHANGE_BAR_WIDTH,
    MIN_STRUCTURAL_BAR_HEIGHT,
    decorate,
)

# --- suite-standard fixtures (816x1056 page, Georgia 16px) -------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
ALICE = UserInfo(id="alice", first_name="Alice", last_name="Liddell")
BOB = UserInfo(id="bob", first_name="Bob")


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=_SECTION, blocks=paragraphs)


def layout(doc: Document) -> LayoutTree:
    """A real engine tree - ``decorate`` only ever reads it (never measures)."""
    return create_layout_engine().layout(doc)


def anchor(start: DocPosition, end: DocPosition) -> ReviewAnchor:
    return ReviewAnchor(start=start, end=end)


def suggestion(
    sid: str,
    kind: SuggestionKind,
    start: DocPosition,
    end: DocPosition,
    *,
    author: UserInfo = ALICE,
    structural: StructuralChange | None = None,
) -> Suggestion:
    return Suggestion(
        id=sid,
        kind=kind,
        anchor=anchor(start, end),
        author=author,
        created_at=1,
        structural=structural,
    )


def thread(
    tid: str,
    start: DocPosition,
    end: DocPosition,
    *,
    status: ThreadStatus = "open",
    author: UserInfo = ALICE,
    comments: tuple[Comment, ...] | None = None,
) -> CommentThread:
    body = (Comment(id="c1", author=author, body=(Run(text="note", style=_CHAR),), created_at=1),)
    return CommentThread(
        id=tid,
        anchor=anchor(start, end),
        status=status,
        comments=body if comments is None else comments,
    )


def layer(
    *,
    suggestions: tuple[Suggestion, ...] = (),
    threads: tuple[CommentThread, ...] = (),
) -> ReviewLayer:
    return ReviewLayer(
        doc_id="d",
        base_version=0,
        suggestions=suggestions,
        threads=threads,
    )


def boxes(rects: Sequence[Rect], color: str) -> tuple[ReviewDecoBox, ...]:
    """Copy each rect and add the colour."""
    return tuple(
        ReviewDecoBox(
            page_index=r.page_index, x=r.x, y=r.y, width=r.width, height=r.height, color=color
        )
        for r in rects
    )


# ---------------------------------------------------------------------------
# suggestions
# ---------------------------------------------------------------------------


def test_insert_suggestion_lands_in_the_inserts_bucket_with_a_change_bar() -> None:
    tree = layout(doc_of(para("p0", "hello world")))
    start, end = DocPosition(block_id="p0", offset=0), DocPosition(block_id="p0", offset=5)
    color = color_for_id(ALICE.id)
    rects = tuple(
        selection_rects(tree, DocSelection(anchor=start, focus=end), None)
    )
    decos = decorate(layer(suggestions=(suggestion("s1", "insert", start, end),)), tree, None)

    assert rects, "the fixture range must resolve to at least one rect"
    assert decos.inserts == boxes(rects, color)
    assert decos.deletes == () and decos.comments == () and decos.pins == ()

    # addChangeBar: one bar in the left margin, spanning the range.
    assert len(decos.change_bars) == 1
    bar = decos.change_bars[0]
    assert bar.page_index == 0
    assert bar.x == tree.pages[0].margin_px.left - CHANGE_BAR_INSET
    assert bar.width == CHANGE_BAR_WIDTH
    assert bar.y == min(r.y for r in rects)
    assert bar.y + bar.height == max(r.y + r.height for r in rects)
    assert bar.color == color


def test_delete_suggestion_lands_in_the_deletes_bucket() -> None:
    tree = layout(doc_of(para("p0", "hello world")))
    start, end = DocPosition(block_id="p0", offset=6), DocPosition(block_id="p0", offset=11)
    color = color_for_id(ALICE.id)
    decos = decorate(layer(suggestions=(suggestion("s1", "delete", start, end),)), tree, None)

    rects = tuple(selection_rects(tree, DocSelection(anchor=start, focus=end), None))
    assert decos.deletes == boxes(rects, color)
    assert decos.inserts == ()  # the buckets are exclusive
    assert len(decos.change_bars) == 1  # …but every tracked change marks the margin


def test_a_collapsed_suggestion_is_skipped() -> None:
    tree = layout(doc_of(para("p0", "hello world")))
    pos = DocPosition(block_id="p0", offset=3)
    decos = decorate(layer(suggestions=(suggestion("s1", "insert", pos, pos),)), tree, None)

    assert decos == EMPTY_REVIEW_DECOS


def test_structural_record_marks_the_block_it_hangs_on() -> None:
    tree = layout(doc_of(para("p0", "hello world"), para("p1", "second paragraph")))
    structural = StructuralChange(
        op=RemoveBlockOp(block_id="p1"),
        inverse=InsertBlockOp(index=1, block=para("p1", "second paragraph")),
        block_id="p1",
    )
    dead = DocPosition(block_id="p1", offset=0)  # structural anchors are points
    decos = decorate(
        layer(suggestions=(suggestion("s1", "structural", dead, dead, structural=structural),)),
        tree,
        None,
    )

    placed = next(b for p in tree.pages for b in p.blocks if b.block_id == "p1")
    assert len(decos.change_bars) == 1
    bar = decos.change_bars[0]
    assert bar.x == tree.pages[0].margin_px.left - CHANGE_BAR_INSET
    assert bar.width == CHANGE_BAR_WIDTH
    assert bar.y == placed.y
    line_bottom = max((ln.y + ln.height for ln in placed.lines), default=0.0)
    assert bar.height == max(line_bottom, MIN_STRUCTURAL_BAR_HEIGHT)
    assert decos.inserts == () and decos.deletes == ()  # no text range ⇒ no band


# ---------------------------------------------------------------------------
# threads
# ---------------------------------------------------------------------------


def test_range_thread_paints_a_comment_band_and_a_margin_pin() -> None:
    tree = layout(doc_of(para("p0", "hello world")))
    start, end = DocPosition(block_id="p0", offset=0), DocPosition(block_id="p0", offset=5)
    color = color_for_id(ALICE.id)
    decos = decorate(layer(threads=(thread("t1", start, end),)), tree, None)

    rects = tuple(selection_rects(tree, DocSelection(anchor=start, focus=end), None))
    assert decos.comments == boxes(rects, color)
    assert decos.inserts == () and decos.deletes == ()

    assert len(decos.pins) == 1
    pin = decos.pins[0]
    page = tree.pages[pin.page_index]
    assert pin.thread_id == "t1"
    assert pin.x == page.width_px - page.margin_px.right + 12.0
    assert pin.y == rects[0].y
    assert pin.color == color
    assert pin.resolved is False


def test_point_thread_pins_without_a_comment_band() -> None:
    """
    rect used ONLY for the pin; no ``comments.push`` happens on that branch."""
    tree = layout(doc_of(para("p0", "hello world")))
    pos = DocPosition(block_id="p0", offset=4)
    decos = decorate(layer(threads=(thread("t1", pos, pos),)), tree, None)

    assert decos.comments == ()
    assert len(decos.pins) == 1
    assert decos.pins[0].y is not None  # the caret rect resolved (band not painted)
    assert decos.inserts == () and decos.deletes == () and decos.change_bars == ()


def test_resolved_thread_pin_carries_the_resolved_flag() -> None:
    tree = layout(doc_of(para("p0", "hello world")))
    start, end = DocPosition(block_id="p0", offset=0), DocPosition(block_id="p0", offset=5)
    decos = decorate(layer(threads=(thread("t1", start, end, status="resolved"),)), tree, None)

    assert len(decos.pins) == 1
    assert decos.pins[0].resolved is True


def test_a_thread_without_comments_colors_by_the_thread_id() -> None:
    tree = layout(doc_of(para("p0", "hello world")))
    start, end = DocPosition(block_id="p0", offset=0), DocPosition(block_id="p0", offset=5)
    bare = thread("t2", start, end, comments=())
    decos = decorate(layer(threads=(bare,)), tree, None)

    assert decos.comments[0].color == color_for_id("thread")
    assert decos.pins[0].color == color_for_id("thread")


def test_change_bars_group_by_page_across_a_multi_page_range() -> None:
    filler = [para(f"p{i}", f"paragraph number {i} with a little text in it") for i in range(150)]
    doc = doc_of(*filler)
    tree = layout(doc)
    assert len(tree.pages) >= 3, "the fixture must span several pages"

    first_on_last = tree.pages[-1].blocks[0].block_id
    start, end = DocPosition(block_id="p0", offset=0), DocPosition(block_id=first_on_last, offset=0)
    rects = tuple(selection_rects(tree, DocSelection(anchor=start, focus=end), None))
    touched = sorted({r.page_index for r in rects})
    assert len(touched) >= 2, "the range must reach a second page"

    decos = decorate(
        layer(suggestions=(suggestion("s1", "insert", start, end),)), tree, None
    )
    assert sorted({b.page_index for b in decos.change_bars}) == touched
    assert len(decos.change_bars) == len(touched)  # grouped, not one bar per rect
    for bar in (b for b in decos.change_bars if b.page_index == touched[0]):
        page_rects = [r for r in rects if r.page_index == bar.page_index]
        assert bar.y == min(r.y for r in page_rects)
        assert bar.y + bar.height == max(r.y + r.height for r in page_rects)


def test_empty_review_layer_decorates_to_nothing() -> None:
    tree = layout(doc_of(para("p0", "hello world")))
    assert decorate(empty_review("d"), tree, None) == EMPTY_REVIEW_DECOS


# ---------------------------------------------------------------------------
# the shell seam
# ---------------------------------------------------------------------------


def test_refresh_review_decorations_seam_recomputes_the_overlay(qapp: Any) -> None:
    """``paint.setReviewDecorations(decorate(…))``.
Pins 's resolution: the seam RECOMPUTES from the live review
    layer (it not repaints the stored empty set) and the result reaches
    both ``EditorApp.review_decorations`` and the paint layer's own copy."""
    from solidwriting.ui.main_window import ViewOptions, mount_editor

    editor = mount_editor(doc_of(para("p0", "hello world")), view=ViewOptions(zoom=1.0))
    try:
        assert editor.review_decorations == EMPTY_REVIEW_DECOS  # nothing seeded
        editor.seam_log.clear()

        start, end = DocPosition(block_id="p0", offset=0), DocPosition(block_id="p0", offset=5)
        editor.runtime.seed_review(layer(threads=(thread("t1", start, end),)))

        assert "refresh_review_decorations" in editor.seam_log
        assert editor.review_decorations != EMPTY_REVIEW_DECOS
        assert editor.review_decorations.pins[0].thread_id == "t1"
        assert editor.view.layer._review == editor.review_decorations  # reached the paint layer
    finally:
        editor.destroy()
