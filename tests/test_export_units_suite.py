# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for px (96dpi) → OOXML units.

No Qt, no I/O."""

from __future__ import annotations

from solidwriting.formats.export_units import (
    multiplier_to_line,
    px_to_eighth_points,
    px_to_emu,
    px_to_half_points,
    px_to_twips,
)


def test_converts_px_to_twips_at_15_twips_per_px() -> None:
    """
    "converts px to twips at 15 twips/px"
    """
    assert px_to_twips(96) == 1440  # 1 inch
    assert px_to_twips(48) == 720  # 0.5 inch
    assert px_to_twips(16) == 240  # 12pt


def test_rounds_to_the_nearest_integer_twip() -> None:
    """
    "rounds to the nearest integer twip"
    """
    assert px_to_twips(1) == 15
    assert px_to_twips(1.03) == 15  # 15.45 -> 15
    assert px_to_twips(1.04) == 16  # 15.6 -> 16


def test_coerces_a_non_finite_value_to_0() -> None:
    """
    "coerces a non-finite value to 0"
    """
    assert px_to_twips(float("nan")) == 0
    assert px_to_twips(float("inf")) == 0
    assert px_to_twips(float("-inf")) == 0


def test_handles_zero_and_negatives() -> None:
    """
    "handles zero and negatives"
    """
    assert px_to_twips(0) == 0
    assert px_to_twips(-16) == -240




def test_converts_px_to_half_points_at_1_5_hp_per_px() -> None:
    """
    "converts px to half-points at 1.5 hp/px"
    """
    assert px_to_half_points(16) == 24  # 12pt font
    assert px_to_half_points(8) == 12


def test_rounds_to_the_nearest_half_point() -> None:
    """
    "rounds to the nearest half-point"
    """
    assert px_to_half_points(14.6667) == 22  # 22.0 -> 22 (OOXML's 11pt default)


def test_coerces_non_finite_to_0() -> None:
    """
    "coerces non-finite to 0"
    """

    assert px_to_half_points(float("nan")) == 0




def test_converts_px_to_emu_at_9525_emu_per_px() -> None:
    """
    "converts px to EMU at 9525 EMU/px"
    """
    assert px_to_emu(96) == 914400  # 1 inch
    assert px_to_emu(1) == 9525


def test_coerces_non_finite_to_0_for_emu() -> None:
    """
    "coerces non-finite to 0"
    """

    assert px_to_emu(float("inf")) == 0




def test_converts_px_to_eighth_points_at_6_sz_per_px() -> None:
    """
    "converts px to eighth-points at 6 sz/px"
    """
    assert px_to_eighth_points(1) == 6
    assert px_to_eighth_points(2) == 12


def test_clamps_the_result_up_to_a_minimum_of_2_hairline_stays_visible() -> None:
    r"""
    "clamps the result up to a minimum of 2 (hairline stays visible)"
    """
    assert px_to_eighth_points(0) == 2
    assert px_to_eighth_points(0.1) == 2  # round(0.6)=1 -> clamped to 2
    assert px_to_eighth_points(0.33) == 2  # round(1.98)=2


def test_coerces_non_finite_to_the_clamped_minimum() -> None:
    """
    "coerces non-finite to the clamped minimum"
    """
    # non-finite input clamps to the minimum of 2
    assert px_to_eighth_points(float("nan")) == 2




def test_converts_a_line_height_multiplier_to_240ths() -> None:
    """
    "converts a line-height multiplier to 240ths"
    """
    assert multiplier_to_line(1) == 240
    assert multiplier_to_line(1.5) == 360
    assert multiplier_to_line(2) == 480


def test_coerces_non_finite_to_0_for_multiplier_to_line() -> None:
    """
    "coerces non-finite to 0"
    """

    assert multiplier_to_line(float("nan")) == 0




def test_twips_invert_import_twips_to_px_for_whole_inches() -> None:
    """
    "twips invert import twipsToPx for whole inches"
    """
    # 1 inch = 96px = 1440tw; pxToTwips is the documented inverse of twipsToPx.
    for inch in (0.5, 1, 2, 8.5):
        px = inch * 96
        assert px_to_twips(px) / 15 == px


def test_emu_invert_import_emu_to_px_exactly_no_rounding_loss_at_whole_px() -> None:
    r"""
    "EMU invert import emuToPx exactly (no rounding loss at whole px)"
    """
    for px in (1, 10, 96, 816):
        assert px_to_emu(px) / 9525 == px
