# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the padded decor box.

Geometry of the paragraph-decoration box: the shading fill and the
w:pBdr border rectangle are expanded OUTWARD by the border-to-text padding so a
wide/double rule sits outside the glyphs. The canvas renderer and the PDF
painter both derive the box from this single helper, so they agree by
construction. Pure math - pins the geometry without a canvas."""

from __future__ import annotations

from solidwriting.layout.layout_tree import ParaDecor
from solidwriting.layout.paint_style import PARA_BORDER_PAD_PX, ParaDecorBox, para_decor_box

# ---------------------------------------------------------------------------


def test_expands_the_text_box_outward_symmetrically_by_the_padding():
    """
    "expands the text box outward symmetrically by the padding"
    """
    box = para_decor_box(100, 200, ParaDecor(width=624, height=16, pad=PARA_BORDER_PAD_PX))
    p = PARA_BORDER_PAD_PX
    assert box.x == 100 - p
    assert box.y == 200 - p
    assert box.width == 624 + 2 * p
    assert box.height == 16 + 2 * p
    # The padding clears the text edges on every side.
    assert box.x < 100
    assert box.x + box.width > 100 + 624
    assert box.y < 200
    assert box.y + box.height > 200 + 16


def test_is_the_bare_text_box_when_there_is_no_padding_shading_only_undecorated():
    """
    "is the bare text box when there is no padding (shading-only / undecorated)"
    """
    box = para_decor_box(100, 200, ParaDecor(width=624, height=16, pad=0))
    assert box == ParaDecorBox(x=100, y=200, width=624, height=16)


def test_treats_a_missing_pad_as_zero():
    """
    "treats a missing pad as zero"
    """
    box = para_decor_box(100, 200, ParaDecor(width=624, height=16))
    assert box == ParaDecorBox(x=100, y=200, width=624, height=16)
