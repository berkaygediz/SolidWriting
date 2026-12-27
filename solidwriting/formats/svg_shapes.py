# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Convert decoded SVG / SVGZ drawings into grouped vector ``ShapeBlock`` trees."""

from __future__ import annotations

import math
from typing import Literal, cast

from unified_libs.ooxml.shapes import (
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
)
from unified_libs.svg import (
    SvgDrawing,
    SvgEllipse,
    SvgFill,
    SvgLine,
    SvgLinearGradient,
    SvgPath,
    SvgPolygon,
    SvgPolyline,
    SvgRadialGradient,
    SvgRect,
    SvgStroke,
    SvgText,
    parse_svg,
)

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    CharStyle,
    ImageAnchor,
    Paragraph,
    ParaStyle,
    Run,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
)

__all__ = ["svg_to_shape_block"]


def _blend_alpha_over_white(hex_color: str, opacity: float) -> str:
    op = max(0.0, min(1.0, opacity))
    if op >= 0.995 or len(hex_color) != 7 or not hex_color.startswith("#"):
        return hex_color
    r = int(hex_color[1:3], 16)
    g = int(hex_color[3:5], 16)
    b = int(hex_color[5:7], 16)
    ro = round(r * op + 255.0 * (1.0 - op))
    go = round(g * op + 255.0 * (1.0 - op))
    bo = round(b * op + 255.0 * (1.0 - op))
    return f"#{ro:02x}{go:02x}{bo:02x}"


def _grad_fill_xml(fill: SvgFill, eff_opacity: float) -> str | None:
    grad = fill.gradient
    if grad is None or not grad.stops:
        return None
    gs_parts: list[str] = []
    for st in grad.stops:
        pos = max(0, min(100000, round(st.offset * 100000)))
        col = st.color.lstrip("#").upper()
        alpha_val = max(0, min(100000, round(st.opacity * fill.opacity * eff_opacity * 100000)))
        alpha_xml = f'<a:alpha val="{alpha_val}"/>' if alpha_val < 100000 else ""
        gs_parts.append(
            f'<a:gs pos="{pos}"><a:srgbClr val="{col}">{alpha_xml}</a:srgbClr></a:gs>'
        )
    gs_lst = f"<a:gsLst>{''.join(gs_parts)}</a:gsLst>"
    if isinstance(grad, SvgLinearGradient):
        ang_deg = math.degrees(math.atan2(grad.y2 - grad.y1, grad.x2 - grad.x1)) % 360.0
        ang_val = round(ang_deg * 60000)
        return f'<a:gradFill>{gs_lst}<a:lin ang="{ang_val}" scaled="1"/></a:gradFill>'
    if isinstance(grad, SvgRadialGradient):
        return f'<a:gradFill>{gs_lst}<a:path path="circle"/></a:gradFill>'
    return None


def _map_fill(fill: SvgFill | None, eff_opacity: float) -> tuple[
    ShapeFillSolid | ShapeFillNone, str | None
]:
    if fill is None:
        return ShapeFillNone(), None
    op = max(0.0, min(1.0, fill.opacity * eff_opacity))
    if op <= 0.005:
        return ShapeFillNone(), None
    if fill.gradient is not None and fill.gradient.stops:
        gxml = _grad_fill_xml(fill, eff_opacity)
        fallback = _blend_alpha_over_white(fill.gradient.stops[0].color, op)
        return ShapeFillSolid(color=fallback), gxml
    if fill.color is None:
        return ShapeFillNone(), None
    return ShapeFillSolid(color=_blend_alpha_over_white(fill.color, op)), None


def _map_stroke(
    stroke: SvgStroke | None, scale: float, eff_opacity: float
) -> ShapeStrokeSolid | ShapeStrokeNone:
    if stroke is None:
        return ShapeStrokeNone()
    op = max(0.0, min(1.0, stroke.opacity * eff_opacity))
    if op <= 0.005:
        return ShapeStrokeNone()
    width_pt = max(0.25, min(24.0, stroke.width * scale * 0.75))
    dash: Literal["solid", "dash", "dot", "dashDot", "lgDash"] | None = None
    if stroke.dash:
        if len(stroke.dash) >= 4:
            dash = "dashDot"
        elif stroke.dash[0] <= stroke.width * 1.5:
            dash = "dot"
        else:
            dash = "dash"
    return ShapeStrokeSolid(
        color=_blend_alpha_over_white(stroke.color, op),
        width_pt=round(width_pt, 2),
        dash=dash,
    )


def _bbox(pts: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def svg_to_shape_block(
    block_id: str,
    data: bytes | str,
    width_px: float,
    height_px: float,
    *,
    align: Literal["left", "center", "right"] = "left",
    wrap: Literal["square", "block"] | None = "block",
    anchor: ImageAnchor | None = None,
) -> ShapeBlock | None:
    """Decode SVG/SVGZ bytes into a grouped vector :class:`ShapeBlock`."""
    drawing = parse_svg(data)
    if drawing is None or not drawing.primitives:
        return None
    return _drawing_to_shape(
        block_id,
        drawing,
        width_px,
        height_px,
        align=align,
        wrap=wrap,
        anchor=anchor,
    )


def _drawing_to_shape(
    block_id: str,
    drawing: SvgDrawing,
    width_px: float,
    height_px: float,
    *,
    align: Literal["left", "center", "right"] = "left",
    wrap: Literal["square", "block"] | None = "block",
    anchor: ImageAnchor | None = None,
) -> ShapeBlock | None:
    src_w = max(abs(drawing.width), 1.0)
    src_h = max(abs(drawing.height), 1.0)
    dst_w = max(width_px, 1.0)
    dst_h = max(height_px, 1.0)
    # Preserve aspect ratio centered in the destination box (SVG meet semantics).
    scale = min(dst_w / src_w, dst_h / src_h)
    pad_x = (dst_w - src_w * scale) * 0.5
    pad_y = (dst_h - src_h * scale) * 0.5
    ox = drawing.view_x
    oy = drawing.view_y

    def mx(v: float) -> float:
        return (v - ox) * scale + pad_x

    def my(v: float) -> float:
        return (v - oy) * scale + pad_y

    children: list[ShapeGroupChild] = []
    cid = 0

    def next_id() -> str:
        nonlocal cid
        cid += 1
        return f"{block_id}_s{cid}"

    for prim in drawing.primitives:
        if isinstance(prim, SvgRect):
            x = mx(prim.x)
            y = my(prim.y)
            w = max(prim.width * scale, 0.5)
            h = max(prim.height * scale, 0.5)
            fill, fill_xml = _map_fill(prim.fill, prim.opacity)
            stroke = _map_stroke(prim.stroke, scale, prim.opacity)
            preset: Literal["rect", "roundRect"] = (
                "roundRect" if (prim.rx > 0.25 or prim.ry > 0.25) else "rect"
            )
            children.append(
                ShapeGroupChild(
                    x_px=round(x, 2),
                    y_px=round(y, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=ShapeGeometry(preset=preset),
                        width_px=round(w, 2),
                        height_px=round(h, 2),
                        align="left",
                        fill=fill,
                        stroke=stroke,
                        fill_extra_xml=fill_xml,
                    ),
                )
            )
        elif isinstance(prim, SvgEllipse):
            x = mx(prim.cx - prim.rx)
            y = my(prim.cy - prim.ry)
            w = max(prim.rx * 2.0 * scale, 0.5)
            h = max(prim.ry * 2.0 * scale, 0.5)
            fill, fill_xml = _map_fill(prim.fill, prim.opacity)
            stroke = _map_stroke(prim.stroke, scale, prim.opacity)
            children.append(
                ShapeGroupChild(
                    x_px=round(x, 2),
                    y_px=round(y, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=ShapeGeometry(preset="ellipse"),
                        width_px=round(w, 2),
                        height_px=round(h, 2),
                        align="left",
                        fill=fill,
                        stroke=stroke,
                        fill_extra_xml=fill_xml,
                    ),
                )
            )
        elif isinstance(prim, SvgLine):
            p1 = (mx(prim.x1), my(prim.y1))
            p2 = (mx(prim.x2), my(prim.y2))
            x0, y0, x1, y1 = _bbox([p1, p2])
            bw = max(x1 - x0, 1.0)
            bh = max(y1 - y0, 1.0)
            segs: list[PathMoveTo | PathLineTo | PathCubicBezierTo | PathClose] = [
                PathMoveTo((p1[0] - x0) / bw, (p1[1] - y0) / bh),
                PathLineTo((p2[0] - x0) / bw, (p2[1] - y0) / bh),
            ]
            children.append(
                ShapeGroupChild(
                    x_px=round(x0, 2),
                    y_px=round(y0, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=ShapeGeometry(
                            preset="rect", custom=ShapePath(segments=tuple(segs))
                        ),
                        width_px=round(bw, 2),
                        height_px=round(bh, 2),
                        align="left",
                        fill=ShapeFillNone(),
                        stroke=_map_stroke(prim.stroke, scale, prim.opacity),
                    ),
                )
            )
        elif isinstance(prim, (SvgPolyline, SvgPolygon)):
            if len(prim.points) < 2:
                continue
            pts = [(mx(px), my(py)) for px, py in prim.points]
            x0, y0, x1, y1 = _bbox(pts)
            bw = max(x1 - x0, 1.0)
            bh = max(y1 - y0, 1.0)
            segs = [PathMoveTo((pts[0][0] - x0) / bw, (pts[0][1] - y0) / bh)]
            for px, py in pts[1:]:
                segs.append(PathLineTo((px - x0) / bw, (py - y0) / bh))
            if isinstance(prim, SvgPolygon):
                segs.append(PathClose())
            fill, fill_xml = _map_fill(prim.fill, prim.opacity)
            stroke = _map_stroke(prim.stroke, scale, prim.opacity)
            children.append(
                ShapeGroupChild(
                    x_px=round(x0, 2),
                    y_px=round(y0, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=ShapeGeometry(
                            preset="rect", custom=ShapePath(segments=tuple(segs))
                        ),
                        width_px=round(bw, 2),
                        height_px=round(bh, 2),
                        align="left",
                        fill=fill,
                        stroke=stroke,
                        fill_extra_xml=fill_xml,
                    ),
                )
            )
        elif isinstance(prim, SvgPath):
            coords_xy: list[tuple[float, float]] = []
            for op in prim.ops:
                for idx in range(0, len(op.coords) - 1, 2):
                    coords_xy.append((mx(op.coords[idx]), my(op.coords[idx + 1])))
            if len(coords_xy) < 2:
                continue
            x0, y0, x1, y1 = _bbox(coords_xy)
            bw = max(x1 - x0, 1.0)
            bh = max(y1 - y0, 1.0)
            segs = []
            for op in prim.ops:
                if op.kind == "M" and len(op.coords) >= 2:
                    segs.append(
                        PathMoveTo((mx(op.coords[0]) - x0) / bw, (my(op.coords[1]) - y0) / bh)
                    )
                elif op.kind == "L" and len(op.coords) >= 2:
                    segs.append(
                        PathLineTo((mx(op.coords[0]) - x0) / bw, (my(op.coords[1]) - y0) / bh)
                    )
                elif op.kind == "C" and len(op.coords) >= 6:
                    segs.append(
                        PathCubicBezierTo(
                            (mx(op.coords[0]) - x0) / bw,
                            (my(op.coords[1]) - y0) / bh,
                            (mx(op.coords[2]) - x0) / bw,
                            (my(op.coords[3]) - y0) / bh,
                            (mx(op.coords[4]) - x0) / bw,
                            (my(op.coords[5]) - y0) / bh,
                        )
                    )
                elif op.kind == "Z":
                    segs.append(PathClose())
            if not segs:
                continue
            fill, fill_xml = _map_fill(prim.fill, prim.opacity)
            stroke = _map_stroke(prim.stroke, scale, prim.opacity)
            children.append(
                ShapeGroupChild(
                    x_px=round(x0, 2),
                    y_px=round(y0, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=ShapeGeometry(
                            preset="rect", custom=ShapePath(segments=tuple(segs))
                        ),
                        width_px=round(bw, 2),
                        height_px=round(bh, 2),
                        align="left",
                        fill=fill,
                        stroke=stroke,
                        fill_extra_xml=fill_xml,
                    ),
                )
            )
        elif isinstance(prim, SvgText):
            fsize = max(4.0, prim.font_size * scale)
            est_w = max(fsize * 2.0, len(prim.text) * fsize * 0.65 + 4.0)
            est_h = fsize * 1.4
            tx = mx(prim.x)
            ty = my(prim.y) - fsize * 0.9
            p_align: Literal["left", "center", "right"] = "left"
            if prim.anchor == "middle":
                tx -= est_w * 0.5
                p_align = "center"
            elif prim.anchor == "end":
                tx -= est_w
                p_align = "right"
            text_color = "#000000"
            if prim.fill is not None and prim.fill.color is not None:
                text_color = _blend_alpha_over_white(
                    prim.fill.color, prim.fill.opacity * prim.opacity
                )
            cs = CharStyle(
                font_family=prim.font_family or DEFAULT_CHAR_STYLE.font_family,
                font_size_px=round(fsize, 2),
                bold=prim.bold,
                italic=prim.italic,
                underline=False,
                strikethrough=False,
                color=text_color,
            )
            ps = ParaStyle(
                align=p_align,
                line_height=1.1,
                space_before_px=0.0,
                space_after_px=0.0,
                indent_first_line_px=0.0,
                indent_left_px=0.0,
            )
            para = Paragraph(
                id=next_id(),
                revision=0,
                runs=(Run(text=prim.text, style=cs),),
                style=ps,
            )
            children.append(
                ShapeGroupChild(
                    x_px=round(tx, 2),
                    y_px=round(ty, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=ShapeGeometry(preset="rect"),
                        width_px=round(est_w, 2),
                        height_px=round(est_h, 2),
                        align="left",
                        fill=ShapeFillNone(),
                        stroke=ShapeStrokeNone(),
                        text=ShapeTextBody(
                            (para,),
                            insets_px=(0.0, 0.0, 0.0, 0.0),
                            vertical_anchor="t",
                            wrap_none=True,
                        ),
                    ),
                )
            )

    if not children:
        return None
    _ = DEFAULT_PARA_STYLE
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=round(dst_w, 2),
        height_px=round(dst_h, 2),
        align=align,
        fill=ShapeFillNone(),
        stroke=ShapeStrokeNone(),
        wrap=cast(Literal["block", "square"] | None, wrap),
        anchor=anchor,
        group=ShapeGroup(
            child_offset_x_px=0.0,
            child_offset_y_px=0.0,
            child_extent_x_px=round(dst_w, 2),
            child_extent_y_px=round(dst_h, 2),
            children=tuple(children),
        ),
    )
