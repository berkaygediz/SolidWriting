# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Unit conversions used by the document model."""


from __future__ import annotations

from typing import Final

__all__ = [
    "PX_PER_INCH",
    "PT_PER_INCH",
    "px_to_pt",
    "pt_to_px",
]

PX_PER_INCH: Final[int] = 96
PT_PER_INCH: Final[int] = 72


def px_to_pt(px: float) -> float:
    return (px * PT_PER_INCH) / PX_PER_INCH


def pt_to_px(pt: float) -> float:
    return (pt * PX_PER_INCH) / PT_PER_INCH
