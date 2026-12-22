# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Resolve table style definitions into concrete cell formatting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from solidwriting.model.document import CellBorder, CellBorders

__all__ = ["TableStylePreset", "builtin_table_styles"]


@dataclass(frozen=True, slots=True)
class TableStylePreset:

    # Bold the first row and apply headerChar/headerShading to it.
    header_row: bool | None = None
    # Char formatting for the header row's runs (overrides the default bold) -
    # Partial<CharStyle> delta; copy-on-construct, then immutable.
    header_char: dict[str, Any] | None = None
    header_shading: str | None = None
    # Per-edge borders applied to every cell that doesn't set its own.
    borders: CellBorders | None = None
    # Background fill for every cell that doesn't set its own.
    shading: str | None = None
    # Zebra striping: fill for alternating rows that don't set their own shading.
    stripe_shading: str | None = None

    def __post_init__(self) -> None:
        if self.header_char is not None:
            object.__setattr__(self, "header_char", dict(self.header_char))


GRID_EDGE = CellBorder(color="#d0d4d9", width_px=1)
GRID_BORDERS = CellBorders(
    top=GRID_EDGE, right=GRID_EDGE, bottom=GRID_EDGE, left=GRID_EDGE
)


def builtin_table_styles() -> dict[str, TableStylePreset]:
    return {
        "plain": TableStylePreset(),
        "grid": TableStylePreset(borders=GRID_BORDERS),
        "headerBand": TableStylePreset(
            header_row=True,
            header_shading="#1a73e8",
            header_char={"color": "#ffffff", "bold": True},
            borders=GRID_BORDERS,
        ),
        "striped": TableStylePreset(
            header_row=True,
            header_shading="#e8f0fe",
            header_char={"bold": True},
            stripe_shading="#f6f9fe",
        ),
    }
