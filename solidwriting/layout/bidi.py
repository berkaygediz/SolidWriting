# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bidirectional text support (UAX#9) for the layout engine."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Final, Literal

from unified_libs.textprep.bidi import compute_segment_levels

__all__ = [
    "base_level_for",
    "effective_align",
    "has_rtl_chars",
    "levels_for",
    "visual_order",
]

_RTL_CHAR: tuple[tuple[int, int], ...] = (
    (0x0590, 0x08FF),
    (0xFB1D, 0xFDFF),
    (0xFE70, 0xFEFF),
)
# Union class over the SAME range table: a C-speed full-text scan instead of
# the per-char x per-range Python loop (measured on schema sample: 20,926 paragraph
# texts, equality 0 mismatches, 25x faster, 0.206s -> 0.007s per mount).
_RTL_RE: Final = re.compile(
    "["
    + "".join(
        f"\\u{lo:04X}\\u{hi:04X}" if lo == hi else f"\\u{lo:04X}-\\u{hi:04X}"
        for lo, hi in _RTL_CHAR
    )
    + "]"
)


def base_level_for(direction: Literal["ltr", "rtl"] | None) -> Literal[0, 1]:
    """
    The bidi base embedding level for a paragraph: 1 (RTL) for
    ``direction == "rtl"``, else 0 (LTR). OOXML's w:bidi forces the base
    regardless of content.
    """
    return 1 if direction == "rtl" else 0


def has_rtl_chars(text: str) -> bool:
    """True when the text contains a right-to-left character that needs reordering."""
    return _RTL_RE.search(text) is not None


def levels_for(text: str, base_level: Literal[0, 1]) -> tuple[int, ...] | None:
    n = len(text)
    if n == 0:
        return None
    # segStarts = every code unit, so the returned array is per-code-unit.
    seg_starts = tuple(range(n))
    levels = compute_segment_levels(text, seg_starts, base_level)
    if levels is None:
        return None
    return tuple(levels)


def visual_order(levels: Sequence[int]) -> tuple[int, ...]:
    """
    UAX#9 rule L2: given the embedding level of each item in LOGICAL order,
    return the indices in VISUAL (left-to-right) order. Reverses each
    contiguous run of level >= L, from the highest level down to the lowest
    odd level.
    """
    n = len(levels)
    order = list(range(n))
    if n <= 1:
        return tuple(order)
    lev = list(levels)
    max_level = 0
    min_odd = float("inf")
    for lvl in levels:
        if lvl > max_level:
            max_level = lvl
        if lvl & 1 and lvl < min_odd:
            min_odd = lvl
    if min_odd == float("inf"):
        return tuple(order)  # all even → no reorder
    level = max_level
    while level >= min_odd:
        i = 0
        while i < n:
            if lev[i] >= level:
                j = i
                while j < n and lev[j] >= level:
                    j += 1
                order[i:j] = reversed(order[i:j])
                lev[i:j] = reversed(lev[i:j])
                i = j
            else:
                i += 1
        level -= 1
    return tuple(order)


def effective_align(
    align: Literal["left", "center", "right", "justify"],
    direction: Literal["ltr", "rtl"] | None,
) -> Literal["left", "center", "right", "justify"]:
    """
    Map a paragraph's stored alignment onto a PHYSICAL alignment given its
    base direction. In an RTL paragraph the "start" edge is the right, so
    ``left``/``right`` are interpreted as start/end and swap; center/justify
    are unchanged. This makes an RTL paragraph right-aligned by default
    (matching OOXML's w:bidi behaviour).
    """
    if direction != "rtl":
        return align
    if align == "left":
        return "right"
    if align == "right":
        return "left"
    return align
