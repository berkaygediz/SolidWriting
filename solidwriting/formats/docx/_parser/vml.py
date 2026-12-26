# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Legacy VML picture, shape, and watermark parsing for the DOCX parser."""

from __future__ import annotations

import re
from typing import Any

from unified_libs.xml.emitter import stringify_verbatim
from unified_libs.xml.entities import xml_trim

from solidwriting.formats.docx._parser.shapes import fresh_block_container
from solidwriting.formats.docx._parser.state import (
    _RE_VML_LEN,
    _RE_VML_SPT,
    _WS_RUN,
    ParseCtx,
)
from solidwriting.formats.docx.types import (
    IRAnchorFloat,
    IRInline,
    IRInlineImage,
    IRInlinePict,
    IRInlineShape,
    IRShapeFillNone,
    IRShapeFillSolid,
    IRShapeStrokeNone,
    IRShapeStrokeSolid,
    IRWatermark,
)
from solidwriting.formats.docx.units import _round_half_up
from solidwriting.formats.docx.xml import XmlNode, _parse_number, attr, children, find_deep


def parse_vml_pict(pict: XmlNode, ctx: ParseCtx) -> IRInline | None:
    """
    Legacy VML (w:pict). Two flavours: a picture (v:shape → v:imagedata r:id,
    checked first) and a drawn shape / text box, mapped read-only into the SAME
    ``kind:"shape"`` IR the DrawingML wps path emits.
    """
    imagedata = find_deep(pict, "v:imagedata")
    rel_id = attr(imagedata, "r:id") if imagedata is not None else None
    if rel_id:
        shape = find_deep(pict, "v:shape")
        style = vml_style(shape)
        # OOXML's picture watermark (Design > Watermark, id WordPictureWatermark…)
        # is position:absolute in the header, centred in the margin frame and
        # z-indexed behind the text. Anchor it: an absolute anchor contributes
        # no flow height (height 0 downstream), so the body keeps its top
        # margin exactly as OOXML lays it out instead of being pushed under the
        # full-page picture.
        absolute = style.get("position", "").strip().lower() == "absolute"
        kwargs: dict[str, Any] = {"rel_id": rel_id, "anchored": absolute}
        if absolute:
            kwargs["anchor_float"] = IRAnchorFloat(
                behind=style.get("z-index", "0").strip().lstrip("-").isdecimal()
                and int(style.get("z-index", "0") or 0) < 0,
                offset_x_emu=0.0,
                offset_y_emu=0.0,
                rel_from_h="margin",
                rel_from_v="margin",
                decorative=None,
            )
            if (
                style.get("mso-position-horizontal", "").strip().lower() == "center"
            ):
                kwargs["anchor_align"] = "center"
            # OOXML centres a picture watermark inside the MARGIN frame
            # vertically too (mso-position-vertical:center relative:margin) -
            # for a full-page picture that lands at the page top (COM reports
            # Top = -999995 = wdShapeCenter), not at the header distance.
            if style.get("mso-position-vertical", "").strip().lower() == "center":
                kwargs["anchor_valign"] = "center"
        w = vml_length_to_emu(style.get("width"))
        if w is not None:
            kwargs["width_emu"] = w
        h = vml_length_to_emu(style.get("height"))
        if h is not None:
            kwargs["height_emu"] = h
        return IRInlineImage(**kwargs)
    # OOXML's horizontal rule (Insert > Horizontal Line, and the rule one gets
    # from typing "---" + Enter) is a VML picture of a zero-width v:shape
    # family element marked o:hr="t". The model has no inline VML shape flow, so
    # the element round-trips VERBATIM in a zero-width Run (CharStyle.pict_xml)
    # rather than dissolving into a full-width shape block. Not rendered.
    hr = None
    for tag in ("v:rect", "v:roundrect", "v:oval", "v:line", "v:shape"):
        hr = find_deep(pict, tag)
        if hr is not None:
            break
    if hr is not None and vml_bool(attr(hr, "o:hr")) is True:
        try:
            raw = stringify_verbatim(pict)
            ctx.warnings.add(
                "vml-horizontal-rule-unsupported",
                "A VML horizontal rule was preserved verbatim (it round-trips) "
                "but is not rendered and its size/color are not modeled.",
            )
            return IRInlinePict(xml=raw)
        except Exception:
            ctx.warnings.add(
                "pict-skipped",
                "A VML horizontal rule whose XML could not be captured was skipped.",
            )
            return None
    # OOXML's text watermark (Design > Watermark) is document-wide, not a body
    # shape: capture it on the ctx (hoisted out of the block stream) and emit NO
    # block for it, so it is re-emitted as a VML shape in the headers on export.
    wm = vml_watermark(pict)
    if wm is not None:
        if ctx.watermark is None:
            ctx.watermark = wm
        return None
    shape_inline = parse_vml_shape(pict, ctx)
    if shape_inline is not None:
        return shape_inline
    # Neither a picture nor a recognized drawn shape - the pict carries content
    # we don't model (WordArt, an unplaceable group, an OLE preview, …).
    ctx.warnings.add(
        "pict-skipped",
        "A legacy VML drawing that isn't a picture or a recognized shape was skipped.",
    )
    return None


def vml_style(node: XmlNode | None) -> dict[str, str]:
    """
    Parse a VML ``style="k:v;…"`` declaration list into a lookup
    (keys lower-cased).
    """
    raw = ""
    if node is not None:
        style = attr(node, "style")
        raw = "" if style is None else style
    out: dict[str, str] = {}
    for decl in raw.split(";"):
        i = decl.find(":")
        if i < 0:
            continue
        k = decl[:i].strip().lower()
        if k:
            out[k] = decl[i + 1 :].strip()
    return out


EMU_PER = {
    "pt": 12700.0,
    "px": 9525.0,
    "in": 914400.0,
    "cm": 360000.0,
    "mm": 36000.0,
    "pc": 152400.0,
}


def vml_length_to_emu(raw: str | None) -> float | None:
    """
    A VML length ("72pt", "1in", "96px", ".5cm", bare number) → EMU. Bare
    numbers default to points - the unit OOXML emits for w:pict style
    width/height.
    """
    if raw is None:
        return None
    m = _RE_VML_LEN.fullmatch(xml_trim(raw))
    if m is None:
        return None
    n = _parse_number(m.group(1))
    if n is None:
        return None
    unit = m.group(2)
    factor = EMU_PER["pt"] if unit is None else EMU_PER[unit]
    return float(_round_half_up(n * factor))


VML_NAMED_COLORS = {
    "black": "000000",
    "white": "ffffff",
    "red": "ff0000",
    "green": "008000",
    "lime": "00ff00",
    "blue": "0000ff",
    "yellow": "ffff00",
    "gray": "808080",
    "grey": "808080",
    "silver": "c0c0c0",
}

_RE_VML_WS_SPLIT = re.compile(_WS_RUN)


def vml_color(raw: str | None) -> str | None:
    """
    A VML colour attribute → ``"#rrggbb"``. Accepts "#RRGGBB", "#RGB", a named
    colour, and OOXML's "#rrggbb [theme-index]" form (leading token).
    """
    if raw is None:
        return None
    parts = _RE_VML_WS_SPLIT.split(xml_trim(raw))
    tok = parts[0] if parts else ""
    if not tok:
        return None
    named = VML_NAMED_COLORS.get(tok.lower())
    hex_str = tok[1:] if tok.startswith("#") else named
    if not hex_str:
        return None
    if len(hex_str) == 3:
        hex_str = "".join(c + c for c in hex_str)
    if re.fullmatch(r"[0-9a-fA-F]{6}", hex_str):
        return f"#{hex_str.lower()}"
    return None


def vml_bool(raw: str | None) -> bool | None:
    """
    VML accepts several spellings: t/true/1/yes/on ⇒ True; f/false/0/no/off ⇒
    False; anything else (incl. absent) ⇒ ``None`` (leave the caller's default).
    """
    if raw is None:
        return None
    v = xml_trim(raw).lower()
    if v in ("t", "true", "1", "yes", "on"):
        return True
    if v in ("f", "false", "0", "no", "off"):
        return False
    return None


def _vml_style_value(style: str, key: str) -> str | None:
    """A single ``k:v`` lookup in a raw VML ``style`` string (case-insensitive key)."""
    for decl in style.split(";"):
        i = decl.find(":")
        if i < 0:
            continue
        if decl[:i].strip().lower() == key:
            return decl[i + 1 :].strip()
    return None


def _vml_fraction(raw: str | None) -> float | None:
    """
    A VML fraction (``opacity``): a number, a percentage, or 65536ths with an
    ``f`` suffix; clamped to 0..1.
    """
    if raw is None:
        return None
    v = xml_trim(raw)
    try:
        if v.endswith("f"):
            n = float(v[:-1].strip()) / 65536.0
        elif v.endswith("%"):
            n = float(v[:-1].strip()) / 100.0
        else:
            n = float(v)
    except ValueError:
        return None
    if n != n:  # NaN
        return None
    return max(0.0, min(1.0, n))


def vml_watermark(pict: XmlNode) -> IRWatermark | None:
    """
    OOXML's text watermark (Design > Watermark): a VML shape in a header whose
    ``v:textpath`` draws its ``string`` as text (ECMA-376 Part 4). Only OOXML's
    own watermark shape counts - its ``id`` is ``PowerPlusWaterMarkObject*``, or
    the shape is placed absolutely and centred both ways. Other header WordArt
    (a logo, a title) is NOT a watermark and returns ``None``.
    """
    shape = find_deep(pict, "v:shape")
    if shape is None:
        return None
    tp = find_deep(shape, "v:textpath")
    if tp is None:
        return None
    if vml_bool(attr(tp, "on")) is False:
        return None
    style = attr(shape, "style") or ""
    sid = attr(shape, "id") or ""
    word = sid.startswith("PowerPlusWaterMarkObject")

    def centred(key: str) -> bool:
        v = _vml_style_value(style, key)
        return v is not None and v.lower() == "center"

    placed = (
        (_vml_style_value(style, "position") or "").lower() == "absolute"
        and centred("mso-position-horizontal")
        and centred("mso-position-vertical")
    )
    if not word and not placed:
        return None
    text_raw = attr(tp, "string") or ""
    text = text_raw[:200]
    if not text.strip():
        return None
    # The textpath's font-family, unquoted; blank falls back to the default.
    tstyle = attr(tp, "style") or ""
    font = (_vml_style_value(tstyle, "font-family") or "").strip("'\" \t\r\n")
    if not font:
        font = "Calibri"
    color = vml_color(attr(shape, "fillcolor")) or "#c0c0c0"
    fill = find_deep(shape, "v:fill")
    opacity = _vml_fraction(attr(fill, "opacity") if fill is not None else None)
    # Diagonal = the shape is turned (rotation present and non-zero).
    rot = _vml_style_value(style, "rotation") or ""
    if rot.endswith("fd"):
        try:
            deg = float(rot[:-2].strip()) / 65536.0
        except ValueError:
            deg = 0.0
    else:
        try:
            deg = float(rot) if rot else 0.0
        except ValueError:
            deg = 0.0
    return IRWatermark(
        text=text,
        font=font[:100],
        color_hex=color,
        diagonal=deg != 0.0,
        semitransparent=(opacity is not None and opacity < 1.0),
    )


VML_SPT_PRESET = {
    "1": "rect",
    "2": "roundRect",
    "3": "ellipse",
    "4": "diamond",
    "5": "triangle",
    "6": "triangle",
    "13": "rightArrow",
    "20": "line",
    "21": "roundRect",      # plaque -> nearest rounded box
    "23": "ellipse",        # donut -> nearest ellipse
    "32": "line",           # straight connector -> corner-to-corner line
    "66": "leftArrow",
    "67": "downArrow",
    "68": "upArrow",
    "74": "heart",
    "93": "rightArrow",     # striped -> nearest right arrow
    "94": "rightArrow",     # notched -> nearest right arrow
    "110": "diamond",       # flowchart decision -> nearest diamond
    "116": "roundRect",     # flowchart terminator -> nearest rounded box
    "120": "ellipse",       # flowchart connector -> nearest ellipse
    "176": "roundRect",     # flowchart alternate process -> nearest rounded box
    "187": "star5",         # four-point -> nearest five-point star
    "202": "rect",  # text box
}


def vml_element_preset(tag_name: str) -> str | None:
    """
    The DrawingML preset for a concrete VML element tag (rect/oval/line/…).
    """
    return {
        "v:rect": "rect",
        "v:roundrect": "roundRect",
        "v:oval": "ellipse",
        "v:line": "line",
    }.get(tag_name)


VML_SHAPE_TAGS = frozenset({"v:rect", "v:roundrect", "v:oval", "v:line", "v:shape"})


def count_vml_shapes(node: XmlNode) -> int:
    """
    Count the drawn VML shapes anywhere under a node. >1 means a group
    (v:group) or several shapes share one w:pict - we only import the first.
    """
    n = 0
    for c in children(node):
        if c.tagName in VML_SHAPE_TAGS:
            n += 1
        n += count_vml_shapes(c)
    return n


def vml_point(raw: str | None) -> tuple[float, float] | None:
    if raw is None:
        return None
    parts = raw.split(",")
    if len(parts) != 2:
        return None
    x = vml_length_to_emu(parts[0])
    y = vml_length_to_emu(parts[1])
    return None if (x is None or y is None) else (x, y)


def parse_vml_shape(pict: XmlNode, ctx: ParseCtx) -> IRInlineShape | None:
    """
    Parse the first recognized VML drawn shape / text box in a w:pict into the
    shared ``kind:"shape"`` IR (geometry + fill + stroke + size + text body).
    Legacy float positioning (w10:wrap / absolute style) is NOT modelled - the
    shape lands in the text flow, matching the read-only scope.
    """
    # Prefer a concrete primitive; fall back to a generic v:shape (text boxes,
    # typed shapes). A v:shapetype is only a template - never a drawn instance.
    node: XmlNode | None = None
    for tag in ("v:rect", "v:roundrect", "v:oval", "v:line", "v:shape"):
        node = find_deep(pict, tag)
        if node is not None:
            break
    if node is None:
        return None
    if vml_bool(attr(node, "o:hr")) is True:
        ctx.warnings.add(
            "vml-horizontal-rule-unsupported",
            "A VML horizontal rule cannot be rendered or preserved accurately.",
        )
    # A group (or several shapes in one w:pict) flattens to just the first -
    # the model has no VML group container.
    if count_vml_shapes(pict) > 1:
        ctx.warnings.add(
            "vml-group-flattened",
            "A VML shape group (or multiple VML shapes in one drawing) was"
            " found; only the first shape was imported.",
        )

    preset = vml_element_preset(node.tagName)
    if preset is None:
        # v:shape - resolve the MSO shape type from @o:spt, else the `_tNNN`
        # suffix of its @type shapetype reference (OOXML encodes the spt there).
        spt = attr(node, "o:spt")
        if spt is None:
            # The shapetype the shape is drawn from carries the spt too.
            st = find_deep(pict, "v:shapetype")
            spt = attr(st, "o:spt") if st is not None else None
        if spt is None:
            type_ref = attr(node, "type")
            m = None if type_ref is None else _RE_VML_SPT.search(type_ref)
            spt = m.group(1) if m else None
        # Nearest-shape fallback: reads every MSOSPT number as the
        # closest shape it can draw; anything unlisted (freeform, WordArt,
        # picture frame, out-of-range) stays a rectangle box.
        preset = VML_SPT_PRESET.get(spt, "rect") if spt is not None else "rect"

    kwargs: dict[str, Any] = {"preset": preset}
    style = vml_style(node)
    width_emu = vml_length_to_emu(style.get("width"))
    height_emu = vml_length_to_emu(style.get("height"))
    if node.tagName == "v:line":
        # A line's box comes from its from/to endpoints; keep a small floor on
        # the degenerate axis of a horizontal/vertical line so the box stays
        # selectable.
        frm = vml_point(attr(node, "from")) or (0.0, 0.0)
        to = vml_point(attr(node, "to")) or (0.0, 0.0)
        if width_emu is None:
            width_emu = max(abs(to[0] - frm[0]), EMU_PER["pt"])
        if height_emu is None:
            height_emu = max(abs(to[1] - frm[1]), EMU_PER["pt"])
    if width_emu is not None:
        kwargs["width_emu"] = width_emu
    if height_emu is not None:
        kwargs["height_emu"] = height_emu

    # Fill: filled off (f/false/0/no/off) ⇒ no fill; else fillcolor (default
    # fill left to the model - VML's default fill is white, which the model
    # draws too).
    fill_color = vml_color(attr(node, "fillcolor"))
    if vml_bool(attr(node, "filled")) is False:
        kwargs["fill"] = IRShapeFillNone()
    elif fill_color:
        kwargs["fill"] = IRShapeFillSolid(color=fill_color)

    # Stroke: stroked off ⇒ no outline; otherwise VML shapes are stroked by
    # default - synthesize the default black 0.75pt border when the markup
    # omits both colour and weight (a bare shape still shows an outline).
    stroke_color = vml_color(attr(node, "strokecolor"))
    stroke_weight_emu = vml_length_to_emu(attr(node, "strokeweight"))
    if vml_bool(attr(node, "stroked")) is False:
        kwargs["stroke"] = IRShapeStrokeNone()
    else:
        kwargs["stroke"] = IRShapeStrokeSolid(
            color="#000000" if stroke_color is None else stroke_color,
            width_pt=(
                0.75
                if stroke_weight_emu is None
                else stroke_weight_emu / EMU_PER["pt"]
            ),
        )

    # Text box body: v:textbox → w:txbxContent (a paragraph flow). Parse it as
    # a fresh block container - mirrors parseShapeWsp.
    txbx_content = find_deep(node, "w:txbxContent")
    if txbx_content is None:
        txbx_content = find_deep(pict, "w:txbxContent")
    if txbx_content is not None:
        text_blocks = fresh_block_container(txbx_content, ctx)
        if text_blocks:
            kwargs["text"] = text_blocks
    return IRInlineShape(**kwargs)
