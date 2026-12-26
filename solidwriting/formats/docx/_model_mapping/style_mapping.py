# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map IR run and paragraph properties onto model character and paragraph styles."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final, Literal, cast

from solidwriting.formats.docx._model_mapping.defaults import (
    _DEFAULT_CHAR_FIELDS,
    _DEFAULT_PARA_FIELDS,
)
from solidwriting.formats.docx.borders import para_borders_from_ir, run_border_from_ir
from solidwriting.formats.docx.types import IRParaProps, IRRunProps
from solidwriting.formats.docx.units import half_points_to_px, round2, twips_to_px
from solidwriting.model.document import (
    AUTO_PARA_SPACING_PX,
    CharStyle,
    CombineBrackets,
    EastAsianLayout,
    ParaStyle,
    RunLang,
    SymbolGlyph,
    TabStop,
    UnderlineStyle,
)
from solidwriting.model.highlight import HIGHLIGHT_HEX
from solidwriting.model.missing import MISSING

# Intentionally NOT the inverse of the exporter's TAB_VAL/TAB_LEADER - do not merge.
TAB_ALIGN: Final[dict[str, str]] = {
    "left": "left",
    "start": "left",
    "num": "left",
    "center": "center",
    "right": "right",
    "end": "right",
    "decimal": "decimal",
}
TAB_LEADER: Final[dict[str, str]] = {
    "dot": "dot",
    "middleDot": "dot",
    "hyphen": "dash",
    "underscore": "underscore",
}


def map_tab_stops(raw: Sequence[Any]) -> tuple[TabStop, ...]:
    stops: list[TabStop] = []
    for t in raw:
        # An explicit clear is a position-only "remove" marker.
        if t.val == "clear":
            stops.append(TabStop(pos_px=round2(twips_to_px(t.pos_twips)), cleared=True))
            continue
        kw: dict[str, Any] = {"pos_px": round2(twips_to_px(t.pos_twips))}
        align = TAB_ALIGN.get(t.val) if t.val else None
        if align and align != "left":
            kw["align"] = cast(Literal["left", "center", "right", "decimal"], align)
        leader = TAB_LEADER.get(t.leader) if t.leader else None
        if leader:
            kw["leader"] = cast(Literal["none", "dot", "dash", "underscore"], leader)
        stops.append(TabStop(**kw))
    stops.sort(key=lambda s: s.pos_px)
    return tuple(stops)


# ---------------------------------------------------------------------------
# Style mapping (pure)


def apply_run_props(style: dict[str, Any], props: IRRunProps) -> None:
    """
    Writes the CONCRETE model fields of a partial ``CharStyle`` dict; the full
    mapper layers it on top of :data:`_DEFAULT_CHAR_FIELDS`, the patch mapper
    starts from ``{}``.
    """
    # The format revision is already a serialized subtree - no conversion.
    if props.run_change_xml is not None:
        style["run_change_xml"] = props.run_change_xml
    # ascii is the Latin slot the model lays out; hAnsi is its high-ANSI twin (used
    # when ascii is absent). cs/eastAsia are preserved for round-trip only, and only
    # when they name a DISTINCT face: OOXML writes w:cs (and often w:eastAsia) equal to
    # w:ascii for plain Latin runs, which carries no extra information.
    latin_font = props.font_ascii if props.font_ascii is not None else props.font_h_ansi
    if props.font_ascii:
        style["font_family"] = f"{props.font_ascii}, serif"
    elif props.font_h_ansi:
        style["font_family"] = f"{props.font_h_ansi}, serif"
    if props.font_cs and props.font_cs != latin_font:
        style["font_family_complex_script"] = f"{props.font_cs}, serif"
    if props.font_east_asia and props.font_east_asia != latin_font:
        style["font_family_east_asia"] = f"{props.font_east_asia}, serif"
    if props.letter_spacing_twips is not None:
        style["letter_spacing_px"] = round2(twips_to_px(props.letter_spacing_twips))
    if props.size_half_points is not None:
        style["font_size_px"] = round2(half_points_to_px(props.size_half_points))
    if props.sz_cs_half_points is not None and (
        props.size_half_points is None
        or props.sz_cs_half_points != props.size_half_points
    ):
        # Keep only a DISTINCT complex-script size; equal-to-Latin is noise.
        style["font_size_cs_px"] = round2(half_points_to_px(props.sz_cs_half_points))
    if props.b_cs is not None:
        style["bold_cs"] = props.b_cs
    if props.i_cs is not None:
        style["italic_cs"] = props.i_cs
    if props.bold is not None:
        style["bold"] = props.bold
    if props.italic is not None:
        style["italic"] = props.italic
    if props.underline is not None:
        style["underline"] = props.underline
    if props.underline:
        us = map_underline_style(props.underline_style) if props.underline_style else None
        if us:
            style["underline_style"] = us
        if props.underline_color and props.underline_color != "auto":
            style["underline_color"] = f"#{props.underline_color.lower()}"
    if props.strikethrough is not None:
        style["strikethrough"] = props.strikethrough
    if props.color and props.color != "auto":
        style["color"] = f"#{props.color.lower()}"
    # Tri-state: None = explicit "No Color" clear of an inherited
    # char-style highlight → marker (omitting highlightColor); name → resolved hex.
    if props.highlight is None:
        style["highlight_cleared"] = True
    elif isinstance(props.highlight, str) and props.highlight:
        hex_value = HIGHLIGHT_HEX.get(props.highlight)
        if hex_value:
            style["highlight_color"] = hex_value
    if props.vert_align == "superscript":
        style["vertical_align"] = "super"
    elif props.vert_align == "subscript":
        style["vertical_align"] = "sub"
    if props.vanish:
        style["hidden"] = True  # preserved, never displayed (see CharStyle.hidden)
    if props.no_proof is not None:
        style["no_proof"] = props.no_proof
    if props.web_hidden is not None:
        style["web_hidden"] = props.web_hidden
    if props.caps is not None:
        style["caps"] = props.caps  # w:caps - all-caps display
    if props.small_caps is not None:
        style["small_caps"] = props.small_caps
    if props.rtl is not None:
        style["rtl"] = props.rtl  # explicit w:rtl="0" clears inherited RTL
    if props.double_strikethrough is not None:
        style["double_strikethrough"] = props.double_strikethrough
    if props.position_half_points is not None:
        style["position_px"] = round2(half_points_to_px(props.position_half_points))
    if props.kerning_half_points is not None:
        style["kerning_min_px"] = round2(half_points_to_px(props.kerning_half_points))
    if props.ligatures is not None:
        style["ligatures"] = props.ligatures
    if props.width_scale_pct is not None:
        style["width_scale_pct"] = props.width_scale_pct
    if props.emphasis_mark:
        em = map_emphasis_mark(props.emphasis_mark)
        if em:
            style["emphasis_mark"] = em
    if props.outline is not None:
        style["outline"] = props.outline
    if props.shadow is not None:
        style["shadow"] = props.shadow
    if props.emboss is not None:
        style["emboss"] = props.emboss
    if props.imprint is not None:
        style["imprint"] = props.imprint
    if props.snap_to_grid is not None:
        style["snap_to_grid"] = props.snap_to_grid
    if props.lang:
        style["lang"] = RunLang(
            val=props.lang.val, east_asia=props.lang.east_asia, bidi=props.lang.bidi
        )
    if props.east_asian_layout is not None:
        # combine_brackets is already validated against the ST enum at decode time.
        style["east_asian_layout"] = EastAsianLayout(
            id=props.east_asian_layout.id,
            combine=props.east_asian_layout.combine,
            combine_brackets=cast(CombineBrackets | None, props.east_asian_layout.combine_brackets),
            vert=props.east_asian_layout.vert,
            vert_compress=props.east_asian_layout.vert_compress,
        )
    if props.run_border:
        border = run_border_from_ir(props.run_border)
        if border:
            style["run_border"] = border
    if props.fit_text_twips is not None and props.fit_text_twips > 0:
        style["fit_text_px"] = round2(twips_to_px(props.fit_text_twips))
    if props.symbol:
        # Symbol glyph (w:sym): keep the marker for round-trip AND set the font so the
        # decoded code point paints in the symbol face (e.g. Wingdings), not body text.
        style["symbol"] = SymbolGlyph(font=props.symbol.font, char=props.symbol.char)
        style["font_family"] = f"{props.symbol.font}, sans-serif"


UNDERLINE_STYLE_MAP: Final[dict[str, UnderlineStyle]] = {
    "double": "double",
    "thick": "thick",
    "dotted": "dotted",
    "dottedHeavy": "dotted",
    "dash": "dash",
    "dashedHeavy": "dash",
    "dashLong": "dash",
    "dashLongHeavy": "dash",
    "dotDash": "dotDash",
    "dashDotHeavy": "dotDash",
    "dotDotDash": "dotDotDash",
    "dashDotDotHeavy": "dotDotDash",
    "wave": "wave",
    "wavyHeavy": "wave",
    "wavyDouble": "wave",
}


def map_underline_style(raw: str) -> UnderlineStyle | None:
    return UNDERLINE_STYLE_MAP.get(raw)


EMPHASIS_MARK_MAP: Final[dict[str, str]] = {
    "dot": "dot",
    "comma": "comma",
    "circle": "circle",
    "underDot": "underDot",
}


def map_emphasis_mark(raw: str) -> str | None:
    return EMPHASIS_MARK_MAP.get(raw)


def apply_para_props(out: dict[str, Any], props: IRParaProps) -> None:
    """
    The full mapper layers defaults + its three extra fields
    (pageBreakBefore/outlineLevel/namedStyle) on top.
    """
    if props.align:
        out["align"] = props.align
    if props.direction:
        out["direction"] = props.direction
    if props.line_height is not None:
        out["line_height"] = round2(props.line_height)
    # "auto" carries a multiplier and clears any fixed rule; exact/atLeast set one.
    if props.line_rule == "exact" or props.line_rule == "atLeast":
        out["line_rule"] = props.line_rule
        if props.line_exact_twips is not None:
            out["line_height_px"] = round2(twips_to_px(props.line_exact_twips))
    if props.space_before_twips is not None:
        out["space_before_px"] = round2(twips_to_px(props.space_before_twips))
    if props.space_after_twips is not None:
        out["space_after_px"] = round2(twips_to_px(props.space_after_twips))
    # Auto-spacing: bake a concrete approximation into the px field
    # (OOXML ignores the explicit value when autospacing is on) and keep the flag
    # for export. A per-context auto value and automatic margin collapsing are not
    # reproduced.
    if props.space_before_auto is not None:
        out["space_before_auto"] = props.space_before_auto
        if props.space_before_auto:
            out["space_before_px"] = AUTO_PARA_SPACING_PX
    if props.space_after_auto is not None:
        out["space_after_auto"] = props.space_after_auto
        if props.space_after_auto:
            out["space_after_px"] = AUTO_PARA_SPACING_PX
    if props.indent_left_twips is not None:
        out["indent_left_px"] = round2(twips_to_px(props.indent_left_twips))
    if props.indent_right_twips is not None:
        out["indent_right_px"] = round2(twips_to_px(props.indent_right_twips))
    if props.indent_first_line_twips is not None:
        out["indent_first_line_px"] = round2(twips_to_px(props.indent_first_line_twips))
    if props.keep_with_next:
        out["keep_with_next"] = True
    if props.keep_lines_together:
        out["keep_lines_together"] = True
    # Keep explicit false (w:contextualSpacing w:val="0") so a paragraph/style can
    # clear an inherited `true` through the cascade.
    if props.contextual_spacing is not None:
        out["contextual_spacing"] = props.contextual_spacing
    if props.tab_stops:
        out["tab_stops"] = map_tab_stops(props.tab_stops)
    pb = para_borders_from_ir(props.borders)
    # Tri-state: real edges → borders; a w:pBdr present with no drawable
    # edge (empty / all-nil) → an explicit clear marker so export re-emits the empty
    # w:pBdr against a bordered named style instead of the style's box returning.
    if pb:
        out["borders"] = pb
    elif props.borders_specified:
        out["borders_cleared"] = True
    # w:shd tri-state: a ``None`` resolved fill is an explicit clear -
    # record the marker and omit `shading` so the export can re-emit
    # ``<w:shd w:val="clear" w:fill="auto"/>`` against a named style that carries a
    # fill. A concrete fill maps to `shading` as before.
    if props.shd is None:
        out["shading_cleared"] = True
    elif props.shd is not MISSING:
        out["shading"] = props.shd
    map_minor_para_props(props, out)


def map_minor_para_props(props: IRParaProps, out: dict[str, Any]) -> None:
    """
    Each is a direct passthrough (no unit conversion).
    """
    # The format revision is already a serialized subtree - no conversion.
    if props.para_change_xml is not None:
        out["para_change_xml"] = props.para_change_xml
    if props.widow_control is not None:
        out["widow_control"] = props.widow_control
    if props.suppress_line_numbers is not None:
        out["suppress_line_numbers"] = props.suppress_line_numbers
    if props.text_alignment is not None:
        out["text_alignment"] = props.text_alignment
    if props.mirror_indents is not None:
        out["mirror_indents"] = props.mirror_indents
    if props.adjust_right_ind is not None:
        out["adjust_right_ind"] = props.adjust_right_ind
    # Unmodeled CJK / hyphenation toggles - round-trip-only, no layout effect.
    if props.snap_to_grid is not None:
        out["snap_to_grid"] = props.snap_to_grid
    if props.suppress_auto_hyphens is not None:
        out["suppress_auto_hyphens"] = props.suppress_auto_hyphens
    if props.kinsoku is not None:
        out["kinsoku"] = props.kinsoku
    if props.overflow_punct is not None:
        out["overflow_punct"] = props.overflow_punct
    if props.word_wrap is not None:
        out["word_wrap"] = props.word_wrap
    if props.top_line_punct is not None:
        out["top_line_punct"] = props.top_line_punct
    if props.auto_space_de is not None:
        out["auto_space_de"] = props.auto_space_de
    if props.auto_space_dn is not None:
        out["auto_space_dn"] = props.auto_space_dn


def map_char_style(
    props: IRRunProps, *, unsized_size_px: float | None = None
) -> CharStyle:
    style = dict(_DEFAULT_CHAR_FIELDS)
    apply_run_props(style, props)
    if unsized_size_px is not None and props.size_half_points is None:
        style["font_size_px"] = unsized_size_px
    return CharStyle(**style)


def _clone_para_style(style: ParaStyle) -> ParaStyle:
    """Fast field-wise copy of a ParaStyle (skips ``__init__`` re-validation).

    ``dataclasses.replace()`` re-runs the generated ``__init__`` with ~40 kwargs
    per call (~26us measured on schema sample); ParaStyle is frozen+slots with NO
    ``__post_init__``, so a slot walk yields an identical instance for a
    fraction of the cost.
    """
    out = object.__new__(ParaStyle)
    set_ = object.__setattr__
    get_ = getattr
    for name in ParaStyle.__slots__:
        set_(out, name, get_(style, name))
    return out


def map_para_style(props: IRParaProps) -> ParaStyle:
    style = dict(_DEFAULT_PARA_FIELDS)
    apply_para_props(style, props)
    if props.page_break_before:
        style["page_break_before"] = True
    if props.outline_level is not None:
        style["outline_level"] = props.outline_level
    if props.style_id:
        style["named_style"] = props.style_id
    return ParaStyle(**style)


def map_char_patch(props: IRRunProps) -> dict[str, Any]:
    out: dict[str, Any] = {}
    apply_run_props(out, props)
    return out


def map_para_patch(props: IRParaProps) -> dict[str, Any]:
    out: dict[str, Any] = {}
    apply_para_props(out, props)
    return out
