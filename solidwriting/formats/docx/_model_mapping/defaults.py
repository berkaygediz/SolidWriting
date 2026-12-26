# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Default document styles and shared constants for the DOCX model mapping."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import fields
from typing import Any, Final

from solidwriting.formats.docx.types import IRPreferredWidthAbs, IRPreferredWidthPct
from solidwriting.formats.docx.units import TwipsBox, margin_twips_to_px, round2, twips_to_px
from solidwriting.model.document import (
    CharStyle,
    PageMargins,
    ParaStyle,
    SectionProps,
    TablePreferredWidth,
)

PAGE_BORDER_STYLES: Final[frozenset[str]] = frozenset(
    {"single", "double", "dashed", "dotted", "thick", "none"}
)

def _preferred_width(
    w: IRPreferredWidthAbs | IRPreferredWidthPct | None,
) -> TablePreferredWidth | None:
    if w is None:
        return None
    if isinstance(w, IRPreferredWidthAbs):
        return TablePreferredWidth(type="px", value=round2(twips_to_px(w.twips)))
    # 0..1 fraction in IR (w:w is fiftieths of a percent on the source);
    # TablePreferredWidth wants 0..100 percent.
    return TablePreferredWidth(type="pct", value=round2(w.frac * 100))


# Fallbacks for properties NOTHING specifies (no docDefaults, no style, no
# direct formatting). These mirror what OOXML itself renders for a bare
# document - single line spacing, no space after, Times New Roman 12pt -
# NOT the editor's native defaults: an imported page must look like it did
# in OOXML, even where the file is silent.
DEFAULT_CHAR: Final[CharStyle] = CharStyle(
    font_family="Times New Roman, serif",
    font_size_px=16.0,  # 12pt
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)

# Size used when a document DOES carry style definitions but no w:sz
# resolves anywhere in the cascade (docDefaults -> basedOn chain ->
# character style -> direct run props): OOXML renders 10pt there, not the
# 12pt above. w:szCs does not apply to Latin runs. Measured via reference engine on
# the corpus files whose styles carry only w:szCs or nothing at all (cs02,
# os, schema sample), every body run reports Font.Size 10 while our import fell
# through to 12pt and laid out 20% too much text per page. 13.33 is
# round2(half_points_to_px(20)), so it lands exactly where an explicit
# w:sz="20" would. A document with no style definitions at all keeps
# DEFAULT_CHAR: measured the same way on a stripped styles.xml, OOXML falls
# back to its own template default (Aptos 12pt) there, not to 10pt.
WORD_UNSPECIFIED_SIZE_PX: Final[float] = 13.33  # 10pt
DEFAULT_PARA: Final[ParaStyle] = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)

_DEFAULT_CHAR_FIELDS: Final[dict[str, Any]] = {
    f.name: getattr(DEFAULT_CHAR, f.name) for f in fields(DEFAULT_CHAR)
}
_DEFAULT_PARA_FIELDS: Final[dict[str, Any]] = {
    f.name: getattr(DEFAULT_PARA, f.name) for f in fields(DEFAULT_PARA)
}

# OOXML's default cell margins (TableNormal): 0 top/bottom, 108 twips (~7.2px)
# left/right. The base each table's w:tblCellMar and each cell's w:tcMar
# override per side. Vertical is intentionally 0 - a single-line row is only as
# tall as its line, which is why a symmetric pad makes OOXML tables too tall.
WORD_CELL_MARGIN_TWIPS: Final[dict[str, float]] = {
    "top": 0.0,
    "right": 108.0,
    "bottom": 0.0,
    "left": 108.0,
}

# US Letter at 96dpi, 1in margins - matches sampleDoc.
DEFAULT_SECTION: Final[SectionProps] = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def _page_margins(margin_twips: TwipsBox) -> PageMargins:
    """``CellMargin`` fields; Python is nominal, so the declared model type is built
    here instead of leaking the IR ``TwipsBox`` into the model."""
    m = margin_twips_to_px(margin_twips)
    return PageMargins(top=m.top, right=m.right, bottom=m.bottom, left=m.left)

KNOWN_PRESETS: Final[frozenset[str]] = frozenset(
    {
        "rect",
        "roundRect",
        "ellipse",
        "triangle",
        "diamond",
        "rightArrow",
        "leftArrow",
        "line",
        "pentagon",
        "hexagon",
        "star5",
        "parallelogram",
        "trapezoid",
        "upArrow",
        "downArrow",
    }
)
KNOWN_DASHES: Final[frozenset[str]] = frozenset({"solid", "dash", "dot", "dashDot", "lgDash"})

CHECKBOX_CHECKED_GLYPH: Final[str] = "\u2612"  # ☒
CHECKBOX_UNCHECKED_GLYPH: Final[str] = "\u2610"  # ☐
MATH_INLINE_GLYPH: Final[str] = "\uFFFC"  # �

LinkResolver = Callable[[str], str | None]


def _no_links(_rel_id: str) -> str | None:
    return None


NO_LINKS: Final[LinkResolver] = _no_links
