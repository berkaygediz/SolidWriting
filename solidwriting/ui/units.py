# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Length unit conversion for the Page Layout dialog."""

from __future__ import annotations

from math import floor
from typing import Final, Literal

from solidwriting.model.units import PX_PER_INCH

__all__ = [
    "CM_PER_IN",
    "LengthUnit",
    "cm_to_px",
    "format_unit",
    "in_to_px",
    "px_to_cm",
    "px_to_in",
    "px_to_unit",
    "unit_to_px",
]

LengthUnit = Literal["in", "cm"]

CM_PER_IN: Final[float] = 2.54


def in_to_px(inch: float) -> float:
    return inch * PX_PER_INCH


def px_to_in(px: float) -> float:
    return px / PX_PER_INCH


def cm_to_px(cm: float) -> float:
    return (cm / CM_PER_IN) * PX_PER_INCH


def px_to_cm(px: float) -> float:
    return (px / PX_PER_INCH) * CM_PER_IN


def px_to_unit(px: float, u: LengthUnit) -> float:
    return px_to_in(px) if u == "in" else px_to_cm(px)


def unit_to_px(v: float, u: LengthUnit) -> float:
    return in_to_px(v) if u == "in" else cm_to_px(v)


def format_unit(px: float, u: LengthUnit) -> str:
    """Format a px length for display in the given unit, rounded to 2 decimals.
    formatting notes (half-up rounding, no trailing ``.0``)."""
    v = px_to_unit(px, u)
    r = floor(v * 100 + 0.5) / 100
    return str(int(r)) if r == int(r) else repr(r)
