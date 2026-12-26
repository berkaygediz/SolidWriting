# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Convert decoded WMF/EMF :class:`~unified_libs.metafile.MetafileDrawing` into ``ShapeBlock``."""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Literal, cast

from unified_libs.metafile import (
    MetaEllipse,
    MetafileDrawing,
    MetaImage,
    MetaPath,
    MetaPolygon,
    MetaPolyline,
    MetaRect,
    MetaRoundRect,
    MetaStroke,
    MetaText,
    parse_metafile,
)
from unified_libs.ooxml.shapes import (
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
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

__all__ = ["metafile_to_shape_block"]

AddMedia = Callable[[bytes, str], str]
_KNOWN_DASHES = frozenset({"dash", "dot", "dashDot", "lgDash"})


def _stroke(st: MetaStroke | None, scale: float) -> ShapeStrokeSolid | ShapeStrokeNone:
    if st is None:
        return ShapeStrokeNone()
    width_pt = max(0.25, min(24.0, st.width * scale * 0.75))
    raw_dash = "lgDash" if st.dash == "lgDashDotDot" else st.dash
    dash = raw_dash if raw_dash in _KNOWN_DASHES else None
    return ShapeStrokeSolid(
        color=st.color,
        width_pt=round(width_pt, 2),
        dash=cast(Literal["solid", "dash", "dot", "dashDot", "lgDash"] | None, dash),
    )


def _fill(color: str | None) -> ShapeFillSolid | ShapeFillNone:
    return ShapeFillSolid(color=color) if color else ShapeFillNone()


def _points_bbox(pts: tuple[tuple[float, float], ...]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def metafile_to_shape_block(
    block_id: str,
    data: bytes,
    width_px: float,
    height_px: float,
    *,
    add_media: AddMedia | None = None,
    align: Literal["left", "center", "right"] = "left",
    wrap: Literal["square", "block"] = "block",
    anchor: ImageAnchor | None = None,
) -> ShapeBlock | None:
    """Decode WMF/EMF bytes into a vector :class:`ShapeBlock` grouped container."""
    drawing = parse_metafile(data)
    if drawing is None or not drawing.primitives:
        return None
    return _drawing_to_shape(
        block_id,
        drawing,
        width_px,
        height_px,
        add_media=add_media,
        align=align,
        wrap=wrap,
        anchor=anchor,
    )


def _drawing_to_shape(
    block_id: str,
    drawing: MetafileDrawing,
    width_px: float,
    height_px: float,
    *,
    add_media: AddMedia | None = None,
    align: Literal["left", "center", "right"] = "left",
    wrap: Literal["square", "block"] = "block",
    anchor: ImageAnchor | None = None,
) -> ShapeBlock | None:
    src_w = max(abs(drawing.width), 1.0)
    src_h = max(abs(drawing.height), 1.0)
    dst_w = max(width_px, 1.0)
    dst_h = max(height_px, 1.0)
    sx = dst_w / src_w
    sy = dst_h / src_h
    scale = (sx + sy) / 2.0
    ox = drawing.origin_x
    oy = drawing.origin_y

    def mx(v: float) -> float:
        return (v - ox) * sx

    def my(v: float) -> float:
        return (v - oy) * sy

    children: list[ShapeGroupChild] = []
    cid = 0

    def next_id() -> str:
        nonlocal cid
        cid += 1
        return f"{block_id}_m{cid}"

    for prim in drawing.primitives:
        if isinstance(prim, (MetaRect, MetaRoundRect, MetaEllipse)):
            x = mx(prim.x)
            y = my(prim.y)
            w = max(abs(prim.width) * sx, 0.5)
            h = max(abs(prim.height) * sy, 0.5)
            preset: Literal["rect", "roundRect", "ellipse"] = (
                "ellipse"
                if isinstance(prim, MetaEllipse)
                else ("roundRect" if isinstance(prim, MetaRoundRect) else "rect")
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
                        fill=_fill(prim.fill),
                        stroke=_stroke(prim.stroke, scale),
                    ),
                )
            )
        elif isinstance(prim, MetaPolyline):
            if len(prim.points) < 2:
                continue
            mapped = tuple((mx(px), my(py)) for px, py in prim.points)
            x0, y0, x1, y1 = _points_bbox(mapped)
            bw = max(x1 - x0, 1.0)
            bh = max(y1 - y0, 1.0)
            segs: list[PathMoveTo | PathLineTo | PathCubicBezierTo | PathClose] = [
                PathMoveTo((mapped[0][0] - x0) / bw, (mapped[0][1] - y0) / bh)
            ]
            for px, py in mapped[1:]:
                segs.append(PathLineTo((px - x0) / bw, (py - y0) / bh))
            geom = ShapeGeometry(preset="rect", custom=ShapePath(segments=tuple(segs)))
            children.append(
                ShapeGroupChild(
                    x_px=round(x0, 2),
                    y_px=round(y0, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=geom,
                        width_px=round(bw, 2),
                        height_px=round(bh, 2),
                        align="left",
                        fill=ShapeFillNone(),
                        stroke=_stroke(prim.stroke, scale),
                    ),
                )
            )
        elif isinstance(prim, MetaPolygon):
            all_pts = tuple(
                (mx(px), my(py)) for contour in prim.contours for px, py in contour
            )
            if len(all_pts) < 2:
                continue
            x0, y0, x1, y1 = _points_bbox(all_pts)
            bw = max(x1 - x0, 1.0)
            bh = max(y1 - y0, 1.0)
            segs = []
            for contour in prim.contours:
                if len(contour) < 2:
                    continue
                c_pts = [(mx(px), my(py)) for px, py in contour]
                segs.append(PathMoveTo((c_pts[0][0] - x0) / bw, (c_pts[0][1] - y0) / bh))
                for px, py in c_pts[1:]:
                    segs.append(PathLineTo((px - x0) / bw, (py - y0) / bh))
                segs.append(PathClose())
            if not segs:
                continue
            geom = ShapeGeometry(preset="rect", custom=ShapePath(segments=tuple(segs)))
            children.append(
                ShapeGroupChild(
                    x_px=round(x0, 2),
                    y_px=round(y0, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=geom,
                        width_px=round(bw, 2),
                        height_px=round(bh, 2),
                        align="left",
                        fill=_fill(prim.fill),
                        stroke=_stroke(prim.stroke, scale),
                    ),
                )
            )
        elif isinstance(prim, MetaPath):
            coords_xy: list[tuple[float, float]] = []
            for op in prim.ops:
                for i in range(0, len(op.coords) - 1, 2):
                    coords_xy.append((mx(op.coords[i]), my(op.coords[i + 1])))
            if len(coords_xy) < 2:
                continue
            x0, y0, x1, y1 = _points_bbox(tuple(coords_xy))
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
                            x1=(mx(op.coords[0]) - x0) / bw,
                            y1=(my(op.coords[1]) - y0) / bh,
                            x2=(mx(op.coords[2]) - x0) / bw,
                            y2=(my(op.coords[3]) - y0) / bh,
                            x=(mx(op.coords[4]) - x0) / bw,
                            y=(my(op.coords[5]) - y0) / bh,
                        )
                    )
                elif op.kind == "Z":
                    segs.append(PathClose())
            if not segs:
                continue
            geom = ShapeGeometry(preset="rect", custom=ShapePath(segments=tuple(segs)))
            children.append(
                ShapeGroupChild(
                    x_px=round(x0, 2),
                    y_px=round(y0, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=geom,
                        width_px=round(bw, 2),
                        height_px=round(bh, 2),
                        align="left",
                        fill=_fill(prim.fill),
                        stroke=_stroke(prim.stroke, scale),
                    ),
                )
            )
        elif isinstance(prim, MetaText):
            fs = max(5.0, min(96.0, prim.font_height * sy))
            tx = mx(prim.x)
            ty = my(prim.y)
            tw = max(fs * max(len(prim.text), 1) * 0.85, fs * 2.0)
            th = max(fs * 1.45, 10.0)
            c_style = CharStyle(
                font_family=prim.font_name or DEFAULT_CHAR_STYLE.font_family,
                font_size_px=round(fs, 2),
                bold=prim.bold,
                italic=prim.italic,
                underline=False,
                strikethrough=False,
                color=prim.color,
            )
            p_style = ParaStyle(
                align="left",
                space_before_px=0.0,
                space_after_px=0.0,
                line_height=1.0,
                indent_left_px=0.0,
                indent_right_px=0.0,
                indent_first_line_px=0.0,
                widow_control=DEFAULT_PARA_STYLE.widow_control,
            )
            para = Paragraph(
                id=f"{next_id()}_p",
                revision=0,
                runs=(Run(text=prim.text, style=c_style),),
                style=p_style,
            )
            children.append(
                ShapeGroupChild(
                    x_px=round(tx, 2),
                    y_px=round(ty, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=ShapeGeometry(preset="rect"),
                        width_px=round(tw, 2),
                        height_px=round(th, 2),
                        align="left",
                        fill=ShapeFillNone(),
                        stroke=ShapeStrokeNone(),
                        text=ShapeTextBody(
                            blocks=(para,),
                            vertical_anchor="t",
                            insets_px=(0.0, 0.0, 0.0, 0.0),
                        ),
                    ),
                )
            )
        elif isinstance(prim, MetaImage):
            x = mx(prim.x)
            y = my(prim.y)
            w = max(abs(prim.width) * sx, 1.0)
            h = max(abs(prim.height) * sy, 1.0)
            if add_media is not None:
                src = add_media(prim.data, prim.mime)
            else:
                b64 = base64.b64encode(prim.data).decode("ascii")
                src = f"data:{prim.mime};base64,{b64}"
            children.append(
                ShapeGroupChild(
                    x_px=round(x, 2),
                    y_px=round(y, 2),
                    shape=ShapeBlock(
                        id=next_id(),
                        revision=0,
                        geometry=ShapeGeometry(preset="rect"),
                        width_px=round(w, 2),
                        height_px=round(h, 2),
                        align="left",
                        fill=ShapeFillNone(),
                        stroke=ShapeStrokeNone(),
                        fill_image_src=src,
                        fill_image_stretch=True,
                    ),
                )
            )

    if not children:
        return None
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=round(dst_w, 2),
        height_px=round(dst_h, 2),
        align=align,
        wrap=wrap,
        anchor=anchor,
        group=ShapeGroup(
            child_offset_x_px=0.0,
            child_offset_y_px=0.0,
            child_extent_x_px=round(dst_w, 2),
            child_extent_y_px=round(dst_h, 2),
            children=tuple(children),
        ),
    )
