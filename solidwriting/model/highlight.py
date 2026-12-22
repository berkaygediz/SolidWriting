# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
Treat both dicts as IMMUTABLE module constants (never mutate after import).
"""

from __future__ import annotations

from typing import Final

__all__ = ["HIGHLIGHT_HEX", "HIGHLIGHT_NAME"]

HIGHLIGHT_HEX: Final[dict[str, str]] = {
    "yellow": "#ffff00",
    "green": "#00ff00",
    "cyan": "#00ffff",
    "magenta": "#ff00ff",
    "blue": "#0000ff",
    "red": "#ff0000",
    "darkBlue": "#000080",
    "darkCyan": "#008080",
    "darkGreen": "#008000",
    "darkMagenta": "#800080",
    "darkRed": "#800000",
    "darkYellow": "#808000",
    "darkGray": "#808080",
    "lightGray": "#c0c0c0",
    "black": "#000000",
    "white": "#ffffff",
}

HIGHLIGHT_NAME: Final[dict[str, str]] = {
    hex_value: name for name, hex_value in HIGHLIGHT_HEX.items()
}
