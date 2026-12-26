# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
Markers are PAINT-ONLY: they live in the hanging indent and never affect line
breaking (matching OOXML's overlap behavior for very long markers).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from solidwriting.model.versioned_dict import VersionedDict

__all__ = [
    "ListNumberFormat",
    "ListLevel",
    "ListDefinition",
    "DEFAULT_BULLET_LIST_ID",
    "DEFAULT_NUMBER_LIST_ID",
    "DEFAULT_MULTILEVEL_LIST_ID",
    "format_list_number",
    "marker_text",
    "default_list_definition",
    "bullet_list_definition",
    "number_list_definition",
    "multilevel_list_definition",
]

ListNumberFormat = Literal[
    "bullet", "decimal", "lowerLetter", "upperLetter", "lowerRoman", "upperRoman"
]


@dataclass(frozen=True, slots=True)
class ListLevel:

    format: ListNumberFormat
    # Marker pattern; %N is the counter of level N-1 formatted per THAT level
    # (OOXML §17.9.11). E.g. "%1." or "%1.%2.%3". Ignored for bullets.
    text: str
    # Text indent for paragraphs at this level (added to ParaStyle.indent_left_px).
    indent_left_px: float
    # Marker hangs this far left of the text origin.
    hanging_px: float
    start: int
    bullet_char: str | None = None
    # Partial<CharStyle> delta - copy-on-construct; treat as immutable.
    marker_style: dict[str, Any] | None = None
    # w:lvlRestart w:val - this level restarts counting after level N.
    restart_after_level: int | None = None
    # w:isLgl - OOXML's "legal view": show decimal at this level even when numFmt
    # is something else (the rest of the level's format still applies).
    legal_view: bool = False
    # w:lvlJc w:val - marker justification ("start" / "center" / "end").
    jc: str | None = None
    # None retains the editor's own list behavior; imported OOXML levels
    # explicitly record the default tab when w:suff is absent.
    suffix: Literal["tab", "space", "nothing"] | None = None

    def __post_init__(self) -> None:
        if self.marker_style is not None:
            object.__setattr__(self, "marker_style", VersionedDict(self.marker_style))


@dataclass(frozen=True, slots=True)
class ListDefinition:

    id: str
    # Up to 9 (levels 0..8).
    levels: tuple[ListLevel, ...]
    # w:numbering/w:abstractNum/w:styleLink w:val - the paragraph style this
    # abstract numbering definition belongs to, verbatim. Kept as a raw style
    # id so the link survives an open/save cycle; None when the source had
    # none. Round-trip-only (no semantics).
    style_link: str | None = None
    # w:numbering/w:abstractNum/w:numStyleLink w:val - same treatment for the
    # numbering-style reference.
    num_style_link: str | None = None
    # Imported numbering instances can share one abstract definition.
    counter_group: str | None = None
    base_levels: tuple[ListLevel, ...] | None = None
    start_overrides: tuple[tuple[int, int], ...] = ()


_ROMAN: Final[tuple[tuple[int, str], ...]] = (
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
)

_MARKER_RE = re.compile(r"%(\d)")


def _to_roman(n: int) -> str:
    out = ""
    value = max(1, n)
    for unit, symbol in _ROMAN:
        while value >= unit:
            out += symbol
            value -= unit
    return out


def _to_letter(n: int) -> str:
    out = ""
    value = max(1, n)
    while value > 0:
        value -= 1
        out = chr(97 + (value % 26)) + out
        value //= 26
    return out


def format_list_number(n: int, format: ListNumberFormat) -> str:
    if format == "decimal":
        return str(n)
    if format == "lowerLetter":
        return _to_letter(n)
    if format == "upperLetter":
        return _to_letter(n).upper()
    if format == "lowerRoman":
        return _to_roman(n)
    if format == "upperRoman":
        return _to_roman(n).upper()
    return ""  # bullet


def marker_text(defn: ListDefinition, level: int, counters: Sequence[int]) -> str:
    if not defn.levels:
        return ""
    index = min(level, len(defn.levels) - 1)
    if index < 0:
        return ""
    lvl = defn.levels[index]
    if lvl.format == "bullet":
        return lvl.bullet_char if lvl.bullet_char is not None else _DEFAULT_BULLET

    def _replace(match: re.Match[str]) -> str:
        k = int(match.group(1)) - 1
        ref_index = min(k, len(defn.levels) - 1)
        ref_level = defn.levels[ref_index] if ref_index >= 0 else None
        if 0 <= k < len(counters):
            value = counters[k]
        elif ref_level is not None:
            value = ref_level.start
        else:
            value = 1
        return format_list_number(value, ref_level.format if ref_level else "decimal")

    return _MARKER_RE.sub(_replace, lvl.text)


# ---------------------------------------------------------------------------
# Default definitions (what the toolbar buttons create)

DEFAULT_BULLET_LIST_ID: Final = "bullets"
DEFAULT_NUMBER_LIST_ID: Final = "numbers"
DEFAULT_MULTILEVEL_LIST_ID: Final = "multilevel"

# OOXML abstractNum holds up to 9 levels (0..8).
_LIST_LEVELS: Final = 9
# Per-level text indent + step (px): level i sits at LIST_INDENT_STEP_PX*(i+1).
_LIST_INDENT_STEP_PX: Final = 24.0
# How far the marker hangs left of the text origin, per list kind.
_BULLET_HANGING_PX: Final = 18.0
_NUMBER_HANGING_PX: Final = 22.0

_DEFAULT_BULLET: Final = "•"
_BULLETS: Final = ("•", "◦", "▪")
_NUMBER_FORMATS: Final[tuple[ListNumberFormat, ...]] = ("decimal", "lowerLetter", "lowerRoman")


def _level_indent_px(i: int) -> float:
    return _LIST_INDENT_STEP_PX * (i + 1)


def default_list_definition(kind: Literal["bullet", "decimal"]) -> ListDefinition:
    levels: list[ListLevel] = []
    for i in range(_LIST_LEVELS):
        if kind == "bullet":
            levels.append(
                ListLevel(
                    format="bullet",
                    text="",
                    bullet_char=_BULLETS[i % len(_BULLETS)],
                    indent_left_px=_level_indent_px(i),
                    hanging_px=_BULLET_HANGING_PX,
                    start=1,
                )
            )
        else:
            levels.append(
                ListLevel(
                    format=_NUMBER_FORMATS[i % len(_NUMBER_FORMATS)],
                    text=f"%{i + 1}.",
                    indent_left_px=_level_indent_px(i),
                    hanging_px=_NUMBER_HANGING_PX,
                    start=1,
                )
            )
    list_id = DEFAULT_BULLET_LIST_ID if kind == "bullet" else DEFAULT_NUMBER_LIST_ID
    return ListDefinition(id=list_id, levels=tuple(levels))


def bullet_list_definition(id: str, char: str) -> ListDefinition:
    levels = tuple(
        ListLevel(
            format="bullet",
            text="",
            bullet_char=char,
            indent_left_px=_level_indent_px(i),
            hanging_px=_BULLET_HANGING_PX,
            start=1,
        )
        for i in range(_LIST_LEVELS)
    )
    return ListDefinition(id=id, levels=levels)


def number_list_definition(id: str, format: ListNumberFormat, suffix: str) -> ListDefinition:
    levels = tuple(
        ListLevel(
            format=format,
            text=f"%{i + 1}{suffix}",
            indent_left_px=_level_indent_px(i),
            hanging_px=_NUMBER_HANGING_PX,
            start=1,
        )
        for i in range(_LIST_LEVELS)
    )
    return ListDefinition(id=id, levels=levels)


def multilevel_list_definition() -> ListDefinition:
    levels: list[ListLevel] = []
    for i in range(_LIST_LEVELS):
        text = ".".join(f"%{k + 1}" for k in range(i + 1)) + "."
        levels.append(
            ListLevel(
                format="decimal",
                text=text,  # "%1.", "%1.%2.", "%1.%2.%3.", …
                indent_left_px=_level_indent_px(i),
                hanging_px=_LIST_INDENT_STEP_PX + i * 8,  # compound markers widen
                start=1,
            )
        )
    return ListDefinition(id=DEFAULT_MULTILEVEL_LIST_ID, levels=tuple(levels))
