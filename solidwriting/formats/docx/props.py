# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
Shared by document_parser (direct formatting on runs/paragraphs) and styles
(the same bags appear inside w:style and w:docDefaults). Decode only; no
resolution here.

No Qt, no I/O.
"""

from __future__ import annotations

import re
from typing import Any, Final, Literal, cast

from unified_libs.xml.emitter import stringify_verbatim

from solidwriting.formats.docx.borders import decode_shd_fill
from solidwriting.formats.docx.types import (
    BandRefs,
    IRColumnEntry,
    IRColumns,
    IRDocGrid,
    IREastAsianLayout,
    IRLang,
    IRLineNumbering,
    IRPageBorderEdge,
    IRPageBorders,
    IRParaBorders,
    IRParaListRef,
    IRParaProps,
    IRRawBorder,
    IRRunProps,
    IRSectionPgSize,
    IRTabStop,
    WarningSink,
)
from solidwriting.formats.docx.units import TwipsBox, line_auto_to_multiplier
from solidwriting.formats.docx.xml import (
    XmlNode,
    _parse_number,
    attr,
    el,
    els,
    index_children,
    num_attr,
    on_off,
    val,
)
from solidwriting.model.missing import MISSING

__all__ = [
    "JC_MAP",
    "decode_doc_grid",
    "decode_line_numbering",
    "decode_para_props",
    "decode_run_props",
]

# Content-keyed memo for run-props decode: documents repeat a handful of rPr
# contents across ~30k bags (99.8% repeat on the corpus), so equal subtrees
# share one immutable IRRunProps instance. Strong refs in the values keep
# id() uniqueness for id-keyed mapper caches; clear-on-full mirrors the
# Mapper caches - instances are immutable, clearing only drops sharing.
_RUN_PROPS_MEMO: dict[tuple[Any, ...], IRRunProps] = {}
_RUN_PROPS_MEMO_MAX = 16384

# Same content-keyed memo for paragraph-props decode: schema sample repeats just 838
# distinct pPr contents across 19k bags (95.7% repeat), and decode_para_props
# never writes to the warnings sink (its `warnings` parameter is unread), so
# equal subtrees can share one immutable IRParaProps instance. Strong refs in
# the values keep id() uniqueness for id-keyed mapper caches; clear-on-full
# mirrors the run memo.
_PARA_PROPS_MEMO: dict[tuple[Any, ...], IRParaProps] = {}
_PARA_PROPS_MEMO_MAX = 16384


#: Signature tags. A signature is a flat tuple whose elements are either one of
#: these two objects, a string, or a nested signature (also a tuple). Because a
#: tag is an object it can never equal a string, and a child signature is always
#: a tuple while an attribute key or value is always a string, so the shape is
#: unambiguous without a delimiter byte: a run of strings after ``_ELEM`` is
#: strictly alternating key/value pairs, closed by the child's nested tuple.
_TEXT = object()
_ELEM = object()


def _bag_sig(node: XmlNode) -> tuple[Any, ...]:
    """Content signature of an rPr/pPr subtree. Order-sensitive and text-inclusive (only
    w:rPrChange / w:pPrChange consume text, via stringify): equal signatures imply an
    identical decode; unequal ones may only miss memo hits.

    The signature is flat - one record per child in document order instead of a tuple per
    element - because a nested tuple allocates for every node of every bag: over the 3.28M
    recursive calls of the large fixture the flat form cost 6.5s against 13.9s, and it
    partitions the bags exactly as the nested one did.
    """
    out: list[Any] = []
    for child in node.children:
        if isinstance(child, str):
            out.append(_TEXT)
            out.append(child)
            continue
        out.append(_ELEM)
        out.append(child.tagName)
        items = tuple(child.attributes.items())
        if len(items) > 1:
            items = tuple(sorted(items))
        for key, value in items:
            out.append(key)
            out.append(value)
        out.append(_bag_sig(child))
    return tuple(out)


def _bag_val(bag: dict[str, XmlNode], tag_name: str) -> str | None:
    child = bag.get(tag_name)
    return attr(child, "w:val") if child is not None else None


def decode_run_props(r_pr: XmlNode) -> IRRunProps:
    # Equal content already decoded in this process -> share the instance.
    sig = _bag_sig(r_pr)
    hit = _RUN_PROPS_MEMO.get(sig)
    if hit is not None:
        return hit
    # ~26 tag probes per run bag - index the children once (O(1) per probe)
    # instead of a linear children scan per probe.
    bag = index_children(r_pr)
    props: dict[str, Any] = {}
    # w:rPrChange - the format revision rides the run; see IRRunProps for why
    # it is kept as a serialized subtree instead of being decoded.
    r_pr_change = bag.get("w:rPrChange")
    if r_pr_change is not None:
        props["run_change_xml"] = stringify_verbatim(r_pr_change)

    style_id = _bag_val(bag, "w:rStyle")
    if style_id:
        props["style_id"] = style_id
    bold = on_off(bag.get("w:b"))
    if bold is not None:
        props["bold"] = bold
    italic = on_off(bag.get("w:i"))
    if italic is not None:
        props["italic"] = italic
    strike = on_off(bag.get("w:strike"))
    if strike is not None:
        props["strikethrough"] = strike
    u = bag.get("w:u")
    if u is not None:
        u_val = attr(u, "w:val")
        props["underline"] = u_val != "none"
        # Carry the line style (anything other than a plain "single") + color so the
        # exporter/painter can reproduce double/dotted/wave/etc. and colored rules.
        if props["underline"] and u_val and u_val != "single":
            props["underline_style"] = u_val
        u_color = attr(u, "w:color")
        if u_color:
            props["underline_color"] = u_color
        u_theme_color = attr(u, "w:themeColor")
        if u_theme_color:
            props["underline_color_theme"] = u_theme_color
    color = bag.get("w:color")
    if color is not None:
        hex_val = attr(color, "w:val")
        if hex_val:
            props["color"] = hex_val
        theme_color = attr(color, "w:themeColor")
        if theme_color:
            props["color_theme"] = theme_color
        theme_tint = attr(color, "w:themeTint")
        if theme_tint:
            props["color_theme_tint"] = theme_tint
        theme_shade = attr(color, "w:themeShade")
        if theme_shade:
            props["color_theme_shade"] = theme_shade
    sz = num_attr(bag.get("w:sz"), "w:val")
    if sz is not None:
        props["size_half_points"] = sz
    sz_cs = num_attr(bag.get("w:szCs"), "w:val")
    if sz_cs is not None:
        props["sz_cs_half_points"] = sz_cs
    b_cs = on_off(bag.get("w:bCs"))
    if b_cs is not None:
        props["b_cs"] = b_cs
    i_cs = on_off(bag.get("w:iCs"))
    if i_cs is not None:
        props["i_cs"] = i_cs
    # w:spacing on a run is character tracking (twips); on a paragraph it is line
    # spacing - decode_para_props reads the paragraph form separately.
    spacing = num_attr(bag.get("w:spacing"), "w:val")
    if spacing is not None:
        props["letter_spacing_twips"] = spacing
    r_fonts = bag.get("w:rFonts")
    if r_fonts is not None:
        font = attr(r_fonts, "w:ascii")
        if font:
            props["font_ascii"] = font
        theme_font = attr(r_fonts, "w:asciiTheme")
        if theme_font:
            props["font_theme_ascii"] = theme_font
        h_ansi = attr(r_fonts, "w:hAnsi")
        if h_ansi:
            props["font_h_ansi"] = h_ansi
        h_ansi_theme = attr(r_fonts, "w:hAnsiTheme")
        if h_ansi_theme:
            props["font_theme_h_ansi"] = h_ansi_theme
        cs = attr(r_fonts, "w:cs")
        if cs:
            props["font_cs"] = cs
        cs_theme = attr(r_fonts, "w:cstheme")
        if cs_theme:
            props["font_theme_cs"] = cs_theme
        east_asia = attr(r_fonts, "w:eastAsia")
        if east_asia:
            props["font_east_asia"] = east_asia
        east_asia_theme = attr(r_fonts, "w:eastAsiaTheme")
        if east_asia_theme:
            props["font_theme_east_asia"] = east_asia_theme
    # Tri-state: "none" is an explicit clear (overrides a character
    # style's highlight), kept as None so mergeProps propagates it; absent = inherit.
    highlight = _bag_val(bag, "w:highlight")
    if highlight == "none":
        props["highlight"] = None
    elif highlight:
        props["highlight"] = highlight
    vert_align = _bag_val(bag, "w:vertAlign")
    if vert_align:
        props["vert_align"] = vert_align
    vanish = on_off(bag.get("w:vanish"))
    if vanish is not None:
        props["vanish"] = vanish
    for tag, name in (("w:noProof", "no_proof"), ("w:webHidden", "web_hidden")):
        value = on_off(bag.get(tag))
        if value is not None:
            props[name] = value
    caps = on_off(bag.get("w:caps"))
    if caps is not None:
        props["caps"] = caps
    small_caps = on_off(bag.get("w:smallCaps"))
    if small_caps is not None:
        props["small_caps"] = small_caps
    rtl = on_off(bag.get("w:rtl"))
    if rtl is not None:
        props["rtl"] = rtl  # keep an explicit w:rtl="0" (clears inherited RTL)
    # Minor run typography & effects (w:rPr extras): double strike, baseline position,
    # kerning, character-width scaling, emphasis marks, the boolean text effects, a run
    # border, and fitText. Decode-only; map_to_model converts units / collapses borders.
    dstrike = on_off(bag.get("w:dstrike"))
    if dstrike is not None:
        props["double_strikethrough"] = dstrike
    position = num_attr(bag.get("w:position"), "w:val")
    if position is not None:
        props["position_half_points"] = position
    kern = num_attr(bag.get("w:kern"), "w:val")
    if kern is not None:
        props["kerning_half_points"] = kern
    w = bag.get("w:w")
    if w is not None:
        # w:w/@w:val is a percentage; older producers append "%". Parse the number out.
        raw = attr(w, "w:val")
        if raw is not None:
            pct = _parse_number(raw.replace("%", "", 1))
            if pct is not None and pct > 0:
                props["width_scale_pct"] = pct
    em = _bag_val(bag, "w:em")
    if em and em != "none":
        props["emphasis_mark"] = em
    outline = on_off(bag.get("w:outline"))
    if outline is not None:
        props["outline"] = outline
    shadow = on_off(bag.get("w:shadow"))
    if shadow is not None:
        props["shadow"] = shadow
    emboss = on_off(bag.get("w:emboss"))
    if emboss is not None:
        props["emboss"] = emboss
    imprint = on_off(bag.get("w:imprint"))
    if imprint is not None:
        props["imprint"] = imprint
    snap_to_grid = on_off(bag.get("w:snapToGrid"))
    if snap_to_grid is not None:
        props["snap_to_grid"] = snap_to_grid
    # w:lang - proofing language. Round-trip only; keep whichever of the
    # three attrs are present (Word emits w:val nearly everywhere, eastAsia/bidi for
    # CJK / complex-script documents).
    lang_el = bag.get("w:lang")
    if lang_el is not None:
        lang_val = attr(lang_el, "w:val")
        lang_ea = attr(lang_el, "w:eastAsia")
        lang_bidi = attr(lang_el, "w:bidi")
        if lang_val or lang_ea or lang_bidi:
            props["lang"] = IRLang(
                val=lang_val if lang_val else None,
                east_asia=lang_ea if lang_ea else None,
                bidi=lang_bidi if lang_bidi else None,
            )
    # w:eastAsianLayout - East-Asian run typography. Each attribute is
    # optional; schema-invalid values are dropped rather than failing the run.
    # If no attribute survives the decode the element is treated as absent.
    eal_el = bag.get("w:eastAsianLayout")
    if eal_el is not None:
        # ST_OnOff tokens: 1/true/on are true, 0/false/off are false
        # (case-insensitive); anything else leaves the attribute unset.
        def _tri(name: str) -> bool | None:
            v = attr(eal_el, name)
            if v is None:
                return None
            t = v.strip().lower()
            if t == "":
                return True  # value-less attribute reads as on
            if t in ("1", "true", "on"):
                return True
            if t in ("0", "false", "off"):
                return False
            return None

        # w:id - xsd:int with the i32 range of ST_SignedShort-compatible ids.
        id_raw = attr(eal_el, "w:id")
        eal_id: int | None = None
        if id_raw is not None:
            t = id_raw.strip()
            if re.fullmatch(r"[+-]?\d+", t):
                n = int(t)
                if -(2**31) <= n <= 2**31 - 1:
                    eal_id = n
        # w:combineBrackets - ST_CombineBrackets; keep only the known tokens.
        cb_raw = attr(eal_el, "w:combineBrackets")
        eal_brackets: str | None = None
        if cb_raw is not None:
            cb = cb_raw.strip()
            if cb in ("none", "round", "square", "angle", "curly"):
                eal_brackets = cb
        eal_combine = _tri("w:combine")
        eal_vert = _tri("w:vert")
        eal_vert_compress = _tri("w:vertCompress")
        if (
            eal_id is not None
            or eal_combine is not None
            or eal_brackets is not None
            or eal_vert is not None
            or eal_vert_compress is not None
        ):
            props["east_asian_layout"] = IREastAsianLayout(
                id=eal_id,
                combine=eal_combine,
                combine_brackets=eal_brackets,
                vert=eal_vert,
                vert_compress=eal_vert_compress,
            )
    bdr = bag.get("w:bdr")
    if bdr is not None:
        bdr_val = attr(bdr, "w:val")
        bdr_color = attr(bdr, "w:color")
        props["run_border"] = IRRawBorder(
            val="single" if bdr_val is None else bdr_val,
            size_eighth_pt=num_attr(bdr, "w:sz"),
            color=bdr_color if bdr_color else None,
        )
    fit_text = num_attr(bag.get("w:fitText"), "w:val")
    if fit_text is not None:
        props["fit_text_twips"] = fit_text
    out = IRRunProps(**props)
    if len(_RUN_PROPS_MEMO) >= _RUN_PROPS_MEMO_MAX:
        _RUN_PROPS_MEMO.clear()
    _RUN_PROPS_MEMO[sig] = out
    return out


JC_MAP: dict[str, Literal["left", "center", "right", "justify"]] = {
    "left": "left",
    "start": "left",
    "center": "center",
    "right": "right",
    "end": "right",
    "both": "justify",
    "distribute": "justify",
}


def decode_para_props(p_pr: XmlNode, warnings: WarningSink) -> IRParaProps:
    # Equal content already decoded in this process -> share the instance
    # (this decode never emits a warning, so the replay-on-hit is unobservable).
    sig = _bag_sig(p_pr)
    hit = _PARA_PROPS_MEMO.get(sig)
    if hit is not None:
        return hit
    # Same one-pass child index as decode_run_props - this bag is probed for ~20
    # tags and runs once per paragraph.
    bag = index_children(p_pr)
    props: dict[str, Any] = {}
    # w:pPrChange - the format revision rides the paragraph; see IRParaProps
    # for why it is kept as a serialized subtree instead of being decoded.
    p_pr_change = bag.get("w:pPrChange")
    if p_pr_change is not None:
        props["para_change_xml"] = stringify_verbatim(p_pr_change)
    style_id = _bag_val(bag, "w:pStyle")
    if style_id:
        props["style_id"] = style_id

    jc = _bag_val(bag, "w:jc")
    align = JC_MAP.get(jc) if jc is not None else None
    if align:
        props["align"] = align

    spacing = bag.get("w:spacing")
    if spacing is not None:
        before = num_attr(spacing, "w:before")
        if before is not None:
            props["space_before_twips"] = before
        after = num_attr(spacing, "w:after")
        if after is not None:
            props["space_after_twips"] = after
        # Auto-spacing: when on, the explicit before/after is ignored and
        # Word computes the space itself. Kept as a flag; the mapper bakes a concrete px.
        # These are ATTRIBUTES of w:spacing (like w:before), not child on/off elements.
        before_auto = attr(spacing, "w:beforeAutospacing")
        if before_auto is not None:
            props["space_before_auto"] = before_auto != "0" and before_auto != "false"
        after_auto = attr(spacing, "w:afterAutospacing")
        if after_auto is not None:
            props["space_after_auto"] = after_auto != "0" and after_auto != "false"
        line = num_attr(spacing, "w:line")
        rule = attr(spacing, "w:lineRule")
        if rule is None:
            rule = "auto"
        if line is not None:
            if rule == "exact" or (rule == "atLeast" and line > 0):
                # Fixed point spacing: w:line is twips here, not 240ths.
                props["line_rule"] = cast(
                    Literal["auto", "exact", "atLeast"], rule
                )
                props["line_exact_twips"] = line
            elif rule == "auto":
                # Multiplier of the single line height. Record the explicit "auto" so it
                # overrides an inherited fixed rule through the cascade (mergeProps strips
                # absent, so absence can't clear an inherited value).
                props["line_rule"] = "auto"
                props["line_height"] = line_auto_to_multiplier(line)
            # else: a no-op atLeast=0 floor - leave line spacing untouched.

    ind = bag.get("w:ind")
    if ind is not None:
        left = num_attr(ind, "w:left")
        if left is None:
            left = num_attr(ind, "w:start")
        if left is not None:
            props["indent_left_twips"] = left
        right = num_attr(ind, "w:right")
        if right is None:
            right = num_attr(ind, "w:end")
        if right is not None:
            props["indent_right_twips"] = right
        first_line = num_attr(ind, "w:firstLine")
        hanging = num_attr(ind, "w:hanging")
        if first_line is not None:
            props["indent_first_line_twips"] = first_line
        elif hanging is not None:
            props["indent_first_line_twips"] = -hanging

    keep_next = on_off(bag.get("w:keepNext"))
    if keep_next is not None:
        props["keep_with_next"] = keep_next

    keep_lines = on_off(bag.get("w:keepLines"))
    if keep_lines is not None:
        props["keep_lines_together"] = keep_lines

    contextual_spacing = on_off(bag.get("w:contextualSpacing"))
    if contextual_spacing is not None:
        props["contextual_spacing"] = contextual_spacing

    bidi = on_off(bag.get("w:bidi"))
    if bidi is not None:
        props["direction"] = "rtl" if bidi else "ltr"  # keep explicit w:bidi="0"

    tabs = bag.get("w:tabs")
    if tabs is not None:
        stops: list[IRTabStop] = []
        for t in els(tabs, "w:tab"):
            pos = num_attr(t, "w:pos")
            tab_val = attr(t, "w:val")
            # "bar" is a vertical rule, not a tab stop. "clear" is PRESERVED:
            # it explicitly removes a tab an inherited paragraph style provides, so it must
            # round-trip instead of being silently dropped (the style tab would reappear).
            if pos is None or tab_val == "bar":
                continue
            leader = attr(t, "w:leader")
            stops.append(
                IRTabStop(
                    pos_twips=pos,
                    val=tab_val if tab_val else None,
                    leader=leader if leader else None,
                )
            )
        if stops:
            props["tab_stops"] = tuple(stops)

    page_break_before = on_off(bag.get("w:pageBreakBefore"))
    if page_break_before is not None:
        props["page_break_before"] = page_break_before

    # w:outlineLvl (0-8) - heading styles set it; absent = body text. Resolved
    # through the style cascade (mergeProps), so a heading paragraph inherits it.
    outline = _bag_val(bag, "w:outlineLvl")
    if outline is not None:
        n = _parse_number(outline)
        if n is not None and 0 <= n <= 8:
            props["outline_level"] = int(n)

    num_pr = bag.get("w:numPr")
    if num_pr is not None:
        num_id = val(num_pr, "w:numId")
        level = num_attr(el(num_pr, "w:ilvl"), "w:val")
        # numId 0 = Word's "remove numbering" sentinel (overrides an inherited list).
        if num_id == "0":
            props["list"] = None
        elif num_id is not None:
            # w:numberingChange - the marker BEFORE a tracked renumbering,
            # kept verbatim like every other format revision.
            numbering_change = el(num_pr, "w:numberingChange")
            props["list"] = IRParaListRef(
                num_id=num_id,
                level=0 if level is None else int(level),
                numbering_change_xml=(
                    stringify_verbatim(numbering_change)
                    if numbering_change is not None
                    else None
                ),
            )
        elif level is not None:
            # w:ilvl without w:numId - Word's heading styles declare the number
            # series once on the top style and the level on every derived one,
            # so a bare level inherits the numId down the basedOn chain. The
            # empty id marks that partial ref; mergeProps completes it.
            props["list"] = IRParaListRef(num_id="", level=int(level))

    # w:pBdr - paragraph borders (top/left/bottom/right/between/bar). Decoded raw
    # here; map_to_model collapses each edge to px (reusing the table border path).
    p_bdr = bag.get("w:pBdr")
    if p_bdr is not None:
        edges: dict[str, IRRawBorder] = {}

        def edge(key: str, tag_name: str) -> None:
            e = el(p_bdr, tag_name)
            if e is None:
                return
            edge_val = attr(e, "w:val")
            edge_color = attr(e, "w:color")
            edges[key] = IRRawBorder(
                val="single" if edge_val is None else edge_val,
                size_eighth_pt=num_attr(e, "w:sz"),
                color=edge_color if edge_color else None,
                # w:space is the clearance Word keeps between the rule and the
                # text, in points. Ignoring it inflates every bordered
                # paragraph's height by the gap we draw without the offset.
                space_pt=num_attr(e, "w:space"),
            )

        edge("top", "w:top")
        edge("left", "w:left")
        edge("bottom", "w:bottom")
        edge("right", "w:right")
        edge("between", "w:between")
        # Tri-state: a w:pBdr element is present, so record `bordersSpecified`
        # and ALWAYS store the (possibly empty / all-nil) edge set. That defined-but-empty
        # object overrides an inherited style's borders through mergeProps - an empty w:pBdr
        # clears the style's box - leaving `borders` absent would let the style win.
        props["borders"] = IRParaBorders(**edges)
        props["borders_specified"] = True

    # Paragraph-level w:shd (distinct from a run's or cell's shading).
    shd = decode_shd_fill(bag.get("w:shd"))
    if shd is not MISSING:
        props["shd"] = shd

    # Minor paragraph props: widow/orphan control, line-number
    # suppression, vertical line alignment, mirrored indents, right-indent adjust.
    widow = on_off(bag.get("w:widowControl"))
    if widow is not None:
        props["widow_control"] = widow
    suppress_ln = on_off(bag.get("w:suppressLineNumbers"))
    if suppress_ln is not None:
        props["suppress_line_numbers"] = suppress_ln
    text_align = _bag_val(bag, "w:textAlignment")
    if text_align in ("top", "center", "bottom", "baseline"):
        props["text_alignment"] = cast(
            Literal["top", "center", "bottom", "baseline"], text_align
        )
    mirror = on_off(bag.get("w:mirrorIndents"))
    if mirror is not None:
        props["mirror_indents"] = mirror
    adjust_right = on_off(bag.get("w:adjustRightInd"))
    if adjust_right is not None:
        props["adjust_right_ind"] = adjust_right
    # Unmodeled low-frequency CJK / hyphenation toggles: round-trip-only,
    # no layout behavior. Each keeps an explicit w:val="0" so an OFF override survives.
    snap_to_grid = on_off(bag.get("w:snapToGrid"))
    if snap_to_grid is not None:
        props["snap_to_grid"] = snap_to_grid
    suppress_auto_hyphens = on_off(bag.get("w:suppressAutoHyphens"))
    if suppress_auto_hyphens is not None:
        props["suppress_auto_hyphens"] = suppress_auto_hyphens
    kinsoku = on_off(bag.get("w:kinsoku"))
    if kinsoku is not None:
        props["kinsoku"] = kinsoku
    overflow_punct = on_off(bag.get("w:overflowPunct"))
    if overflow_punct is not None:
        props["overflow_punct"] = overflow_punct
    word_wrap = on_off(bag.get("w:wordWrap"))
    if word_wrap is not None:
        props["word_wrap"] = word_wrap
    top_line_punct = on_off(bag.get("w:topLinePunct"))
    if top_line_punct is not None:
        props["top_line_punct"] = top_line_punct
    auto_space_de = on_off(bag.get("w:autoSpaceDE"))
    if auto_space_de is not None:
        props["auto_space_de"] = auto_space_de
    auto_space_dn = on_off(bag.get("w:autoSpaceDN"))
    if auto_space_dn is not None:
        props["auto_space_dn"] = auto_space_dn

    r_pr = bag.get("w:rPr")
    if r_pr is not None:
        props["mark_run_props"] = decode_run_props(r_pr)

    sect_pr = bag.get("w:sectPr")
    if sect_pr is not None:
        # Page geometry of non-last sections is still lossy (last wins), but the
        # page boundary the break implies IS respected via page_break_before - when
        # the geometry actually changes (map_to_model compares sectionPgSize).
        sect_type = val(sect_pr, "w:type")
        props["section_break"] = (
            "continuous" if sect_type in ("continuous", "nextColumn") else "page"
        )
        if sect_type in ("evenPage", "oddPage", "continuous", "nextColumn"):
            props["section_break_type"] = cast(
                Literal["nextPage", "evenPage", "oddPage", "continuous", "nextColumn"], sect_type
            )
        ln_num = decode_line_numbering(el(sect_pr, "w:lnNumType"))
        if ln_num:
            props["section_line_numbering"] = ln_num
        pg_sz = el(sect_pr, "w:pgSz")
        w = num_attr(pg_sz, "w:w")
        h = num_attr(pg_sz, "w:h")
        if w is not None and h is not None:
            props["section_pg_size"] = IRSectionPgSize(w=w, h=h)
        pg_mar = el(sect_pr, "w:pgMar")
        if pg_mar is not None:
            top = num_attr(pg_mar, "w:top")
            right = num_attr(pg_mar, "w:right")
            bottom = num_attr(pg_mar, "w:bottom")
            left = num_attr(pg_mar, "w:left")
            if (
                top is not None
                and right is not None
                and bottom is not None
                and left is not None
            ):
                props["section_margin_twips"] = TwipsBox(
                    top=top, right=right, bottom=bottom, left=left
                )
            header_dist = num_attr(pg_mar, "w:header")
            if header_dist is not None:
                props["section_header_dist_twips"] = header_dist
            footer_dist = num_attr(pg_mar, "w:footer")
            if footer_dist is not None:
                props["section_footer_dist_twips"] = footer_dist
            gutter = num_attr(pg_mar, "w:gutter")
            if gutter is not None and gutter != 0:
                props["section_gutter_twips"] = gutter
        cols = el(sect_pr, "w:cols")
        if cols is not None:
            col_els = els(cols, "w:col")
            col_count = num_attr(cols, "w:num")
            if col_count is None:
                col_count = float(len(col_els) if len(col_els) > 1 else 1)
            if col_count > 1:
                space = num_attr(cols, "w:space")
                sep = attr(cols, "w:sep") in ("1", "true")
                col_list: tuple[IRColumnEntry, ...] | None = None
                if len(col_els) == int(col_count):
                    entries = []
                    for cel in col_els:
                        col_width = num_attr(cel, "w:w")
                        cspace = num_attr(cel, "w:space")
                        entries.append(
                            IRColumnEntry(
                                w_twips=0.0 if col_width is None else col_width,
                                space_twips=0.0 if cspace is None else cspace,
                            )
                        )
                    if any(c.w_twips > 0 for c in entries):
                        col_list = tuple(entries)
                props["section_columns"] = IRColumns(
                    count=int(col_count),
                    space_twips=space,
                    sep=True if sep else None,
                    cols=col_list,
                )
        pg_borders = el(sect_pr, "w:pgBorders")
        if pg_borders is not None:
            offset_from = attr(pg_borders, "w:offsetFrom")
            pg_edges: dict[str, IRPageBorderEdge] = {}

            def pg_edge(name: str) -> None:
                e = el(pg_borders, f"w:{name}")
                if e is None:
                    return
                pg_edges[name] = IRPageBorderEdge(
                    style=attr(e, "w:val") or "single",
                    sz=num_attr(e, "w:sz"),
                    space=num_attr(e, "w:space"),
                    color=attr(e, "w:color"),
                )

            pg_edge("top")
            pg_edge("right")
            pg_edge("bottom")
            pg_edge("left")
            if pg_edges:
                offset = "text" if offset_from == "text" else "page"
                props["section_pg_borders"] = IRPageBorders(
                    offset_from=cast(Literal["page", "text"], offset),
                    **pg_edges,
                )
        pg_num = el(sect_pr, "w:pgNumType")
        if pg_num is not None:
            pg_num_start = num_attr(pg_num, "w:start")
            if pg_num_start is not None:
                props["section_page_number_start"] = int(pg_num_start)
            # w:fmt is an ATTRIBUTE of w:pgNumType (val() would hunt a <w:fmt>
            # child element, which the tag never has) - carried exactly as
            # parse_section does it.
            pg_num_fmt = attr(pg_num, "w:fmt")
            if pg_num_fmt is not None:
                props["section_page_number_format"] = pg_num_fmt
            props["section_page_number_set"] = True
        h_refs_nodes = els(sect_pr, "w:headerReference")
        f_refs_nodes = els(sect_pr, "w:footerReference")
        if h_refs_nodes or f_refs_nodes:
            props["section_has_bands"] = True
            def _parse_band_refs(nodes: tuple[XmlNode, ...]) -> BandRefs | None:
                out: dict[str, str] = {}
                for node in nodes:
                    rel_id = attr(node, "r:id")
                    if not rel_id:
                        continue
                    kind = attr(node, "w:type") or "default"
                    if kind in ("default", "first", "even"):
                        out[kind] = rel_id
                return BandRefs(**out) if out else None

            h_refs = _parse_band_refs(h_refs_nodes)
            f_refs = _parse_band_refs(f_refs_nodes)
            if h_refs is not None:
                props["section_header_refs"] = h_refs
            if f_refs is not None:
                props["section_footer_refs"] = f_refs
        section_title_pg = on_off(el(sect_pr, "w:titlePg"))
        if section_title_pg is not None:
            props["section_title_pg"] = section_title_pg
        # w:formProt - forms mode, carried so a mid-document section break keeps
        # it too (the body-level path goes through parse_section instead).
        section_form_prot = on_off(el(sect_pr, "w:formProt"))
        if section_form_prot is not None:
            props["section_form_prot"] = section_form_prot
        # w:textDirection - same carry-through for a mid-document section break.
        section_text_direction = val(sect_pr, "w:textDirection")
        if section_text_direction is not None:
            props["section_text_direction"] = section_text_direction
        # w:vAlign - same carry-through for a mid-document section break.
        section_valign = val(sect_pr, "w:vAlign")
        if section_valign in ("center", "both", "bottom"):
            props["section_valign"] = section_valign
        # w:footnotePr / w:endnotePr - verbatim note config; the writer
        # re-emits the captured subtree byte-for-byte.
        for tag, key in (
            ("w:footnotePr", "section_footnote_pr_xml"),
            ("w:endnotePr", "section_endnote_pr_xml"),
        ):
            note_pr = el(sect_pr, tag)
            if note_pr is not None:
                try:
                    props[key] = stringify_verbatim(note_pr)
                except Exception:
                    pass  # verbatim capture is cosmetic - never block import
        # w:docGrid - the section document grid (typed). A present but
        # undecodable element (unknown ST_DocGrid w:type, unparsable number)
        # falls back to the verbatim capture below.
        grid_el = el(sect_pr, "w:docGrid")
        section_doc_grid = decode_doc_grid(grid_el)
        if section_doc_grid is not None:
            props["section_doc_grid"] = section_doc_grid
        # w:sectPr children with no model home — keep the subtree, never drop it.
        # (w:chapStyle/w:chapSep are attributes of w:pgNumType, not sectPr children.)
        captured: list[str] = []
        for tag in (
            "w:bidi", "w:rtlGutter", "w:noEndnote",
            "w:paperSrc", "w:printerSettings",
        ):
            child = el(sect_pr, tag)
            if child is not None:
                try:
                    captured.append(stringify_verbatim(child))
                except Exception:
                    pass  # verbatim capture is cosmetic - never block import
        if grid_el is not None and section_doc_grid is None:
            try:
                captured.append(stringify_verbatim(grid_el))
            except Exception:
                pass  # verbatim capture is cosmetic - never block import
        if captured:
            props["section_extra_xml"] = tuple(captured)
    out = IRParaProps(**props)
    if len(_PARA_PROPS_MEMO) >= _PARA_PROPS_MEMO_MAX:
        _PARA_PROPS_MEMO.clear()
    _PARA_PROPS_MEMO[sig] = out
    return out


def decode_line_numbering(ln_num_type: XmlNode | None) -> IRLineNumbering | None:
    """
    Returns ``None`` when the element is absent so callers can leave the section
    unnumbered.
    """
    if ln_num_type is None:
        return None
    out: dict[str, Any] = {}
    count_by = num_attr(ln_num_type, "w:countBy")
    if count_by is not None:
        out["count_by"] = int(count_by)
    start = num_attr(ln_num_type, "w:start")
    if start is not None:
        out["start"] = int(start)
    distance = num_attr(ln_num_type, "w:distance")
    if distance is not None:
        out["distance_twips"] = distance
    restart = attr(ln_num_type, "w:restart")
    if restart in ("continuous", "newPage", "newSection"):
        out["restart"] = cast(
            Literal["continuous", "newPage", "newSection"], restart
        )
    return IRLineNumbering(**out)


_DOC_GRID_TYPES: Final[tuple[str, ...]] = ("default", "lines", "linesAndChars", "snapToGrid")


def decode_doc_grid(element: XmlNode | None) -> IRDocGrid | None:
    """
    Typed decode of a ``w:docGrid`` element. Returns ``None`` when the element
    is absent - and also when it is present but not decodable (an unknown
    ST_DocGrid ``w:type`` spelling, or a ``w:linePitch``/``w:charSpace`` that
    does not parse as a number). Callers keep the raw subtree as a verbatim
    extra child in the undecodable case, so no file content is dropped.
    """
    if element is None:
        return None
    raw_type = attr(element, "w:type")
    if raw_type is None:
        grid_type: Literal["default", "lines", "linesAndChars", "snapToGrid"] = "default"
    elif raw_type in _DOC_GRID_TYPES:
        grid_type = cast(
            Literal["default", "lines", "linesAndChars", "snapToGrid"], raw_type
        )
    else:
        return None
    line_pitch = num_attr(element, "w:linePitch")
    if attr(element, "w:linePitch") is not None and line_pitch is None:
        return None
    char_space = num_attr(element, "w:charSpace")
    if attr(element, "w:charSpace") is not None and char_space is None:
        return None
    return IRDocGrid(
        type=grid_type,
        line_pitch_twips=line_pitch,
        char_space_twips=char_space,
        present=True,
    )
