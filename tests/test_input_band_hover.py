# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for band region math.

UTF-16 discipline: every assertion here is document px / a page index - no
text offsets (no ``u16_len`` site)."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.input.band_hover_controller import BandPageGeom, band_region_rect
from solidwriting.model.document import PageMargins

PAGE = BandPageGeom(
    index=2,
    width_px=816,  # 8.5in @96dpi
    height_px=1056,  # 11in @96dpi
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    content_top_px=96,
    content_bottom_px=960,
)



def test_spans_the_full_page_width_for_both_bands():
    assert band_region_rect(PAGE, "header").x == 0.0
    assert band_region_rect(PAGE, "header").width == PAGE.width_px
    assert band_region_rect(PAGE, "footer").x == 0.0
    assert band_region_rect(PAGE, "footer").width == PAGE.width_px


def test_puts_the_header_from_the_page_top_down_to_the_body_content_top():
    """puts the header from the page top down to the body content top"""
    header = band_region_rect(PAGE, "header")
    assert header.page_index == 2
    assert header.x == 0.0
    assert header.y == 0
    assert header.width == PAGE.width_px
    assert header.height == 96  # contentTopPx


def test_puts_the_footer_from_the_body_content_bottom_to_the_page_bottom():
    """puts the footer from the body content bottom to the page bottom"""
    footer = band_region_rect(PAGE, "footer")
    assert footer.page_index == 2
    assert footer.x == 0.0
    assert footer.y == 960  # contentBottomPx
    assert footer.width == PAGE.width_px
    assert footer.height == 96  # heightPx - contentBottomPx


def test_tracks_a_tall_header_that_has_pushed_the_content_box_down():
    """tracks a tall header that has pushed the content box down"""
    # A header taller than the top margin lowers contentTopPx's counterpart -
    # here contentTopPx grew to 200, so the header region grows with it.
    tall = replace(PAGE, content_top_px=200)
    assert band_region_rect(tall, "header").height == 200


def test_carries_the_page_index_through_so_the_overlay_mounts_on_the_right_page():
    """carries the page index through so the overlay mounts on the right page"""
    assert band_region_rect(replace(PAGE, index=7), "footer").page_index == 7
