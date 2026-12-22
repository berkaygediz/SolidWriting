# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for bullets as vector shapes.

The three default bullet levels (•/◦/▪) are drawn as vector shapes rather
than glyphs so ◦ (U+25E6) and ▪ (U+25AA) - absent from the bundled PDF Latin
font subset - never render as .notdef/tofu in the export.
``bullet_shape_for`` is the shared decision both painters use; these tests pin
the shape selection and geometry without a canvas or PDF writer."""

from __future__ import annotations

from solidwriting.layout.paint_style import (
    BULLET_DISC,
    BULLET_RING,
    BULLET_SQUARE,
    BulletDisc,
    BulletRing,
    BulletSquare,
    bullet_shape_for,
)

# --- builders --------------------------

FS = 16
X = 100
BASELINE = 200


# ---------------------------------------------------------------------------


def test_maps_u2022_to_a_filled_disc():
    """maps • (U+2022) to a filled disc"""
    shape = bullet_shape_for(BULLET_DISC, FS, X, BASELINE)
    assert isinstance(shape, BulletDisc)
    assert shape.r > 0
    # Centred a touch right of the marker's left edge and above the baseline.
    assert shape.cx > X
    assert shape.cy < BASELINE


def test_maps_u25e6_white_bullet_to_a_stroked_ring():
    """maps ◦ (U+25E6 WHITE BULLET) to a stroked ring"""
    shape = bullet_shape_for(BULLET_RING, FS, X, BASELINE)
    assert isinstance(shape, BulletRing)
    assert shape.r > 0
    assert shape.line_width > 0
    # The ring's stroke must be thinner than its radius (otherwise it fills in).
    assert shape.line_width < shape.r


def test_maps_u25aa_black_small_square_to_a_filled_square():
    """maps ▪ (U+25AA BLACK SMALL SQUARE) to a filled square"""
    shape = bullet_shape_for(BULLET_SQUARE, FS, X, BASELINE)
    assert isinstance(shape, BulletSquare)
    assert shape.size > 0
    # The box is centred on the bullet centre (above the baseline, right of x).
    assert shape.x > X
    assert shape.y + shape.size < BASELINE


def test_scales_the_shape_with_the_font_size():
    """scales the shape with the font size"""
    small = bullet_shape_for(BULLET_DISC, 10, X, BASELINE)
    large = bullet_shape_for(BULLET_DISC, 30, X, BASELINE)
    assert isinstance(small, BulletDisc)
    assert isinstance(large, BulletDisc)
    assert large.r > small.r


def test_returns_none_for_numbered_and_custom_markers_they_paint_as_text():
    """Returns absent for numbered and custom markers (they paint as text)."""
    assert bullet_shape_for("1.", FS, X, BASELINE) is None
    assert bullet_shape_for("a)", FS, X, BASELINE) is None
    assert bullet_shape_for("›", FS, X, BASELINE) is None  # a custom bullet glyph
    assert bullet_shape_for("", FS, X, BASELINE) is None
