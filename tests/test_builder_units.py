# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for builder units."""

from __future__ import annotations

import pytest

from solidwriting.formats.builder import PAGE_SIZES, cm, inches, pt, twips
from solidwriting.formats.builder.units import PageSize


def test_converts_inches_to_px_at_96dpi() -> None:
    """
    "converts inches to px at 96dpi"
    """
    assert inches(1) == 96
    assert inches(8.5) == 816  # Letter width
    assert inches(0) == 0




def test_converts_centimeters_to_px_at_96dpi() -> None:
    """
    "converts centimeters to px at 96dpi"
    """
    assert cm(2.54) == 96  # 1 inch
    assert cm(0) == 0
    assert cm(21) == pytest.approx(793.7, abs=0.05)  # A4 width




def test_converts_points_1_72in_to_px_at_96dpi() -> None:
    """
    "converts points (1/72in) to px at 96dpi"
    """
    assert pt(72) == 96  # 1 inch
    assert pt(12) == 16  # 12pt body text
    assert pt(0) == 0




def test_converts_twips_1_20pt_to_px_matching_the_import_factor_of_15() -> None:
    """
    "converts twips (1/20pt) to px, matching the import factor of /15"
    """
    assert twips(1440) == 96  # 1 inch
    assert twips(15) == 1
    assert twips(240) == 16  # 12pt




def test_inches_and_pt_agree_72pt_1in() -> None:
    """
    "inches and pt agree (72pt = 1in)"
    """
    assert pt(72) == inches(1)


def test_twips_and_pt_agree_20twip_1pt() -> None:
    """
    "twips and pt agree (20twip = 1pt)"
    """
    assert twips(20) == pt(1)




def test_exposes_letter_as_the_editor_default_816x1056_px() -> None:
    """
    "exposes Letter as the editor default (816x1056 px)"
    """
    assert PAGE_SIZES["Letter"] == PageSize(page_width_px=816, page_height_px=1056)


def test_derives_letter_dimensions_from_inches_8_5_x_11() -> None:
    """
    "derives Letter dimensions from inches (8.5 x 11)"
    """
    assert PAGE_SIZES["Letter"].page_width_px == inches(8.5)
    assert PAGE_SIZES["Letter"].page_height_px == inches(11)


def test_includes_the_common_named_sizes() -> None:
    """
    "includes the common named sizes"
    """
    assert sorted(PAGE_SIZES) == sorted(["A3", "A4", "Legal", "Letter", "Tabloid"])


def test_gives_every_page_a_positive_width_and_height() -> None:
    """
    "gives every page a positive width and height"
    """
    for size in PAGE_SIZES.values():
        assert size.page_width_px > 0
        assert size.page_height_px > 0
        assert size.page_height_px >= size.page_width_px  # portrait
