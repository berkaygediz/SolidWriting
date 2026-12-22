# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for minor run effects.

Paint-decision layer for minor run effects: ``run_vertical_shift``
folds the w:position raise/lower into the sub/superscript shift,
``width_scale`` turns w:w into a horizontal stretch factor, and
``double_strike_offsets`` places the two w:dstrike rules. Pure math - they pin
paint behavior without a canvas."""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.layout.paint_style import (
    double_strike_offsets,
    run_vertical_shift,
    vertical_shift,
    width_scale,
)
from solidwriting.model.document import CharStyle

# --- builders --------------------------

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)


# ---------------------------------------------------------------------------


def test_is_zero_with_no_position_or_sub_super():
    """is zero with no position or sub/super"""
    assert run_vertical_shift(CHAR) == 0


def test_raises_negative_y_for_a_positive_position_lowers_for_a_negative_one():
    """raises (negative y) for a positive position, lowers for a negative one"""
    assert run_vertical_shift(replace(CHAR, position_px=4)) == -4
    assert run_vertical_shift(replace(CHAR, position_px=-4)) == 4


def test_stacks_on_top_of_the_sub_superscript_shift():
    """stacks on top of the sub/superscript shift"""
    base = vertical_shift("super", CHAR.font_size_px)
    shifted = run_vertical_shift(replace(CHAR, vertical_align="super", position_px=2))
    assert shifted == pytest.approx(base - 2)


# ---------------------------------------------------------------------------


def test_defaults_to_1_no_scaling():
    """defaults to 1 (no scaling)"""
    assert width_scale(CHAR) == 1


def test_turns_a_percentage_into_a_factor():
    """turns a percentage into a factor"""
    assert width_scale(replace(CHAR, width_scale_pct=150)) == 1.5
    assert width_scale(replace(CHAR, width_scale_pct=66)) == pytest.approx(0.66)


def test_ignores_a_non_positive_percentage():
    """ignores a non-positive percentage"""
    assert width_scale(replace(CHAR, width_scale_pct=0)) == 1


# ---------------------------------------------------------------------------


def test_returns_two_distinct_offsets_straddling_the_single_strike_line():
    """returns two distinct offsets straddling the single-strike line"""
    a, b = double_strike_offsets(16)
    assert a < b
    assert b - a > 0
