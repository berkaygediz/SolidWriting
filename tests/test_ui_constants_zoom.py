# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.ui_constants`` - the renderer's zoom clamp."""

from __future__ import annotations

from solidwriting.ui.ui_constants import ZOOM_MAX, ZOOM_MIN, clamp_zoom

# --- the absolute clamps  -----------------------------------


def test_zoom_min_matches_the_reference() -> None:
    """ZOOM_MIN is 0.25 ( - 25%)."""
    assert ZOOM_MIN == 0.25


def test_zoom_max_matches_the_reference() -> None:
    """ZOOM_MAX is 5 ( - 500%)."""
    assert ZOOM_MAX == 5


# --- clamp_zoom ( set_zoom ) ---------------------------------


def test_clamps_a_too_small_zoom_up_to_the_minimum() -> None:
    assert clamp_zoom(0.1) == ZOOM_MIN
    assert clamp_zoom(0.0) == ZOOM_MIN
    assert clamp_zoom(-3) == ZOOM_MIN


def test_clamps_a_too_large_zoom_down_to_the_maximum() -> None:
    assert clamp_zoom(7.5) == ZOOM_MAX
    assert clamp_zoom(100) == ZOOM_MAX


def test_keeps_an_in_range_zoom_verbatim() -> None:
    """In-range zooms pass through untouched (presentational, no rounding)."""
    assert clamp_zoom(1) == 1
    assert clamp_zoom(1.15) == 1.15
    assert clamp_zoom(0.25) == ZOOM_MIN  # inclusive boundary
    assert clamp_zoom(5) == ZOOM_MAX  # inclusive boundary


def test_honors_explicit_bounds() -> None:
    """Zoom limits are taken per instance."""
    assert clamp_zoom(0.1, zoom_min=0.5, zoom_max=2) == 0.5
    assert clamp_zoom(9, zoom_min=0.5, zoom_max=2) == 2
    assert clamp_zoom(1.5, zoom_min=0.5, zoom_max=2) == 1.5
