# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for crop-overlay geometry."""

from __future__ import annotations

import pytest

from solidwriting.input.object_controller import (
    CropInsets,
    crop_insets_from_window,
    full_source_rect,
    is_empty_crop,
    window_rect_from_insets,
)
from solidwriting.layout.geometry import Rect


def rect(x: float, y: float, width: float, height: float) -> Rect:
    return Rect(page_index=0, x=x, y=y, width=width, height=height)


def near(a: float, b: float) -> None:
    assert a == pytest.approx(b, rel=0.0, abs=0.5 * 10.0**-6)




def test_an_un_cropped_image_s_full_source_rect_is_its_displayed_box():
    """an un-cropped image's full source rect IS its displayed box"""
    r = rect(100, 50, 200, 120)
    full = full_source_rect(r, CropInsets(left=0, top=0, right=0, bottom=0))
    assert full.x == 100
    assert full.y == 50
    assert full.width == 200
    assert full.height == 120


def test_derives_the_full_source_rect_so_the_current_crop_window_maps_onto_the_box():
    """derives the full source rect so the current crop window maps onto the box"""
    # 200px box shows the middle 50% horizontally (left .25 / right .25) -> full is 400px,
    # shifted left by .25*400 = 100 so the window [.25,.75] lands back on the box.
    r = rect(100, 50, 200, 100)
    crop = CropInsets(left=0.25, top=0.2, right=0.25, bottom=0.2)
    full = full_source_rect(r, crop)
    near(full.width, 400)
    near(full.height, 100 / 0.6)
    near(full.x, 100 - 0.25 * 400)
    # The window rect back out of that full rect must equal the original displayed box.
    win = window_rect_from_insets(full, crop)
    near(win.x, r.x)
    near(win.y, r.y)
    near(win.width, r.width)
    near(win.height, r.height)


def test_round_trips_insets_window_within_the_full_source_rect():
    """round-trips insets ⇄ window within the full source rect"""
    full = rect(0, 0, 400, 300)
    crop = CropInsets(left=0.1, top=0.2, right=0.05, bottom=0.15)
    win = window_rect_from_insets(full, crop)
    back = crop_insets_from_window(full, win)
    near(back.left, crop.left)
    near(back.top, crop.top)
    near(back.right, crop.right)
    near(back.bottom, crop.bottom)


def test_a_window_dragged_to_the_top_left_quadrant_yields_right_bottom_half_insets():
    """a window dragged to the top-left quadrant yields right=bottom=0.5 insets"""
    full = rect(0, 0, 400, 200)
    insets = crop_insets_from_window(full, rect(0, 0, 200, 100))
    assert insets == CropInsets(left=0, top=0, right=0.5, bottom=0.5)


def test_clamps_insets_into_the_unit_interval_even_when_the_window_pokes_outside():
    """clamps insets into [0,1) even when the window pokes outside the source"""
    full = rect(0, 0, 100, 100)
    insets = crop_insets_from_window(full, rect(-20, -20, 200, 200))
    assert insets.left == 0
    assert insets.top == 0
    assert insets.right == 0
    assert insets.bottom == 0


def test_is_empty_crop_only_treats_a_near_full_frame_window_as_no_crop():
    """isEmptyCrop only treats a (near) full-frame window as no crop"""
    assert is_empty_crop(CropInsets(left=0, top=0, right=0, bottom=0)) is True
    assert is_empty_crop(CropInsets(left=0.0001, top=0, right=0, bottom=0)) is True
    assert is_empty_crop(CropInsets(left=0.05, top=0, right=0, bottom=0)) is False
