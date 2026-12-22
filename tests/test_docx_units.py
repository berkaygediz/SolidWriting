# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Conversion between OOXML units and layout pixels."""

from __future__ import annotations

import pytest

from solidwriting.formats.docx.units import (
    emu_to_px,
    half_points_to_px,
    line_auto_to_multiplier,
    round2,
    twips_to_px,
)

# ---------------------------------------------------------------------------


def test_converts_twips_to_px_96dpi():
    """
    "converts twips to px (96dpi)"
    """
    assert twips_to_px(1440) == 96  # 1 inch
    assert twips_to_px(720) == 48  # 0.5 inch
    assert twips_to_px(240) == 16  # 12pt


def test_converts_half_points_to_px():
    """
    "converts half-points to px"
    """
    assert half_points_to_px(24) == 16  # 12pt
    assert half_points_to_px(22) == pytest.approx(14.6667, rel=0.0, abs=0.5 * 10**-3)


def test_converts_emu_to_px():
    """
    "converts EMU to px"
    """
    assert emu_to_px(914400) == 96  # 1 inch


def test_converts_auto_line_spacing_to_a_multiplier():
    """
    "converts auto line spacing to a multiplier"
    """
    assert line_auto_to_multiplier(240) == 1
    assert line_auto_to_multiplier(360) == 1.5
    assert line_auto_to_multiplier(480) == 2


def test_rounds_to_2_decimals():
    """
    "rounds to 2 decimals"
    """
    assert round2(14.66666) == 14.67
    assert round2(96) == 96
