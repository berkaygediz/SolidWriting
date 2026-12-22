# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Length conversions shared by the import and export pipelines."""

from __future__ import annotations

import math

from solidwriting.formats.docx.units import _round_half_up

__all__ = [
    "multiplier_to_line",
    "px_to_eighth_points",
    "px_to_emu",
    "px_to_half_points",
    "px_to_points",
    "px_to_twips",
]


def _finite(n: float) -> float:
    """Return ``n`` unchanged unless it is non-finite.

    A non-finite value (NaN or infinity from an unset style field) would
    serialize to an invalid ``w:val="NaN"`` and corrupt the .docx. Python's
    ``math.isfinite`` raises instead of coercing, so the TypeError is
    mapped to that same ``false`` outcome."""
    try:
        return n if math.isfinite(n) else 0.0
    except TypeError:
        return 0.0


def px_to_twips(px: float) -> int:
    return _round_half_up(_finite(px) * 15)


def px_to_half_points(px: float) -> int:
    return _round_half_up(_finite(px) * 1.5)


def px_to_points(px: float) -> int:
    return _round_half_up(_finite(px) * 0.75)


def px_to_emu(px: float) -> int:
    return _round_half_up(_finite(px) * 9525)


def px_to_eighth_points(px: float) -> int:
    return max(2, _round_half_up(_finite(px) * 6))


def multiplier_to_line(m: float) -> int:
    return _round_half_up(_finite(m) * 240)
