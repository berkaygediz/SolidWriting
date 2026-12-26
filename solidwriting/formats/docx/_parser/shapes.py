# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DrawingML shape, custom-geometry, text-box, and grouped-shape parsing for the DOCX parser."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from unified_libs.xml.emitter import stringify_verbatim

from solidwriting.formats.docx._parser.anchors import parse_anchor_props
from solidwriting.formats.docx._parser.state import _RE_GD_FMLA, ParseCtx
from solidwriting.formats.docx.theme import outline_width_emu, theme_color
from solidwriting.formats.docx.types import (
    IRBlock,
    IRInlineShape,
    IRShapeChild,
    IRShapeFill,
    IRShapeFillNone,
    IRShapeFillSolid,
    IRShapeGroup,
    IRShapeStroke,
    IRShapeStrokeNone,
    IRShapeStrokeSolid,
)
from solidwriting.formats.docx.xml import (
    XmlNode,
    _parse_number,
    attr,
    children,
    el,
    els,
    num_attr,
)
from solidwriting.model.document import (
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
)


def parse_cust_geom(cust_geom: XmlNode, ctx: ParseCtx) -> ShapePath | None:
    """
    a:custGeom → a:pathLst/a:path into a normalized (0-1) ShapePath. Point
    coords are divided by the a:path @w/@h design space so the model path is
    box-independent. Unmodeled commands (a:arcTo / a:quadBezTo), malformed
    segments, and any a:path beyond the first are dropped - but never silently:
    a ``custom-path-simplified`` warning fires (warn-don't-drop contract).
    """
    path_lst = el(cust_geom, "a:pathLst")
    paths = els(path_lst, "a:path") if path_lst is not None else ()
    if not paths:
        return None
    path = paths[0]
    # Extra sub-paths (a:pathLst with >1 a:path) collapse to the first.
    simplified = len(paths) > 1
    w_n = num_attr(path, "w")
    h_n = num_attr(path, "h")
    w = 0.0 if w_n is None else w_n
    h = 0.0 if h_n is None else h_n
    if w <= 0 or h <= 0:
        return None  # no design space to normalize against

    def pt_of(node: XmlNode) -> tuple[float, float]:
        x_n = num_attr(node, "x")
        y_n = num_attr(node, "y")
        return ((0.0 if x_n is None else x_n) / w, (0.0 if y_n is None else y_n) / h)

    segments: list[Any] = []
    for cmd in children(path):
        tag = cmd.tagName
        if tag == "a:moveTo":
            p = el(cmd, "a:pt")
            if p is not None:
                x, y = pt_of(p)
                segments.append(PathMoveTo(x=x, y=y))
            else:
                simplified = True
        elif tag == "a:lnTo":
            p = el(cmd, "a:pt")
            if p is not None:
                x, y = pt_of(p)
                segments.append(PathLineTo(x=x, y=y))
            else:
                simplified = True
        elif tag == "a:cubicBezTo":
            pts = els(cmd, "a:pt")
            if len(pts) == 3:
                c1x, c1y = pt_of(pts[0])
                c2x, c2y = pt_of(pts[1])
                ex, ey = pt_of(pts[2])
                segments.append(
                    PathCubicBezierTo(x1=c1x, y1=c1y, x2=c2x, y2=c2y, x=ex, y=ey)
                )
            else:
                simplified = True  # a cubic needs exactly 3 points
        elif tag == "a:close":
            segments.append(PathClose())
        else:
            # a:arcTo / a:quadBezTo or any other command we can't represent.
            simplified = True
    if simplified:
        ctx.warnings.add(
            "custom-path-simplified",
            "A freeform shape's custom geometry used path commands we don't"
            " model (arcs, quadratic Béziers, malformed segments, or multiple"
            " sub-paths) — they were simplified out.",
        )
    return ShapePath(segments=tuple(segments)) if segments else None


@dataclass(frozen=True, slots=True)
class WspCore:
    """
    The geometry/style props shared by a leaf shape and a group member.
    """

    preset: str
    adjust: dict[str, float] | None = None
    custom: ShapePath | None = None
    rotation_deg: float | None = None
    fill: IRShapeFill | None = None
    stroke: IRShapeStroke | None = None
    # Verbatim `<a:gradFill>` / `<a:pattFill>` child of a:spPr. Capture-only;
    # the painter does not render it yet. Mutually exclusive with `fill` -
    # when this is set, `fill` is None.
    fill_extra_xml: str | None = None
    # Verbatim `<a:effectLst>` / `<a:effectDag>` child of a:spPr. Capture-only;
    # no effect rendering yet.
    effect_extra_xml: str | None = None
    # Relationship id of the `<a:blipFill>` picture fill's image part (the
    # `r:embed`/`r:link` on its `a:blip`), when the shape carries one and no
    # solid/none fill was decoded. The mapper resolves it through the media
    # store; the raw rId does not survive re-export.
    fill_image_rel_id: str | None = None
    # True only for the modeled plain `<a:stretch><a:fillRect/></a:stretch>`
    # form, without a source rectangle or tile mode.
    fill_image_stretch: bool = False
    text: tuple[IRBlock, ...] | None = None
    text_vertical_anchor: Literal["t", "ctr", "b"] | None = None
    text_insets_emu: tuple[float | None, float | None, float | None, float | None] | None = None
    # True when wps:bodyPr carries `<a:spAutoFit/>`: the box grows to its text.
    text_auto_fit: bool | None = None
    # True when wps:bodyPr carries wrap='none': the text body never wraps.
    text_wrap_none: bool | None = None


def _is_plain_blip_stretch(blip_fill: XmlNode, blip: XmlNode | None) -> bool:
    """True when ``a:blipFill``/``pic:blipFill`` is a plain uncropped stretch."""
    if blip is None:
        return False
    # Ignore harmless metadata subtrees like <a:extLst><a:ext><a14:useLocalDpi/></a:ext></a:extLst>.
    if any(c.tagName != "a:extLst" for c in children(blip)):
        return False
    if el(blip_fill, "a:tile") is not None:
        return False
    src_rect = el(blip_fill, "a:srcRect")
    if src_rect is not None and any(
        (num_attr(src_rect, side) or 0.0) != 0.0 for side in ("l", "t", "r", "b")
    ):
        return False
    stretch = el(blip_fill, "a:stretch")
    if stretch is None:
        return False
    stretch_children = children(stretch)
    fill_rect = el(stretch, "a:fillRect")
    return (
        len(stretch_children) == 1
        and fill_rect is not None
        and all((num_attr(fill_rect, side) or 0.0) == 0.0 for side in ("l", "t", "r", "b"))
    )


def _parse_group_pic_child(pic: XmlNode, ctx: ParseCtx) -> IRShapeChild | None:
    """Parse a ``pic:pic`` member inside a ``wpg:wgp``/``wpg:grpSp`` group."""
    blip_fill = el(pic, "pic:blipFill")
    if blip_fill is None:
        blip_fill = el(pic, "a:blipFill")
    blip = el(blip_fill, "a:blip") if blip_fill is not None else None
    rel_id = attr(blip, "r:embed") if blip is not None else None
    if rel_id is None and blip is not None:
        rel_id = attr(blip, "r:link")
    if not rel_id:
        return None
    sp_pr = el(pic, "pic:spPr")
    x_e, y_e, cx_e, cy_e = xfrm_rect(sp_pr)
    xfrm = el(sp_pr, "a:xfrm") if sp_pr is not None else None
    rot = num_attr(xfrm, "rot")
    rot_deg = None if (rot is None or rot == 0) else rot / 60000
    prst_geom = el(sp_pr, "a:prstGeom") if sp_pr is not None else None
    preset = attr(prst_geom, "prst") if prst_geom is not None else None
    stroke: IRShapeStroke | None = IRShapeStrokeNone()
    if sp_pr is not None:
        ln = el(sp_pr, "a:ln")
        if ln is not None and el(ln, "a:noFill") is None:
            solid = el(ln, "a:solidFill")
            clr = el(solid, "a:srgbClr") if solid is not None else None
            ln_val = attr(clr, "val") if clr is not None else None
            if ln_val is None and solid is not None:
                scheme = el(solid, "a:schemeClr")
                if scheme is not None and not children(scheme):
                    slot = attr(scheme, "val")
                    ln_val = theme_color(ctx.theme, {
                        "tx1": "dk1", "tx2": "dk2", "bg1": "lt1", "bg2": "lt2",
                    }.get(slot or "", slot or ""))
            if ln_val is not None:
                w_n = outline_width_emu(ln)
                prst_dash = el(ln, "a:prstDash")
                dash = attr(prst_dash, "val") if prst_dash is not None else None
                stroke_kw: dict[str, Any] = {
                    "color": f"#{ln_val}",
                    "width_pt": 1.0 if w_n is None else w_n / 12700,
                }
                if dash:
                    stroke_kw["dash"] = dash
                stroke = IRShapeStrokeSolid(**stroke_kw)
    return IRShapeChild(
        x_emu=x_e,
        y_emu=y_e,
        width_emu=cx_e,
        height_emu=cy_e,
        preset=preset or "rect",
        rotation_deg=rot_deg,
        stroke=stroke,
        fill_image_rel_id=rel_id,
        fill_image_stretch=(
            blip_fill is not None and el(blip_fill, "a:tile") is None
        ),
    )


def parse_wsp_core(wsp: XmlNode, ctx: ParseCtx) -> WspCore | None:
    sp_pr = el(wsp, "wps:spPr")
    prst_geom = el(sp_pr, "a:prstGeom") if sp_pr is not None else None
    prst = attr(prst_geom, "prst") if prst_geom is not None else None
    cust_geom = el(sp_pr, "a:custGeom") if sp_pr is not None else None
    if prst is None and cust_geom is None:
        return None  # no geometry → not a shape we can place
    # A custom geometry has no preset; keep a "rect" fallback so the box maps.
    custom: ShapePath | None = None
    if cust_geom is not None:
        custom = parse_cust_geom(cust_geom, ctx)
    # a:avLst → a:gd @name/@fmla="val N": the parametric adjust handles.
    adjust: dict[str, float] = {}
    av_lst = el(prst_geom, "a:avLst") if prst_geom is not None else None
    if av_lst is not None:
        for gd in els(av_lst, "a:gd"):
            gd_name = attr(gd, "name")
            fmla = attr(gd, "fmla")
            m = None if fmla is None else _RE_GD_FMLA.fullmatch(fmla)
            if gd_name and m:
                n = _parse_number(m.group(1))
                adjust[gd_name] = 0.0 if n is None else n
    # a:xfrm@rot - clockwise rotation in 60000ths of a degree → degrees.
    xfrm = el(sp_pr, "a:xfrm") if sp_pr is not None else None
    rot = num_attr(xfrm, "rot")
    rotation_deg = None if (rot is None or rot == 0) else rot / 60000

    def srgb_val(parent: XmlNode | None) -> str | None:
        if parent is None:
            return None
        solid = el(parent, "a:solidFill")
        clr = el(solid, "a:srgbClr") if solid is not None else None
        return attr(clr, "val") if clr is not None else None

    fill: IRShapeFill | None = None
    stroke: IRShapeStroke | None = None
    fill_extra_xml: str | None = None
    effect_extra_xml: str | None = None
    fill_image_rel_id: str | None = None
    fill_image_stretch = False
    if sp_pr is not None:
        # Fill: spPr's DIRECT solidFill/noFill/blipFill (never descend into a:ln's fill).
        fill_val = srgb_val(sp_pr)
        if fill_val:
            fill = IRShapeFillSolid(color=f"#{fill_val}")
        elif el(sp_pr, "a:noFill") is not None:
            fill = IRShapeFillNone()
        # A picture fill (a:blipFill) is bound to its image relationship only
        # when no solid/none fill was decoded - the same rule the verbatim
        # gradFill/pattFill capture uses. The mapper resolves the relationship
        # through the media store: it captures the bytes (with the
        # shape-fill-picture-captured warning) when they resolve, and drops
        # the fill with the shape-fill-picture-dropped warning when they do
        # not. A modeled fill wins over a picture fill silently, like gradFill.
        blip_fill = el(sp_pr, "a:blipFill")
        if blip_fill is not None and fill is None:
            blip = el(blip_fill, "a:blip")
            rel_id = attr(blip, "r:embed") if blip is not None else None
            if rel_id is None and blip is not None:
                rel_id = attr(blip, "r:link")
            if rel_id:
                fill_image_rel_id = rel_id
                fill_image_stretch = _is_plain_blip_stretch(blip_fill, blip)
            else:
                # Nothing to bind the picture to, so the fill cannot be
                # captured - say so here instead of dropping it silently.
                ctx.warnings.add(
                    "shape-fill-picture-dropped",
                    "A shape picture fill had no embedded image relationship —"
                    " the shape imported without its fill.",
                )
        # Unsupported fills (a:gradFill / a:pattFill): kept VERBATIM so the
        # subtree survives the round trip byte-for-byte; the painter does not
        # render it yet. Only when no solid/none fill was decoded - the model
        # carries exactly one of the two. On a stringify failure fall back to
        # the previous silent-drop behaviour.
        if fill is None:
            for fill_tag in ("a:gradFill", "a:pattFill"):
                extra = el(sp_pr, fill_tag)
                if extra is None:
                    continue
                try:
                    fill_extra_xml = stringify_verbatim(extra)
                except Exception:
                    fill_extra_xml = None
                if fill_extra_xml:
                    break
            else:
                fill_extra_xml = None
        # A text box (wps:cNvSpPr@txBox) with no fill element and no
        # wps:style reference is transparent: OOXML's text-box default is "no
        # fill", while a bare autoshape falls back to the theme's shape fill.
        if fill is None and fill_image_rel_id is None and fill_extra_xml is None:
            cnv_sp_pr = el(wsp, "wps:cNvSpPr")
            boxed = cnv_sp_pr is not None and attr(cnv_sp_pr, "txBox") in ("1", "true", "on")
            if boxed and el(wsp, "wps:style") is None:
                fill = IRShapeFillNone()
        # Effects (a:effectLst / a:effectDag): kept VERBATIM; no effect
        # rendering yet. On a stringify failure fall back to the previous
        # silent-drop behaviour.
        for effect_tag in ("a:effectLst", "a:effectDag"):
            extra_effect = el(sp_pr, effect_tag)
            if extra_effect is None:
                continue
            try:
                effect_extra_xml = stringify_verbatim(extra_effect)
            except Exception:
                effect_extra_xml = None
            if effect_extra_xml:
                break
        else:
            effect_extra_xml = None
        # Outline: a:ln → noFill (no outline) or solidFill (color) with @w
        # (EMU) width and an optional a:prstDash@val dash preset.
        ln = el(sp_pr, "a:ln")
        if ln is not None:
            if el(ln, "a:noFill") is not None:
                stroke = IRShapeStrokeNone()
            else:
                ln_val = srgb_val(ln)
                solid = el(ln, "a:solidFill")
                scheme = el(solid, "a:schemeClr") if solid is not None else None
                if ln_val is None and scheme is not None and not children(scheme):
                    slot = attr(scheme, "val")
                    ln_val = theme_color(ctx.theme, {
                        "tx1": "dk1", "tx2": "dk2", "bg1": "lt1", "bg2": "lt2",
                    }.get(slot or "", slot or ""))
                if ln_val is not None:
                    w_n = outline_width_emu(ln)
                    if w_n is None:
                        style = el(wsp, "wps:style")
                        ref = el(style, "a:lnRef") if style is not None else None
                        idx = num_attr(ref, "idx")
                        widths = ctx.theme.line_widths_emu
                        if idx is not None and 1 <= idx <= len(widths) and idx.is_integer():
                            w_n = widths[int(idx) - 1]
                    stroke_kwargs: dict[str, Any] = {
                        "color": f"#{ln_val}",
                        "width_pt": (1.0 if w_n is None else w_n / 12700),
                    }
                    prst_dash = el(ln, "a:prstDash")
                    dash = attr(prst_dash, "val") if prst_dash is not None else None
                    if dash:
                        stroke_kwargs["dash"] = dash
                    stroke = IRShapeStrokeSolid(**stroke_kwargs)
        # A text box with no a:ln and no wps:style reference has no outline,
        # the same text-box default that makes an unspecifed fill transparent.
        if stroke is None and ln is None:
            cnv_sp_pr = el(wsp, "wps:cNvSpPr")
            boxed = cnv_sp_pr is not None and attr(cnv_sp_pr, "txBox") in ("1", "true", "on")
            if boxed and el(wsp, "wps:style") is None:
                stroke = IRShapeStrokeNone()
    # Text box body: wps:txbx → w:txbxContent holds a block flow (paragraphs).
    # Parse it as a fresh block container (like a table cell) so any surrounding
    # field/control tracking never leaks into the nested paragraphs.
    txbx = el(wsp, "wps:txbx")
    txbx_content = el(txbx, "w:txbxContent") if txbx is not None else None
    text_blocks: tuple[IRBlock, ...] | None = None
    if txbx_content is not None:
        text_blocks = fresh_block_container(txbx_content, ctx)
    text_vertical_anchor: Literal["t", "ctr", "b"] | None = None
    text_insets_emu: tuple[float | None, float | None, float | None, float | None] | None = None
    text_auto_fit: bool | None = None
    text_wrap_none: bool | None = None
    if txbx_content is not None:
        body_pr = el(wsp, "wps:bodyPr")
        if body_pr is not None:
            text_insets_emu = (
                num_attr(body_pr, "lIns"), num_attr(body_pr, "tIns"),
                num_attr(body_pr, "rIns"), num_attr(body_pr, "bIns"),
            )
            if el(body_pr, "a:spAutoFit") is not None:
                text_auto_fit = True
            if attr(body_pr, "wrap") == "none":
                text_wrap_none = True
        anchor = attr(body_pr, "anchor") if body_pr is not None else None
        if anchor is None or anchor == "t":
            text_vertical_anchor = "t"
        elif anchor == "ctr":
            text_vertical_anchor = "ctr"
        elif anchor == "b":
            text_vertical_anchor = "b"
        else:
            ctx.warnings.add(
                "shape-text-anchor-unsupported",
                "A text box has an unsupported vertical anchor; top alignment is used.",
            )
            text_vertical_anchor = "t"
    return WspCore(
        preset="rect" if prst is None else prst,
        adjust=adjust if adjust else None,
        custom=custom,
        rotation_deg=rotation_deg,
        fill=fill,
        stroke=stroke,
        fill_extra_xml=fill_extra_xml,
        effect_extra_xml=effect_extra_xml,
        fill_image_rel_id=fill_image_rel_id,
        fill_image_stretch=fill_image_stretch,
        text=text_blocks,
        text_vertical_anchor=text_vertical_anchor,
        text_insets_emu=text_insets_emu,
        text_auto_fit=text_auto_fit,
        text_wrap_none=text_wrap_none,
    )


def fresh_block_container(container: XmlNode, ctx: ParseCtx) -> tuple[IRBlock, ...] | None:
    from solidwriting.formats.docx._parser.blocks import walk_blocks

    saved_stack = ctx.block_sdt_stack
    saved_track = ctx.track_fields
    ctx.block_sdt_stack = []
    ctx.track_fields = False
    blocks: list[IRBlock] = []
    walk_blocks(children(container), blocks, ctx)
    ctx.block_sdt_stack = saved_stack
    ctx.track_fields = saved_track
    return tuple(blocks) if blocks else None


def parse_shape_wsp(
    wsp: XmlNode, container: XmlNode, anchor: XmlNode | None, ctx: ParseCtx
) -> IRInlineShape | None:
    """
    DrawingML preset shape: wps:wsp → wps:spPr (a:prstGeom, a:solidFill/
    a:noFill, a:ln). Size comes from the container's wp:extent (like an image).
    """
    core = parse_wsp_core(wsp, ctx)
    if core is None:
        return None
    # assigns the extent/anchor/id fields after the literal.
    kwargs: dict[str, Any] = {
        "preset": core.preset,
        "adjust": core.adjust,
        "custom": core.custom,
        "rotation_deg": core.rotation_deg,
        "fill": core.fill,
        "stroke": core.stroke,
        "fill_extra_xml": core.fill_extra_xml,
        "effect_extra_xml": core.effect_extra_xml,
        "fill_image_rel_id": core.fill_image_rel_id,
        "fill_image_stretch": core.fill_image_stretch,
        "text": core.text,
        "text_vertical_anchor": core.text_vertical_anchor,
        "text_insets_emu": core.text_insets_emu,
        "text_auto_fit": core.text_auto_fit,
        "text_wrap_none": core.text_wrap_none,
    }
    extent = el(container, "wp:extent")
    cx = num_attr(extent, "cx")
    if cx is not None:
        kwargs["width_emu"] = cx
    cy = num_attr(extent, "cy")
    if cy is not None:
        kwargs["height_emu"] = cy
    if anchor is not None:
        apply_shape_anchor(kwargs, anchor, ctx)
    apply_drawing_ids(kwargs, container)
    return IRInlineShape(**kwargs)


def xfrm_rect(sp_pr: XmlNode | None) -> tuple[float, float, float | None, float | None]:
    """
    wps:wsp / wpg:grpSp @a:xfrm a:off/a:ext - a group member's local rect in
    the child coordinate space (EMU). Missing extents are distinct from zero.
    """
    xfrm = el(sp_pr, "a:xfrm") if sp_pr is not None else None
    off = el(xfrm, "a:off") if xfrm is not None else None
    ext = el(xfrm, "a:ext") if xfrm is not None else None
    return (
        num_attr(off, "x") or 0.0,
        num_attr(off, "y") or 0.0,
        num_attr(ext, "cx"),
        num_attr(ext, "cy"),
    )


@dataclass(frozen=True, slots=True)
class GroupXfrm:

    off_x: float
    off_y: float
    ext_cx: float
    ext_cy: float
    ch_off_x: float
    ch_off_y: float
    ch_ext_cx: float
    ch_ext_cy: float
    rot_deg: float | None = None


def parse_group_xfrm(wgp: XmlNode) -> GroupXfrm:
    """
    wpg:grpSpPr / a:xfrm - a group's own extent + child coordinate space
    (a:chOff / a:chExt), all in EMU.
    """
    grp_sp_pr = el(wgp, "wpg:grpSpPr")
    xfrm = el(grp_sp_pr, "a:xfrm") if grp_sp_pr is not None else None
    off = el(xfrm, "a:off") if xfrm is not None else None
    ext = el(xfrm, "a:ext") if xfrm is not None else None
    ch_off = el(xfrm, "a:chOff") if xfrm is not None else None
    ch_ext = el(xfrm, "a:chExt") if xfrm is not None else None
    rot = num_attr(xfrm, "rot")
    return GroupXfrm(
        off_x=num_attr(off, "x") or 0.0,
        off_y=num_attr(off, "y") or 0.0,
        ext_cx=num_attr(ext, "cx") or 0.0,
        ext_cy=num_attr(ext, "cy") or 0.0,
        ch_off_x=num_attr(ch_off, "x") or 0.0,
        ch_off_y=num_attr(ch_off, "y") or 0.0,
        ch_ext_cx=num_attr(ch_ext, "cx") or 0.0,
        ch_ext_cy=num_attr(ch_ext, "cy") or 0.0,
        rot_deg=None if (rot is None or rot == 0) else rot / 60000,
    )


def parse_shape_group_data(wgp: XmlNode, ctx: ParseCtx) -> IRShapeGroup | None:
    """
    A grouped-shapes container (wpg:wgp / wpg:grpSp): its child coordinate
    space and its member drawings (leaf wps:wsp shapes and nested wpg:grpSp
    groups). Returns ``None`` when no member has a supported geometry.
    """
    xf = parse_group_xfrm(wgp)
    kids: list[IRShapeChild] = []
    for node in children(wgp):
        if node.tagName == "wps:wsp":
            core = parse_wsp_core(node, ctx)
            if core is None:
                continue
            x_e, y_e, cx_e, cy_e = xfrm_rect(el(node, "wps:spPr"))
            kids.append(
                IRShapeChild(
                    x_emu=x_e,
                    y_emu=y_e,
                    width_emu=cx_e,
                    height_emu=cy_e,
                    preset=core.preset,
                    adjust=core.adjust,
                    custom=core.custom,
                    rotation_deg=core.rotation_deg,
                    fill=core.fill,
                    stroke=core.stroke,
                    fill_extra_xml=core.fill_extra_xml,
                    effect_extra_xml=core.effect_extra_xml,
                    fill_image_rel_id=core.fill_image_rel_id,
                    fill_image_stretch=core.fill_image_stretch,
                    text=core.text,
                    text_vertical_anchor=core.text_vertical_anchor,
                    text_insets_emu=core.text_insets_emu,
                    text_auto_fit=core.text_auto_fit,
                    text_wrap_none=core.text_wrap_none,
                )
            )
        elif node.tagName == "pic:pic":
            pic_child = _parse_group_pic_child(node, ctx)
            if pic_child is not None:
                kids.append(pic_child)
            else:
                ctx.warnings.add(
                    "shape-group-picture-dropped",
                    "A picture inside a grouped drawing could not be resolved —"
                    " the group was imported without it.",
                )
        elif node.tagName == "wpg:grpSp":
            nested = parse_shape_group_data(node, ctx)
            if nested is None:
                continue
            # A nested group's own a:xfrm carries its rect (a:off/a:ext) AND
            # its rotation (a:xfrm@rot) - read both so a rotated nested group
            # round-trips. Its geometry IS the group; a placeholder preset
            # marks it as a (nested) group container for the shape mapper.
            gx = parse_group_xfrm(node)
            kids.append(
                IRShapeChild(
                    x_emu=gx.off_x,
                    y_emu=gx.off_y,
                    width_emu=gx.ext_cx,
                    height_emu=gx.ext_cy,
                    preset="rect",
                    group=nested,
                    rotation_deg=gx.rot_deg,
                )
            )
    if not kids:
        return None
    return IRShapeGroup(
        child_off_x_emu=xf.ch_off_x,
        child_off_y_emu=xf.ch_off_y,
        child_ext_x_emu=xf.ch_ext_cx,
        child_ext_y_emu=xf.ch_ext_cy,
        children=tuple(kids),
    )


def parse_shape_group_drawing(
    wgp: XmlNode, container: XmlNode, anchor: XmlNode | None, ctx: ParseCtx
) -> IRInlineShape | None:
    """
    Top-level grouped shapes: wp:inline|wp:anchor → …/wordprocessingGroup →
    wpg:wgp. The container is a rect box; its preset is a placeholder (never
    painted - the paint layer draws the children when ``group`` is present).
    """
    group = parse_shape_group_data(wgp, ctx)
    if group is None:
        return None
    kwargs: dict[str, Any] = {
        "preset": "rect",
        "group": group,
        "rotation_deg": parse_group_xfrm(wgp).rot_deg,
    }
    extent = el(container, "wp:extent")
    cx = num_attr(extent, "cx")
    if cx is not None:
        kwargs["width_emu"] = cx
    cy = num_attr(extent, "cy")
    if cy is not None:
        kwargs["height_emu"] = cy
    if anchor is not None:
        apply_shape_anchor(kwargs, anchor, ctx)
    apply_drawing_ids(kwargs, container)
    return IRInlineShape(**kwargs)


def apply_shape_anchor(kwargs: dict[str, Any], anchor: XmlNode, ctx: ParseCtx) -> None:
    kwargs["anchored"] = True
    ap = parse_anchor_props(anchor)
    kwargs["anchor_wrap"] = ap.wrap
    if ap.align:
        kwargs["anchor_align"] = ap.align
    if ap.valign:
        kwargs["anchor_valign"] = ap.valign
    if ap.float is not None:
        kwargs["anchor_float"] = ap.float
    elif ap.unsupported:
        ctx.warnings.add(
            "shapes-anchored",
            "Some floating shapes (overlapping or top-and-bottom wrap) were"
            " placed in the text flow.",
        )
    if ap.wrap_xml:
        kwargs["wrap_xml"] = ap.wrap_xml


def apply_drawing_ids(kwargs: dict[str, Any], container: XmlNode) -> None:
    """Copy ``wp14:anchorId``, ``wp14:editId``, and ``wp:docPr/@descr`` from the container."""
    anchor_id = attr(container, "wp14:anchorId")
    if anchor_id:
        kwargs["anchor_id"] = anchor_id
    edit_id = attr(container, "wp14:editId")
    if edit_id:
        kwargs["edit_id"] = edit_id
    doc_pr = el(container, "wp:docPr")
    descr = attr(doc_pr, "descr") if doc_pr is not None else None
    if descr:
        kwargs["alt_text"] = descr
