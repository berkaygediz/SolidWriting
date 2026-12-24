# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility shim for :mod:`unified_libs.ooxml.units`."""

from __future__ import annotations

from unified_libs.ooxml.units import (
    TwipsBox,
    emu_to_px,
    half_points_to_px,
    line_auto_to_multiplier,
    margin_twips_to_px,
    round2,
    round4,
    twips_to_px,
)
from unified_libs.ooxml.units import _round_half_up as _round_half_up

__all__ = [
    "TwipsBox",
    "emu_to_px",
    "half_points_to_px",
    "line_auto_to_multiplier",
    "margin_twips_to_px",
    "round2",
    "round4",
    "twips_to_px",
]
