# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for tiny-shape adaptation."""

from __future__ import annotations

from solidwriting.input.object_controller import adaptive_handles, flip_rotate_left

CORNERS = ["ne", "nw", "se", "sw"]


def handle_names(box_w: float, box_h: float) -> list[str]:
    """[...adaptiveHandles(boxW, boxH).visible].sort()``."""
    return sorted(adaptive_handles(box_w, box_h).visible)




def test_shows_all_8_handles_on_a_comfortably_large_box_no_corner_outset():
    """shows all 8 handles on a comfortably large box, no corner outset"""
    a = adaptive_handles(100, 80)
    assert handle_names(100, 80) == ["e", "n", "ne", "nw", "s", "se", "sw", "w"]
    assert a.corner_outset == 0


def test_always_keeps_the_four_corner_handles():
    boxes: list[tuple[float, float]] = [(100, 80), (20, 80), (80, 20), (12, 12), (1, 1)]
    for w, h in boxes:
        for c in CORNERS:
            assert c in adaptive_handles(w, h).visible


def test_drops_the_horizontal_midpoint_pair_when_the_box_is_too_narrow():
    """drops the horizontal-midpoint pair (n/s) when the box is too NARROW"""
    # 20px wide < 24px threshold -> n and s crowd the corners and drop; e/w stay.
    v = adaptive_handles(20, 80).visible
    assert "n" not in v
    assert "s" not in v
    assert "e" in v
    assert "w" in v


def test_drops_the_vertical_midpoint_pair_when_the_box_is_too_short():
    """drops the vertical-midpoint pair (e/w) when the box is too SHORT"""
    v = adaptive_handles(100, 20).visible
    assert "e" not in v
    assert "w" not in v
    assert "n" in v
    assert "s" in v


def test_keeps_only_the_corners_on_a_box_tiny_on_both_axes():
    assert handle_names(12, 12) == CORNERS


def test_drops_a_midpoint_pair_exactly_at_the_sub_threshold_boundary_24px():
    """drops a midpoint pair exactly at the sub-threshold boundary (24px)"""
    # `< 24` - 24 still shows the midpoints, 23 drops them.
    assert "n" in adaptive_handles(24, 80).visible
    assert "n" not in adaptive_handles(23, 80).visible
    assert "e" in adaptive_handles(80, 24).visible
    assert "e" not in adaptive_handles(80, 23).visible


def test_pushes_corners_outward_only_once_the_box_is_tiny_on_either_axis():
    """pushes corners outward only once the box is tiny on either axis (≤16px)"""
    assert adaptive_handles(100, 80).corner_outset == 0  # roomy
    assert adaptive_handles(17, 100).corner_outset == 0  # just above the threshold
    assert adaptive_handles(16, 100).corner_outset > 0  # at the threshold
    assert adaptive_handles(10, 100).corner_outset > 0  # one tiny axis is enough
    assert adaptive_handles(12, 12).corner_outset > 0




def test_keeps_the_handle_on_the_right_when_there_is_room_before_the_page_edge():
    """keeps the handle on the right when there's room before the page edge"""
    assert flip_rotate_left(400, 816) is False  # frame right far from the 816px page edge
    assert flip_rotate_left(788, 816) is False  # 788 + 28 = 816, exactly fits


def test_flips_to_the_left_once_the_right_side_handle_would_spill_off_the_page():
    """flips to the left once the right-side handle would spill off the page"""
    assert flip_rotate_left(800, 816) is True  # 800 + 28 > 816
    assert flip_rotate_left(816, 816) is True  # frame flush with the page edge


def test_honours_a_custom_reserve():
    assert flip_rotate_left(800, 816, 10) is False  # 810 <= 816
    assert flip_rotate_left(806, 816, 10) is False  # 816 exactly fits
    assert flip_rotate_left(807, 816, 10) is True  # 817 > 816
