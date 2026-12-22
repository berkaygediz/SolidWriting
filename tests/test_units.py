# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Coverage for solidwriting.model.units - px/pt conversion helpers."""

from __future__ import annotations

from solidwriting.model.units import (
    PT_PER_INCH,
    PX_PER_INCH,
    pt_to_px,
    px_to_pt,
)


def test_constants_match_the_reference() -> None:
    assert PX_PER_INCH == 96
    assert PT_PER_INCH == 72


def test_px_to_pt_scales_by_three_quarters() -> None:
    assert px_to_pt(96) == 72.0
    assert px_to_pt(0) == 0.0
    assert px_to_pt(16) == 12.0


def test_pt_to_px_scales_by_four_thirds() -> None:
    assert pt_to_px(72) == 96.0
    assert pt_to_px(0) == 0.0
    assert pt_to_px(9) == 12.0


def test_conversions_round_trip() -> None:
    for px in (1.0, 12.5, 37.25, 640.0):
        assert pt_to_px(px_to_pt(px)) == px
