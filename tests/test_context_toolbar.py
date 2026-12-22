# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.context_toolbar`` - pickActive + the priority matrix."""

from __future__ import annotations

from types import SimpleNamespace

from solidwriting.ui.config import ContextToolbarSpec, ToolbarContext
from solidwriting.ui.context_toolbar import (
    BUILTIN_CONTEXT_TOOLBAR_PRIORITIES,
    CUSTOM_CONTEXT_TOOLBAR_PRIORITY,
    ActivePick,
    NoteCaretInfo,
    ReviewCaretInfo,
    pick_active,
    resolve_custom,
    resolve_equation,
    resolve_hyperlink,
    resolve_image,
    resolve_insert_menu,
    resolve_list,
    resolve_note,
    resolve_review,
    resolve_shape,
    resolve_table,
    resolve_toc,
)
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.floating_bar_position import AnchorRect, Viewport

VP = Viewport(width=1000, height=800)
RECT = AnchorRect(left=100, top=100, width=50, height=20)


class _FakeToolbar:

    def __init__(self, id: str, priority: int, anchor: AnchorRect | None) -> None:
        self.id = id
        self.priority = priority
        self._anchor = anchor

    def resolve(self) -> AnchorRect | None:
        return self._anchor

    def show(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        return None

    def hide(self) -> None:
        return None

    def destroy(self) -> None:
        return None


def _deps(**fns: object) -> SimpleNamespace:
    """Deps."""
    return SimpleNamespace(**fns)


# ---------------------------------------------------------------------------


def test_returns_none_when_no_toolbars_context_is_active() -> None:
    """
    Returns None when no toolbar's context is active.
    """
    picked = pick_active([_FakeToolbar("a", 10, None), _FakeToolbar("b", 20, None)], VP)
    assert picked is None


def test_picks_the_highest_priority_active_toolbar_regardless_of_registration_order() -> None:
    """
    "picks the highest-priority active toolbar regardless of registration order"
    """
    low = _FakeToolbar("low", 10, RECT)
    high = _FakeToolbar("high", 30, RECT)
    mid = _FakeToolbar("mid", 20, RECT)
    assert pick_active([low, high, mid], VP).toolbar.id == "high"
    assert pick_active([high, low, mid], VP).toolbar.id == "high"


def test_skips_a_higher_priority_toolbar_that_is_inactive_and_falls_to_the_next() -> None:
    """
    "skips a higher-priority toolbar that is inactive and falls to the next"
    """
    picked = pick_active([_FakeToolbar("img", 30, None), _FakeToolbar("text", 20, RECT)], VP)
    assert picked.toolbar.id == "text"


def test_returns_the_resolved_anchor_alongside_the_toolbar() -> None:
    """
    "returns the resolved anchor alongside the toolbar"
    """
    picked = pick_active([_FakeToolbar("a", 10, RECT)], VP)
    assert isinstance(picked, ActivePick)
    assert picked.anchor == RECT


def test_skips_a_toolbar_whose_anchor_is_scrolled_out_of_view() -> None:
    """
    "skips a toolbar whose anchor is scrolled out of view"
    """
    offscreen = AnchorRect(left=100, top=-500, width=50, height=20)
    picked = pick_active([_FakeToolbar("img", 30, offscreen), _FakeToolbar("text", 20, RECT)], VP)
    assert picked.toolbar.id == "text"


def test_keeps_registration_order_for_equal_priorities_stable() -> None:
    """
    "keeps registration order for equal priorities (stable)"
    """
    first = _FakeToolbar("first", 15, RECT)
    second = _FakeToolbar("second", 15, RECT)
    assert pick_active([first, second], VP).toolbar.id == "first"


# ---------------------------------------------------------------------------
# Additional coverage - the floating bar priority matrix


def test_the_priority_matrix_matches_the_expected_registrations() -> None:
    """The priority matrix matches the registered commands."""
    matrix = BUILTIN_CONTEXT_TOOLBAR_PRIORITIES
    assert dict(matrix) == {
        "shape": 31,
        "image": 30,
        "equation": 29,
        "table": 28,
        "review": 26,
        "hyperlink": 25,
        "note": 24,
        "toc": 22,
        "text-format": 20,
        "list": 18,
        "insert-menu": 16,
    }
    priorities = tuple(matrix.values())
    assert priorities == tuple(sorted(priorities, reverse=True))  # stored descending
    assert len(set(priorities)) == len(priorities)  # no ties → deterministic picks
    # A custom bar (priority 15 by default) never shadows a built-in context.
    assert CUSTOM_CONTEXT_TOOLBAR_PRIORITY == 15
    assert CUSTOM_CONTEXT_TOOLBAR_PRIORITY < min(priorities)


def test_the_matrix_walks_from_shape_down_to_a_custom_bar() -> None:
    """Acceptance: with every context active, the winner walks the matrix in order."""
    remaining = [
        _FakeToolbar(tid, prio, RECT) for tid, prio in BUILTIN_CONTEXT_TOOLBAR_PRIORITIES.items()
    ]
    remaining.append(_FakeToolbar("custom", CUSTOM_CONTEXT_TOOLBAR_PRIORITY, RECT))
    seen: list[str] = []
    while True:
        pick = pick_active(remaining, VP)
        if pick is None:
            break
        seen.append(pick.toolbar.id)
        remaining.remove(pick.toolbar)
    assert tuple(seen) == (*BUILTIN_CONTEXT_TOOLBAR_PRIORITIES, "custom")


def test_object_bars_anchor_directly() -> None:
    """shape/image/equation/table ``resolve()`` passes the object rect through."""
    deps = _deps(anchor_rect=lambda: RECT)
    for resolve in (resolve_shape, resolve_image, resolve_equation, resolve_table):
        assert resolve(deps) is RECT
    empty = _deps(anchor_rect=lambda: None)
    for resolve in (resolve_shape, resolve_image, resolve_equation, resolve_table):
        assert resolve(empty) is None


def test_toc_bar_requires_a_collapsed_caret_inside_a_toc_entry() -> None:
    active = _deps(in_toc=lambda: True, has_range_selection=lambda: False, anchor_rect=lambda: RECT)
    assert resolve_toc(active) is RECT
    assert resolve_toc(_deps(**{**vars(active), "has_range_selection": lambda: True})) is None
    assert resolve_toc(_deps(**{**vars(active), "in_toc": lambda: False})) is None


def test_hyperlink_bar_defers_to_the_format_bar_and_the_toc_bar() -> None:
    on_link = _deps(
        link_url=lambda: "https://example.com",
        has_range_selection=lambda: False,
        in_toc=lambda: False,
        anchor_rect=lambda: RECT,
    )
    assert resolve_hyperlink(on_link) is RECT
    with_range = _deps(**{**vars(on_link), "has_range_selection": lambda: True})
    assert resolve_hyperlink(with_range) is None
    assert resolve_hyperlink(_deps(**{**vars(on_link), "in_toc": lambda: True})) is None
    assert resolve_hyperlink(_deps(**{**vars(on_link), "link_url": lambda: None})) is None
    without_toc = _deps(
        link_url=lambda: "https://example.com",
        has_range_selection=lambda: False,
        in_toc=None,
        anchor_rect=lambda: RECT,
    )
    assert resolve_hyperlink(without_toc) is RECT


def test_note_bar_requires_a_note_at_a_collapsed_caret() -> None:
    deps = _deps(
        note=lambda: NoteCaretInfo(kind="footnote", id="n1"),
        has_range_selection=lambda: False,
        anchor_rect=lambda: RECT,
    )
    assert resolve_note(deps) is RECT
    assert resolve_note(_deps(**{**vars(deps), "has_range_selection": lambda: True})) is None
    assert resolve_note(_deps(**{**vars(deps), "note": lambda: None})) is None


def test_review_bar_requires_a_review_item_at_a_collapsed_caret() -> None:
    deps = _deps(
        review=lambda: ReviewCaretInfo(kind="suggestion", id="s1"),
        has_range_selection=lambda: False,
        anchor_rect=lambda: RECT,
    )
    assert resolve_review(deps) is RECT
    assert resolve_review(_deps(**{**vars(deps), "has_range_selection": lambda: True})) is None
    assert resolve_review(_deps(**{**vars(deps), "review": lambda: None})) is None


def test_list_bar_requires_a_list_at_a_collapsed_caret() -> None:
    deps = _deps(
        list_kind=lambda: "bullet",
        has_range_selection=lambda: False,
        anchor_rect=lambda: RECT,
    )
    assert resolve_list(deps) is RECT
    assert resolve_list(_deps(**{**vars(deps), "has_range_selection": lambda: True})) is None
    assert resolve_list(_deps(**{**vars(deps), "list_kind": lambda: None})) is None


def test_insert_menu_bar_only_on_an_empty_paragraph() -> None:
    deps = _deps(on_empty_paragraph=lambda: True, anchor_rect=lambda: RECT)
    assert resolve_insert_menu(deps) is RECT
    assert resolve_insert_menu(_deps(**{**vars(deps), "on_empty_paragraph": lambda: False})) is None


_CURRENT_FORMAT = CurrentFormat(
    style_id=None,
    font_family=None,
    font_size_px=None,
    line_height=None,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    highlight=False,
    superscript=False,
    subscript=False,
    caps=False,
    small_caps=False,
    double_strikethrough=False,
    underline_style=None,
    underline_color=None,
    position_px=None,
    width_scale_pct=None,
    letter_spacing_px=None,
    kerning_min_px=None,
    emphasis_mark=None,
    outline=False,
    shadow=False,
    emboss=False,
    imprint=False,
    fit_text_px=None,
    align=None,
    direction=None,
    list_kind=None,
    image_selected=False,
    shape_selected=False,
    multiple_shapes_selected=False,
    group_selected=False,
    in_table=False,
    in_content_control=False,
)


def _ctx() -> ToolbarContext:
    return ToolbarContext(
        format=_CURRENT_FORMAT,
        selection=None,
        has_range=False,
        link_url=None,
        selection_rect=lambda: RECT,
        object_rect=lambda: None,
    )


def test_custom_bar_defaults_to_the_selection_anchor() -> None:
    ctx = _ctx()
    always = ContextToolbarSpec(id="myco.table", when=lambda c: True, buttons=())
    assert resolve_custom(always, ctx) is RECT
    never = ContextToolbarSpec(id="myco.table", when=lambda c: False, buttons=())
    assert resolve_custom(never, ctx) is None
    other = AnchorRect(left=0, top=0, width=10, height=10)
    anchored = ContextToolbarSpec(
        id="myco.table",
        when=lambda c: True,
        buttons=(),
        anchor=lambda c: other,
    )
    assert resolve_custom(anchored, ctx) is other
