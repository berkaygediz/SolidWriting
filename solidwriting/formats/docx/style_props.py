# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Partial ``w:rPr``/``w:pPr`` emitters for style-gallery patches
(``NamedStyle.char``/``.para``) and list-marker run props. Only DEFINED fields are written -
the importer reads each ``w:*`` element into a patch field, so absent elements stay absent."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from unified_libs.xml.write import el

from solidwriting.formats.docx.fallback_fonts import run_level_fallback_families
from solidwriting.formats.docx.mappings import (
    HIGHLIGHT_NAME,
    JC,
    TAB_LEADER,
    TAB_VAL,
    BorderEdgeSpec,
    border_edge_xml,
    hex_color,
)
from solidwriting.formats.docx.schema_order import PPR_ORDER, RPR_ORDER, order_children
from solidwriting.formats.export_units import (
    multiplier_to_line,
    px_to_half_points,
    px_to_points,
    px_to_twips,
)
from solidwriting.model.document import CharStyle, ParaBorders, ParaStyle, TabStop

__all__ = [
    "cond_borders_xml",
    "para_borders_xml",
    "para_core_xml",
    "partial_p_pr_xml",
    "partial_r_pr_xml",
    "r_fonts_xml",
    "run_border_xml",
    "run_effects_xml",
    "run_props_xml",
    "shd_clear_xml",
    "shd_fill_xml",
    "table_style_xml",
    "tab_xml",
    "tbl_style_pr_xml",
    "underline_attrs",
]

CharPatch = CharStyle | Mapping[str, object]
CharPartial = CharStyle | Mapping[str, object]
ParaPartial = ParaStyle | Mapping[str, object]


def _g(obj: object, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def underline_attrs(c: CharPatch) -> dict[str, str]:
    """
    ``w:u`` attributes for a run: the line style (``w:val``) + optional color.
    underline off ⇒ ``w:val="none"``. Used by both the importer and the painter.
    """
    if not _g(c, "underline"):
        return {"w:val": "none"}
    attrs = {"w:val": _g(c, "underline_style") or "single"}
    underline_color = _g(c, "underline_color")
    if underline_color:
        attrs["w:color"] = hex_color(str(underline_color))
    return attrs


def run_border_xml(b: BorderEdgeSpec) -> str:
    return border_edge_xml("bdr", b)


def run_effects_xml(s: CharPartial) -> list[str]:
    """
    Minor run typography & effects (OOXML ``w:rPr`` extras) common to the full
    and partial rPr serializers: double strike, the boolean text effects,
    character width scaling, kerning, baseline position, run border, fitText and
    emphasis marks. Only DEFINED/truthy fields are emitted, so a run without
    them serializes exactly as before (no drift).
    """
    out: list[str] = []
    # Emit explicit on/off (w:val="1"/"0") whenever DEFINED - so a style patch's
    # `false` can clear an inherited w:rStyle value, mirroring w:b/w:i/w:strike.
    # Concrete runs leave these unset unless set, so output stays drift-free.
    for ooxml_tag, snake in (
        ("w:dstrike", "double_strikethrough"),
        ("w:outline", "outline"),
        ("w:shadow", "shadow"),
        ("w:emboss", "emboss"),
        ("w:imprint", "imprint"),
        ("w:noProof", "no_proof"),
        ("w:snapToGrid", "snap_to_grid"),
        ("w:webHidden", "web_hidden"),
    ):
        v = _g(s, snake)
        if v is not None:
            out.append(el(ooxml_tag, {"w:val": "1" if v else "0"}))
    # w:lang - emit whichever proofing-language attrs are set. Shared by
    # concrete runs and style/docDefaults rPr patches, so a run's/style's language
    # round-trips. Absent when the lang object has no attributes.
    lang = _g(s, "lang")
    if lang is not None:
        lang_attrs: dict[str, str] = {}
        if _g(lang, "val"):
            lang_attrs["w:val"] = str(_g(lang, "val"))
        if _g(lang, "east_asia"):
            lang_attrs["w:eastAsia"] = str(_g(lang, "east_asia"))
        if _g(lang, "bidi"):
            lang_attrs["w:bidi"] = str(_g(lang, "bidi"))
        if len(lang_attrs) > 0:
            out.append(el("w:lang", lang_attrs))
    # w:eastAsianLayout - East-Asian run typography (warichu / tate-chu-yoko).
    # Emit whichever attrs are set; absent when the object has none.
    eal = _g(s, "east_asian_layout")
    if eal is not None:
        eal_attrs: dict[str, str] = {}
        eal_id = _g(eal, "id")
        if eal_id is not None:
            eal_attrs["w:id"] = str(eal_id)
        eal_combine = _g(eal, "combine")
        if eal_combine is not None:
            eal_attrs["w:combine"] = "1" if eal_combine else "0"
        eal_brackets = _g(eal, "combine_brackets")
        if eal_brackets is not None:
            eal_attrs["w:combineBrackets"] = str(eal_brackets)
        eal_vert = _g(eal, "vert")
        if eal_vert is not None:
            eal_attrs["w:vert"] = "1" if eal_vert else "0"
        eal_vert_compress = _g(eal, "vert_compress")
        if eal_vert_compress is not None:
            eal_attrs["w:vertCompress"] = "1" if eal_vert_compress else "0"
        if len(eal_attrs) > 0:
            out.append(el("w:eastAsianLayout", eal_attrs))
    if _g(s, "width_scale_pct") is not None:
        out.append(el("w:w", {"w:val": _g(s, "width_scale_pct")}))
    if _g(s, "kerning_min_px") is not None:
        out.append(el("w:kern", {"w:val": px_to_half_points(_g(s, "kerning_min_px"))}))
    if _g(s, "ligatures") is not None:
        out.append(el("w14:ligatures", {"w14:val": str(_g(s, "ligatures"))}))
    if _g(s, "position_px") is not None:
        out.append(el("w:position", {"w:val": px_to_half_points(_g(s, "position_px"))}))
    run_border = _g(s, "run_border")
    if run_border:
        out.append(run_border_xml(run_border))
    if _g(s, "fit_text_px") is not None:
        out.append(el("w:fitText", {"w:val": px_to_twips(_g(s, "fit_text_px"))}))
    if _g(s, "emphasis_mark"):
        out.append(el("w:em", {"w:val": _g(s, "emphasis_mark")}))
    return out


# Full rPr serializer: every toggle written explicitly (on/off) so a run's
# direct formatting fully overrides any inherited paragraph/named style on
# re-import. Shared by the main exporter (document_xml) and the headless TOC
# generator so they can't drift.
def _first_family(stack: str | None) -> str:
    if not stack:
        return ""
    return stack.split(",")[0].strip()


def r_fonts_xml(
    font_family: str | None,
    complex_script: str | None = None,
    east_asia: str | None = None,
    *,
    default_cs_to_latin: bool = True,
) -> str:
    """
    A ``w:rFonts`` element covering the Latin (ascii/hAnsi), complex-script (cs)
    and East-Asian (eastAsia) slots, or ``""`` when no slot is set. cs defaults
    to the Latin family for concrete runs; partial style patches must leave it
    absent so the slot can inherit independently.
    """
    latin = _first_family(font_family)
    cs = _first_family(complex_script) or (latin if default_cs_to_latin else "")
    ea = _first_family(east_asia)
    if not latin and not cs and not ea:
        return ""
    attrs: dict[str, str] = {}
    if latin:
        attrs["w:ascii"] = latin
        attrs["w:hAnsi"] = latin
    if cs:
        attrs["w:cs"] = cs
    if ea:
        attrs["w:eastAsia"] = ea
    return el("w:rFonts", attrs)


def run_props_xml(s: CharStyle, text: str = "") -> str:
    children: list[str] = []
    # w:rStyle (character-style reference) must be the first child of w:rPr; the
    # concrete props below still override it on re-import (OOXML semantics).
    if s.char_style_id:
        children.append(el("w:rStyle", {"w:val": s.char_style_id}))
    # Axis B (run level): a run that carries Arabic/Hebrew/Hangul/CJK text whose
    # model complex-script / East-Asian slot is EMPTY points those slots at the
    # bundled fallback faces, so OOXML resolves the script with a face the
    # package ships. Model-set slots are never overridden; an empty text keeps
    # the previous behaviour.
    cs_slot = s.font_family_complex_script
    ea_slot = s.font_family_east_asia
    if text and (not cs_slot or not ea_slot):
        guess_cs, guess_ea = run_level_fallback_families(text)
        if not cs_slot:
            cs_slot = guess_cs
        if not ea_slot:
            ea_slot = guess_ea
    r_fonts = r_fonts_xml(s.font_family, cs_slot, ea_slot)
    if r_fonts:
        children.append(r_fonts)
    children.append(el("w:b", {"w:val": "1" if s.bold else "0"}))
    if s.bold_cs is not None:
        children.append(el("w:bCs", {"w:val": "1" if s.bold_cs else "0"}))
    children.append(el("w:i", {"w:val": "1" if s.italic else "0"}))
    if s.italic_cs is not None:
        children.append(el("w:iCs", {"w:val": "1" if s.italic_cs else "0"}))
    # w:caps / w:smallCaps precede w:strike in the CT_RPr schema sequence. Emit an
    # explicit OFF (w:val="0") for a false value so it clears an inherited (rStyle/
    # style-cascade) all-caps/small-caps on re-import; unset fields stay absent.
    if s.caps is not None:
        children.append(el("w:caps", {"w:val": "1" if s.caps else "0"}))
    if s.small_caps is not None:
        children.append(el("w:smallCaps", {"w:val": "1" if s.small_caps else "0"}))
    # Always emit an explicit on/off (like w:b/w:i above) so a strike CLEARED against a
    # striking character style survives re-import instead of the style's strike returning
    # via toggle XOR; unset fields stay absent.
    children.append(el("w:strike", {"w:val": "1" if s.strikethrough else "0"}))
    if s.hidden:
        children.append(el("w:vanish", {"w:val": "1"}))  # preserved hidden text

    children.append(el("w:color", {"w:val": hex_color(s.color)}))
    children.append(el("w:sz", {"w:val": px_to_half_points(s.font_size_px)}))
    children.append(
        el(
            "w:szCs",
            {"w:val": px_to_half_points(s.font_size_cs_px or s.font_size_px)},
        )
    )
    children.append(el("w:u", underline_attrs(s)))
    if s.letter_spacing_px is not None:
        children.append(el("w:spacing", {"w:val": px_to_twips(s.letter_spacing_px)}))
    if s.highlight_color:
        name = HIGHLIGHT_NAME.get(s.highlight_color.lower())
        if name:
            children.append(el("w:highlight", {"w:val": name}))
    elif s.highlight_cleared:
        # Explicit clear - beats a highlight the run's w:rStyle carries.
        children.append(el("w:highlight", {"w:val": "none"}))
    if s.vertical_align:
        val = "superscript" if s.vertical_align == "super" else "subscript"
        children.append(el("w:vertAlign", {"w:val": val}))
    children.extend(run_effects_xml(s))
    # Emit an explicit OFF (w:val="0") so an imported w:rtl="0" round-trips and can
    # still clear an inherited RTL run style; unset fields stay absent.
    if s.rtl is True:
        children.append(el("w:rtl"))
    elif s.rtl is False:
        children.append(el("w:rtl", {"w:val": "0"}))
    # The format revision, verbatim: RPR_ORDER already lists w:rPrChange, so
    # the schema sort below places it - there is nothing to decode here.
    if s.run_change_xml:
        children.append(s.run_change_xml)
    # OOXML enforces CT_RPr's xsd:sequence - sort to schema order.
    return el("w:rPr", None, "".join(order_children(children, RPR_ORDER)))


def para_core_xml(
    style: ParaStyle,
    *,
    inherited: Mapping[str, object] | None = None,
) -> list[str]:
    """
    The spacing/indent/jc/tabs core shared by every full ``w:pPr``: a LIST of
    child elements (NOT wrapped in ``w:pPr``) so the main exporter can
    interleave them with pStyle/numPr/breaks/section props and sort the merged
    list to schema order, while the TOC generator wraps them directly (also via
    :func:`order_children`).
    """
    c: list[str] = []
    # w:bidi precedes w:spacing/w:ind/w:jc in the CT_PPr schema sequence. An explicit
    # "ltr" emits w:bidi="0" so an imported w:bidi="0" round-trips (clears inherited
    # RTL); unset fields stay absent.
    if style.direction == "rtl":
        c.append(el("w:bidi"))
    elif style.direction == "ltr":
        c.append(el("w:bidi", {"w:val": "0"}))
    # Fixed (exact/atLeast) spacing emits w:line in twips, but only with a height -
    # a rule without line_height_px would serialize w:line="0"; fall back to the
    # multiplier (240ths, line_rule="auto") instead.
    fixed = style.line_rule is not None and style.line_height_px is not None
    if fixed and style.line_rule is not None and style.line_height_px is not None:
        line_val: int = px_to_twips(style.line_height_px)
        line_rule: str = style.line_rule
    else:
        line_val = multiplier_to_line(style.line_height)
        line_rule = "auto"
    spacing_attrs: dict[str, str | int] = {
        "w:before": px_to_twips(style.space_before_px),
        "w:after": px_to_twips(style.space_after_px),
        "w:line": line_val,
        "w:lineRule": line_rule,
    }
    # Auto-spacing: re-emit the autospacing attributes; OOXML ignores the
    # explicit before/after when these are on, but we emit both (as OOXML does).
    if style.space_before_auto:
        spacing_attrs["w:beforeAutospacing"] = "1"
    if style.space_after_auto:
        spacing_attrs["w:afterAutospacing"] = "1"
    c.append(el("w:spacing", spacing_attrs))
    ind: dict[str, int] = {}
    if style.indent_left_px:
        ind["w:left"] = px_to_twips(style.indent_left_px)
    elif inherited and inherited.get("indent_left_px"):
        ind["w:left"] = 0
    if style.indent_right_px:
        ind["w:right"] = px_to_twips(style.indent_right_px)
    elif inherited and inherited.get("indent_right_px"):
        ind["w:right"] = 0
    if style.indent_first_line_px > 0:
        ind["w:firstLine"] = px_to_twips(style.indent_first_line_px)
    elif style.indent_first_line_px < 0:
        ind["w:hanging"] = px_to_twips(-style.indent_first_line_px)
    elif inherited and inherited.get("indent_first_line_px"):
        ind["w:firstLine"] = 0
    if len(ind) > 0:
        c.append(el("w:ind", ind))
    # w:contextualSpacing follows w:ind in the CT_PPr schema sequence. Emit an
    # explicit OFF (w:val="0") for `false` so it can clear an inherited style's
    # suppression on re-import; unset fields stay absent.
    if style.contextual_spacing is True:
        c.append(el("w:contextualSpacing"))
    elif style.contextual_spacing is False:
        c.append(el("w:contextualSpacing", {"w:val": "0"}))
    c.append(el("w:jc", {"w:val": JC[style.align]}))
    if style.tab_stops and len(style.tab_stops) > 0:
        c.append(el("w:tabs", None, "".join(tab_xml(t) for t in style.tab_stops)))
    return c


def tab_xml(t: TabStop) -> str:
    """
    One ``w:tab`` element - a real stop, or an explicit clear that
    re-emits ``w:val="clear"`` (position only) so a removed style tab stays
    removed on re-import.
    """
    if t.cleared:
        return el("w:tab", {"w:val": "clear", "w:pos": px_to_twips(t.pos_px)})
    attrs: dict[str, str | int | None] = {
        "w:val": TAB_VAL.get(t.align or "", "left"),
        "w:pos": px_to_twips(t.pos_px),
        "w:leader": TAB_LEADER[t.leader] if t.leader and t.leader != "none" else None,
    }
    return el("w:tab", attrs)


def partial_r_pr_xml(c: CharPartial) -> str:
    out: list[str] = []
    has_fonts = (
        _g(c, "font_family")
        or _g(c, "font_family_complex_script")
        or _g(c, "font_family_east_asia")
    )
    if has_fonts:
        r_fonts = r_fonts_xml(
            _g(c, "font_family"),
            _g(c, "font_family_complex_script"),
            _g(c, "font_family_east_asia"),
            default_cs_to_latin=False,
        )
        if r_fonts:
            out.append(r_fonts)
    for ooxml_tag, snake in (
        ("w:b", "bold"),
        ("w:bCs", "bold_cs"),
        ("w:i", "italic"),
        ("w:iCs", "italic_cs"),
        ("w:caps", "caps"),
        ("w:smallCaps", "small_caps"),
        ("w:strike", "strikethrough"),
    ):
        v = _g(c, snake)
        if v is not None:
            out.append(el(ooxml_tag, {"w:val": "1" if v else "0"}))
    if _g(c, "color"):
        out.append(el("w:color", {"w:val": hex_color(str(_g(c, "color")))}))
    if _g(c, "font_size_px") is not None:
        sz = px_to_half_points(_g(c, "font_size_px"))
        sz_cs = (
            px_to_half_points(_g(c, "font_size_cs_px"))
            if _g(c, "font_size_cs_px") is not None
            else sz
        )
        out.append(el("w:sz", {"w:val": sz}))
        out.append(el("w:szCs", {"w:val": sz_cs}))
    if _g(c, "underline") is not None:
        out.append(el("w:u", underline_attrs(c)))
    if _g(c, "highlight_color"):
        name = HIGHLIGHT_NAME.get(str(_g(c, "highlight_color")).lower())
        if name:
            out.append(el("w:highlight", {"w:val": name}))
    if _g(c, "vertical_align"):
        out.append(
            el(
                "w:vertAlign",
                {"w:val": "superscript" if _g(c, "vertical_align") == "super" else "subscript"},
            )
        )
    out.extend(run_effects_xml(c))
    # The format revision, verbatim: RPR_ORDER already lists w:rPrChange.
    if run_change := _g(c, "run_change_xml"):
        out.append(str(run_change))
    return el("w:rPr", None, "".join(order_children(out, RPR_ORDER))) if out else ""


def para_borders_xml(b: ParaBorders) -> str:
    """
    Only edges that are set are written (no "explicit empty" semantics - a
    paragraph with no borders omits ``w:pBdr``).
    """
    def edge_xml(name: str) -> str:
        edge = _edge(b, name)
        space = _g(edge, "space_px")
        return border_edge_xml(
            name, edge, space_pt=None if space is None else min(31, max(0, px_to_points(space)))
        )

    inner = "".join(edge_xml(name) for name in ("top", "left", "bottom", "right", "between"))
    return el("w:pBdr", None, inner) if inner else ""


def _edge(b: object, name: str) -> BorderEdgeSpec | None:
    """One ``ParaBorders`` edge, read from a dataclass or a dict patch."""
    v = _g(b, name)
    return v if v is not None else None


def partial_p_pr_xml(p: ParaPartial) -> str:
    out: list[str] = []
    if _g(p, "direction") == "rtl":
        out.append(el("w:bidi"))
    elif _g(p, "direction") == "ltr":
        out.append(el("w:bidi", {"w:val": "0"}))
    if _g(p, "align"):
        out.append(el("w:jc", {"w:val": JC.get(_g(p, "align"), "left")}))
    sp: dict[str, str | int] = {}
    if _g(p, "space_before_px") is not None:
        sp["w:before"] = px_to_twips(_g(p, "space_before_px"))
    if _g(p, "space_after_px") is not None:
        sp["w:after"] = px_to_twips(_g(p, "space_after_px"))
    if _g(p, "space_before_auto"):
        sp["w:beforeAutospacing"] = "1"
    if _g(p, "space_after_auto"):
        sp["w:afterAutospacing"] = "1"
    if _g(p, "line_rule") is not None and _g(p, "line_height_px") is not None:
        sp["w:line"] = px_to_twips(_g(p, "line_height_px"))
        sp["w:lineRule"] = str(_g(p, "line_rule"))
    elif _g(p, "line_height") is not None:
        sp["w:line"] = multiplier_to_line(_g(p, "line_height"))
        sp["w:lineRule"] = "auto"
    if len(sp) > 0:
        out.append(el("w:spacing", sp))
    ind: dict[str, int] = {}
    if _g(p, "indent_left_px") is not None:
        ind["w:left"] = px_to_twips(_g(p, "indent_left_px"))
    if _g(p, "indent_right_px") is not None:
        ind["w:right"] = px_to_twips(_g(p, "indent_right_px"))
    if _g(p, "indent_first_line_px") is not None:
        first = _g(p, "indent_first_line_px")
        if first >= 0:
            ind["w:firstLine"] = px_to_twips(first)
        else:
            ind["w:hanging"] = px_to_twips(-first)
    if len(ind) > 0:
        out.append(el("w:ind", ind))
    contextual = _g(p, "contextual_spacing")
    if contextual is True:
        out.append(el("w:contextualSpacing"))
    elif contextual is False:
        out.append(el("w:contextualSpacing", {"w:val": "0"}))
    if _g(p, "keep_with_next"):
        out.append(el("w:keepNext"))
    if _g(p, "keep_lines_together"):
        out.append(el("w:keepLines"))
    # Minor paragraph props. In a style patch `false` is a real
    # override, so emit each on/off element whenever it is DEFINED (false →
    # w:val="0") to keep the style contract lossless.
    for snake, ooxml_tag in (
        ("widow_control", "w:widowControl"),
        ("suppress_line_numbers", "w:suppressLineNumbers"),
        ("mirror_indents", "w:mirrorIndents"),
        ("adjust_right_ind", "w:adjustRightInd"),
        # Unmodeled CJK / hyphenation toggles - round-trip-only.
        ("snap_to_grid", "w:snapToGrid"),
        ("suppress_auto_hyphens", "w:suppressAutoHyphens"),
        ("kinsoku", "w:kinsoku"),
        ("overflow_punct", "w:overflowPunct"),
        ("word_wrap", "w:wordWrap"),
        ("top_line_punct", "w:topLinePunct"),
        ("auto_space_de", "w:autoSpaceDE"),
        ("auto_space_dn", "w:autoSpaceDN"),
    ):
        v = _g(p, snake)
        if v is not None:
            out.append(el(ooxml_tag, None if v else {"w:val": "0"}))
    if _g(p, "text_alignment"):
        out.append(el("w:textAlignment", {"w:val": _g(p, "text_alignment")}))
    borders = _g(p, "borders")
    if borders is not None:
        out.append(para_borders_xml(borders))
    elif _g(p, "borders_cleared"):
        out.append(el("w:pBdr"))  # explicit "no box" delta
    shading = _g(p, "shading")
    if shading:
        out.append(shd_fill_xml(str(shading)))
    elif _g(p, "shading_cleared"):
        out.append(shd_clear_xml())  # explicit "No Color" delta
    tab_stops = _g(p, "tab_stops")
    if tab_stops and len(tab_stops) > 0:
        out.append(el("w:tabs", None, "".join(tab_xml(t) for t in tab_stops)))
    # OOXML enforces CT_PPr's xsd:sequence - sort to schema order.
    return el("w:pPr", None, "".join(order_children(out, PPR_ORDER))) if out else ""


# ---------------------------------------------------------------------------
# Table styles → w:style[@w:type="table"] with conditional formatting.


def cond_borders_xml(tag: str, b: object) -> str:
    return el(
        tag,
        None,
        border_edge_xml("top", _edge(b, "top"))
        + border_edge_xml("left", _edge(b, "left"))
        + border_edge_xml("bottom", _edge(b, "bottom"))
        + border_edge_xml("right", _edge(b, "right")),
    )


def shd_fill_xml(fill: str) -> str:
    """
    The ``w:shd`` fill element (clear pattern + explicit fill) - the one
    encoding of a model shading color, shared with document_xml's
    paragraph/cell/table emitters.
    """
    return el("w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": hex_color(fill)})


def shd_clear_xml() -> str:
    """
    The empty ``w:shd`` element - OOXML's "Shading → No Color".
    Emitted for a ``shading_cleared`` paragraph/style so an explicit clear
    survives re-import instead of the named style's inherited fill returning.
    """
    return el("w:shd", {"w:val": "clear", "w:color": "auto", "w:fill": "auto"})


def tbl_style_pr_xml(cond: str, props: object) -> str:
    tc: list[str] = []
    if _g(props, "borders"):
        tc.append(cond_borders_xml("w:tcBorders", _g(props, "borders")))
    if _g(props, "shading"):
        tc.append(shd_fill_xml(str(_g(props, "shading"))))
    tc_pr = el("w:tcPr", None, "".join(tc)) if len(tc) > 0 else ""
    return el(
        "w:tblStylePr",
        {"w:type": cond},
        partial_r_pr_xml(_g(props, "char") or {})
        + partial_p_pr_xml(_g(props, "para") or {})
        + tc_pr,
    )


def table_style_xml(style: object) -> str:
    """
    One table style. Base (wholeTable) → rPr/pPr + tblPr(borders/shd/band
    sizes); each other condition → a ``w:tblStylePr``.
    """
    conds: Mapping[str, object] = _g(style, "conds") or {}
    base = conds.get("wholeTable") or {}
    tbl_pr_kids: list[str] = []
    if _g(style, "row_band_size") is not None:
        tbl_pr_kids.append(
            el("w:tblStyleRowBandSize", {"w:val": _g(style, "row_band_size")})
        )
    if _g(style, "col_band_size") is not None:
        tbl_pr_kids.append(
            el("w:tblStyleColBandSize", {"w:val": _g(style, "col_band_size")})
        )
    if _g(base, "borders"):
        tbl_pr_kids.append(cond_borders_xml("w:tblBorders", _g(base, "borders")))
    if _g(base, "shading"):
        tbl_pr_kids.append(shd_fill_xml(str(_g(base, "shading"))))
    tbl_pr = el("w:tblPr", None, "".join(tbl_pr_kids)) if len(tbl_pr_kids) > 0 else ""
    cond_body = "".join(
        tbl_style_pr_xml(cond, props) for cond, props in conds.items() if cond != "wholeTable"
    )
    body = (
        el("w:name", {"w:val": _g(style, "name")})
        + (el("w:basedOn", {"w:val": _g(style, "based_on")}) if _g(style, "based_on") else "")
        + partial_r_pr_xml(_g(base, "char") or {})
        + partial_p_pr_xml(_g(base, "para") or {})
        + tbl_pr
        + cond_body
    )
    return el("w:style", {"w:type": "table", "w:styleId": _g(style, "id")}, body)
