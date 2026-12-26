# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map numbering IR records onto model list definitions and levels."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from unified_libs.ooxml.symbol_fonts import decode_symbol_codepoint, is_symbol_font

from solidwriting.formats.docx._model_mapping.style_mapping import map_char_patch
from solidwriting.formats.docx.types import IRListDefinition, IRListLevel
from solidwriting.formats.docx.units import round2, round4, twips_to_px
from solidwriting.model.lists import ListDefinition, ListLevel, ListNumberFormat

# ---------------------------------------------------------------------------
# Lists (numbering.xml IR → model ListDefinition)


NUM_FORMAT_MAP: Final[dict[str, ListNumberFormat]] = {
    "decimal": "decimal",
    "decimalZero": "decimal",
    "lowerLetter": "lowerLetter",
    "upperLetter": "upperLetter",
    "lowerRoman": "lowerRoman",
    "upperRoman": "upperRoman",
    "bullet": "bullet",
}


def bullet_glyph(glyph: str, font_family: str | None = None) -> str:
    if len(glyph) != 1:
        return glyph  # already a real char, or multi-char marker
    code = ord(glyph)
    if code == 0xF0B7:  # Symbol (filled round bullet)
        return "\u2022"  # •
    if code == 0x00B7:  # middle dot
        return "\u2022"
    if code == 0xF0A7:  # Wingdings (filled square)
        return "\u25AA"  # ▪
    if code == 0x00A7:
        return "\u25AA"
    if code == 0xF06F:  # Wingdings (open square)
        return "\u25AB"  # ▫
    if code == 0xF0D8:  # Wingdings (arrowhead)
        return "\u2023"  # ‣
    if code == 0xF0FC:  # Wingdings (check)
        return "\u2714"  # ✔
    if font_family and is_symbol_font(font_family):
        mapped = decode_symbol_codepoint(font_family, code)
        if mapped is not None:
            return mapped
    if 0xF020 <= code <= 0xF0FF:
        for fallback_font in ("Wingdings", "Symbol", "Webdings"):
            mapped = decode_symbol_codepoint(fallback_font, code)
            if mapped is not None:
                return mapped
    return glyph


def build_list_definition(ir: IRListDefinition) -> ListDefinition:
    levels = tuple(
        build_list_level(ir.levels[i] if i < len(ir.levels) else None, i) for i in range(9)
    )
    return ListDefinition(
        id=ir.id,
        levels=levels,
        style_link=ir.style_link,
        num_style_link=ir.num_style_link,
        counter_group=ir.counter_group,
        base_levels=(
            tuple(build_list_level(ir.base_levels[i] if i < len(ir.base_levels) else None, i)
                  for i in range(9))
            if ir.base_levels is not None else None
        ),
        start_overrides=ir.start_overrides,
    )


def build_list_level(ir: IRListLevel | None, i: int) -> ListLevel:
    if ir is None:
        # Hole in the definition - synthesize a sane decimal level so the engine's
        # levels[level] lookup always finds an entry.
        return ListLevel(
            format="decimal",
            text=f"%{i + 1}.",
            indent_left_px=24 + i * 24,
            hanging_px=18,
            start=1,
        )
    mapped = NUM_FORMAT_MAP.get(ir.format)
    format_: ListNumberFormat = (
        mapped if mapped is not None else ("bullet" if ir.format == "none" else "decimal")
    )
    # A level that carries no w:ind contributes no indent of its own: OOXML falls
    # back to the paragraph's own indent and to nothing else, so inventing a
    # per-level step here pushed every heading 24-96px deeper than OOXML draws it.
    # With both of these at zero the number simply occupies the text area and
    # the engine's marker-overhang rule pushes the first line clear of it.
    indent_left = (
        round2(twips_to_px(ir.indent_left_twips))
        if ir.indent_left_twips is not None
        else 0.0
    )
    hanging = round2(twips_to_px(ir.hanging_twips)) if ir.hanging_twips is not None else 0.0
    kw: dict[str, Any] = {
        "format": format_,
        "text": "" if format_ == "bullet" else ir.lvl_text,
        "indent_left_px": indent_left,
        "hanging_px": hanging,
        "start": ir.start,
    }
    if ir.suffix in ("tab", "space", "nothing"):
        kw["suffix"] = ir.suffix
    if ir.restart is not None:
        kw["restart_after_level"] = ir.restart
    if ir.is_legal:
        kw["legal_view"] = True
    if ir.jc is not None:
        kw["jc"] = ir.jc
    if format_ == "bullet":
        marker_font = None
        if ir.marker_run_props:
            marker_font = (
                ir.marker_run_props.font_ascii
                or ir.marker_run_props.font_h_ansi
                or ir.marker_run_props.font_cs
            )
        kw["bullet_char"] = (
            "" if ir.format == "none" else bullet_glyph(ir.lvl_text, font_family=marker_font)
        )
    if ir.marker_run_props:
        marker = map_char_patch(ir.marker_run_props)
        if marker:
            kw["marker_style"] = marker
    return ListLevel(**kw)


def column_fractions(widths_twips: Sequence[float] | None, width: int) -> tuple[float, ...]:
    if (
        widths_twips is not None
        and len(widths_twips) == width
        and sum(widths_twips) > 0
    ):
        total = sum(widths_twips)
        fractions = [round4(w / total) for w in widths_twips]
    else:
        fractions = [round4(1 / width) for _ in range(width)]
    fractions[-1] = round4(1 - sum(fractions[:-1]))
    return tuple(fractions)
