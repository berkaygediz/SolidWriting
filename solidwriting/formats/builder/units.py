# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The document model is px @96dpi everywhere (matching the import pipeline's twips→px
conversion), so authors thinking in physical units convert at the API boundary and the model
stays uniform."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

__all__ = [
    "PAGE_SIZES",
    "PageSize",
    "PageSizeName",
    "cm",
    "inches",
    "pt",
    "twips",
]


@dataclass(frozen=True, slots=True)
class PageSize:

    page_width_px: float
    page_height_px: float


PageSizeName = Literal["Letter", "Legal", "A4", "A3", "Tabloid"]


def inches(n: float) -> float:
    return n * 96


def cm(n: float) -> float:
    return (n * 96) / 2.54


def pt(n: float) -> float:
    return (n * 96) / 72


def twips(n: float) -> float:
    return n / 15


PAGE_SIZES: Final[dict[str, PageSize]] = {
    "Letter": PageSize(page_width_px=816, page_height_px=1056),
    "Legal": PageSize(page_width_px=816, page_height_px=1344),
    "A4": PageSize(page_width_px=794, page_height_px=1123),
    "A3": PageSize(page_width_px=1123, page_height_px=1587),
    "Tabloid": PageSize(page_width_px=1056, page_height_px=1632),
}
