# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.floating_bar_position`` - floating bar placement math."""

from __future__ import annotations

from solidwriting.ui.floating_bar_position import (
    AnchorRect,
    BarSize,
    Viewport,
    anchor_in_view,
    place_selection_bar,
)

VP = Viewport(width=1000, height=800)


def _vp(top: float) -> Viewport:
    return Viewport(width=VP.width, height=VP.height, top=top)


# ---------------------------------------------------------------------------


def test_centers_the_bar_horizontally_over_the_anchor_and_sits_above_it() -> None:
    """
    "centers the bar horizontally over the anchor and sits above it"
    """
    # Anchor at x=400..500 (center 450), bar 200 wide → left = 450 - 100 = 350.
    anchor = AnchorRect(left=400, top=300, width=100, height=20)
    p = place_selection_bar(anchor, BarSize(width=200, height=30), VP)
    assert p.left == 350
    # top = anchor.top - barH - gap(8) = 300 - 30 - 8 = 262.
    assert p.top == 262


def test_flips_below_the_anchor_when_there_is_no_room_above_the_top_guard() -> None:
    """
    "flips below the anchor when there is no room above the top guard"
    """
    anchor = AnchorRect(left=400, top=40, width=100, height=20)
    p = place_selection_bar(anchor, BarSize(width=200, height=30), VP)
    # above = 40 - 30 - 8 = 2 < topGuard(56) → below = top + height + gap = 40 + 20 + 8.
    assert p.top == 68


def test_clamps_to_the_left_margin_when_the_anchor_is_near_the_left_edge() -> None:
    """
    "clamps to the left margin when the anchor is near the left edge"
    """
    anchor = AnchorRect(left=0, top=400, width=20, height=20)
    p = place_selection_bar(anchor, BarSize(width=200, height=30), VP)
    assert p.left == 8  # default margin


def test_clamps_to_the_right_margin_when_the_anchor_is_near_the_right_edge() -> None:
    """
    "clamps to the right margin when the anchor is near the right edge"
    """
    anchor = AnchorRect(left=980, top=400, width=20, height=20)
    p = place_selection_bar(anchor, BarSize(width=200, height=30), VP)
    # maxLeft = viewport.width - barW - margin = 1000 - 200 - 8 = 792.
    assert p.left == 792


def test_honors_a_custom_gap() -> None:
    """
    "honors a custom gap"
    """
    anchor = AnchorRect(left=400, top=300, width=100, height=20)
    p = place_selection_bar(anchor, BarSize(width=200, height=30), VP, gap=20)
    assert p.top == 250  # 300 - 30 - 20


def test_uses_viewport_top_as_the_guard_so_it_never_renders_over_the_ribbon() -> None:
    """
    "uses viewport.top as the guard so it never renders over the ribbon"
    """
    # Anchor just below a 140px ribbon: room "above" (top 100) would land in the
    # ribbon, so it must flip below instead of placing at 100.
    anchor = AnchorRect(left=400, top=150, width=100, height=20)
    p = place_selection_bar(anchor, BarSize(width=200, height=30), _vp(140))
    # above = 150 - 30 - 8 = 112 < topGuard(140) → below = 150 + 20 + 8 = 178.
    assert p.top == 178


def test_never_places_above_viewport_top_even_when_flipping_below_would_go_higher() -> None:
    """
    "never places above viewport.top even when flipping below would go higher"
    """
    anchor = AnchorRect(left=400, top=130, width=100, height=4)
    p = place_selection_bar(anchor, BarSize(width=200, height=30), _vp(140))
    assert p.top >= 140


# ---------------------------------------------------------------------------


def test_sits_in_the_left_margin_vertically_centered_on_the_line() -> None:
    """
    "sits in the left margin, vertically centered on the line"
    """
    anchor = AnchorRect(left=300, top=400, width=400, height=20)
    p = place_selection_bar(anchor, BarSize(width=24, height=24), VP, mode="gutter")
    assert p.left == 268  # anchor.left - barW - gap = 300 - 24 - 8
    assert p.top == 398  # 400 + 20/2 - 24/2


def test_hugs_the_viewport_margin_when_the_gutter_is_too_narrow_for_the_bar() -> None:
    """
    "hugs the viewport margin when the gutter is too narrow for the bar"
    """
    anchor = AnchorRect(left=20, top=400, width=400, height=20)
    p = place_selection_bar(anchor, BarSize(width=24, height=24), VP, mode="gutter")
    assert p.left == 8  # 20 - 24 - 8 is negative → clamped to margin


def test_clamps_to_the_top_guard_for_a_line_scrolled_up_behind_the_ribbon() -> None:
    """
    "clamps to the top guard for a line scrolled up behind the ribbon"
    """
    anchor = AnchorRect(left=300, top=10, width=400, height=20)
    p = place_selection_bar(anchor, BarSize(width=24, height=24), _vp(140), mode="gutter")
    assert p.top == 140  # centered would be 8; topGuard = max(56, viewport.top)


def test_clamps_to_the_bottom_margin_for_a_line_below_the_fold() -> None:
    """
    "clamps to the bottom margin for a line below the fold"
    """
    anchor = AnchorRect(left=300, top=790, width=400, height=20)
    p = place_selection_bar(anchor, BarSize(width=24, height=24), VP, mode="gutter")
    assert p.top == 768  # viewport.height - barH - margin = 800 - 24 - 8


# ---------------------------------------------------------------------------


def test_is_true_for_an_anchor_inside_the_viewport() -> None:
    """
    "is true for an anchor inside the viewport"
    """
    assert anchor_in_view(AnchorRect(left=100, top=100, width=50, height=20), VP) is True


def test_is_false_for_an_anchor_scrolled_above_the_viewport() -> None:
    """
    "is false for an anchor scrolled above the viewport"
    """
    assert anchor_in_view(AnchorRect(left=100, top=-500, width=50, height=20), VP) is False


def test_is_false_for_an_anchor_scrolled_below_the_viewport() -> None:
    """
    "is false for an anchor scrolled below the viewport"
    """
    assert anchor_in_view(AnchorRect(left=100, top=900, width=50, height=20), VP) is False


def test_is_false_for_an_anchor_scrolled_up_behind_the_ribbon() -> None:
    """
    "is false for an anchor scrolled up behind the ribbon (above viewport.top)"
    """
    # Bottom at 120 is above the 140px content top → hidden, not left over the ribbon.
    ribbon_vp = _vp(140)
    assert anchor_in_view(AnchorRect(left=100, top=100, width=50, height=20), ribbon_vp) is False
    # Still visible once its bottom crosses into the content area.
    assert anchor_in_view(AnchorRect(left=100, top=135, width=50, height=20), ribbon_vp) is True
