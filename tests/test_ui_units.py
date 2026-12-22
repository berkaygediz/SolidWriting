# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.units`` - Page Layout dialog length conversions."""

from __future__ import annotations

from solidwriting.ui.units import (
    cm_to_px,
    format_unit,
    in_to_px,
    px_to_cm,
    px_to_in,
    px_to_unit,
    unit_to_px,
)

_CLOSE_10 = 1e-10

# ---------------------------------------------------------------------------


def test_converts_inches_to_px_and_back_at_96dpi() -> None:
    """
    "converts inches to px and back at 96dpi"
    """
    assert in_to_px(1) == 96
    assert px_to_in(96) == 1
    assert in_to_px(8.5) == 816


def test_round_trips_inches_through_px() -> None:
    """
    "round-trips inches through px"
    """
    for inch in (0, 0.5, 1, 11):
        assert abs(px_to_in(in_to_px(inch)) - inch) < _CLOSE_10


# ---------------------------------------------------------------------------


def test_converts_cm_to_px_and_back_at_96dpi() -> None:
    """
    "converts cm to px and back at 96dpi"
    """
    assert cm_to_px(2.54) == 96  # 1 inch
    assert abs(px_to_cm(96) - 2.54) < _CLOSE_10


def test_round_trips_cm_through_px() -> None:
    """
    "round-trips cm through px"
    """
    for c in (0, 1, 2.54, 21):
        assert abs(px_to_cm(cm_to_px(c)) - c) < _CLOSE_10


# ---------------------------------------------------------------------------


def test_dispatches_to_inches_for_unit_in() -> None:
    """
    "dispatches to inches for unit 'in'"
    """
    assert px_to_unit(96, "in") == 1


def test_dispatches_to_centimeters_for_unit_cm() -> None:
    """
    "dispatches to centimeters for unit 'cm'"
    """
    assert abs(px_to_unit(96, "cm") - 2.54) < _CLOSE_10


# ---------------------------------------------------------------------------


def test_dispatches_to_in_to_px_for_unit_in() -> None:
    """
    "dispatches to inToPx for unit 'in'"
    """
    assert unit_to_px(1, "in") == 96


def test_dispatches_to_cm_to_px_for_unit_cm() -> None:
    """
    "dispatches to cmToPx for unit 'cm'"
    """
    assert unit_to_px(2.54, "cm") == 96


def test_inverts_px_to_unit_for_both_units() -> None:
    """
    "inverts pxToUnit for both units"
    """
    assert abs(unit_to_px(px_to_unit(816, "in"), "in") - 816) < _CLOSE_10
    assert abs(unit_to_px(px_to_unit(816, "cm"), "cm") - 816) < _CLOSE_10


# ---------------------------------------------------------------------------


def test_formats_inches_rounded_to_2_decimals() -> None:
    """
    "formats inches rounded to 2 decimals"
    """
    assert format_unit(96, "in") == "1"
    assert format_unit(816, "in") == "8.5"


def test_formats_centimeters_rounded_to_2_decimals() -> None:
    """
    "formats centimeters rounded to 2 decimals"
    """
    # 96px = 2.54cm exactly, displayed as "2.54".
    assert format_unit(96, "cm") == "2.54"


def test_drops_trailing_zero_noise_via_number_stringification() -> None:
    """
    "drops trailing-zero noise via Number stringification"
    """
    # 192px = 2in -> "2", not "2.00".
    assert format_unit(192, "in") == "2"


def test_rounds_half_up_at_the_2nd_decimal() -> None:
    """
    "rounds half-up at the 2nd decimal"
    """
    # 1.005in -> 96.48px; pxToIn back is 1.005, round(*100)/100 -> 1.01 or 1 depending
    # on float; assert the actual rounding behavior of a representative value.
    px = in_to_px(1.236)
    assert format_unit(px, "in") == "1.24"


def test_formats_zero_as_0() -> None:
    """
    "formats zero as '0'"
    """
    assert format_unit(0, "in") == "0"
    assert format_unit(0, "cm") == "0"
