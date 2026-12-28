# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DrawingML chart and Diagram diagram layout into grouped vector shapes."""

from __future__ import annotations

import math
from typing import Any, Literal, cast

from unified_libs.ooxml.chart_writer import (
    ChartPayload,
    build_embedded_chart_xlsx,
    emit_chart_xml,
    parse_chartex_xml,
    patch_chart_xml,
)
from unified_libs.ooxml.charts import (
    DEFAULT_CHART_PALETTE,
    ChartSpec,
    parse_chart_xml,
)
from unified_libs.ooxml.diagrams import (
    DiagramPayload,
    DiagramSpec,
    emit_diagram_parts,
    parse_diagram_data_xml,
)
from unified_libs.ooxml.shapes import (
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
)
from unified_libs.ooxml.theme import EMPTY_THEME, Theme

from solidwriting.formats.docx._parser.shapes import (
    apply_drawing_ids,
    apply_shape_anchor,
    parse_cust_geom,
    xfrm_rect,
)
from solidwriting.formats.docx._parser.state import ParseCtx
from solidwriting.formats.docx.theme import outline_width_emu, theme_color
from solidwriting.formats.docx.types import (
    IRBlock,
    IRInlineRun,
    IRInlineShape,
    IRParagraph,
    IRParaProps,
    IRRunProps,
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
    attr,
    children,
    el,
    els,
    find_deep,
    num_attr,
    parse_xml,
    text_of,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import (
    CharStyle,
    Paragraph,
    ParaStyle,
    Run,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapePreset,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
)

__all__ = [
    "build_chart_shape",
    "build_live_chart_shape_block",
    "build_live_diagram_shape_block",
    "chart_spec_for_payload",
    "chart_spec_to_shape_block",
    "parse_chart_drawing",
    "parse_diagram_drawing",
    "diagram_spec_for_block",
]

_EMU_PER_PT = 12700.0
_DEFAULT_CHART_W_EMU = 4572000.0  # 5 in
_DEFAULT_CHART_H_EMU = 2743200.0  # 3 in
_DEFAULT_FONT = "Calibri"


def _label_block(
    text: str,
    *,
    size_pt: float = 9.0,
    color: str = "595959",
    bold: bool = False,
    align: Literal["left", "center", "right"] = "center",
) -> tuple[IRBlock, ...]:
    return (
        IRParagraph(
            props=IRParaProps(
                align=align,
                space_before_twips=0.0,
                space_after_twips=0.0,
            ),
            inlines=(
                IRInlineRun(
                    text=text,
                    props=IRRunProps(
                        font_ascii=_DEFAULT_FONT,
                        font_h_ansi=_DEFAULT_FONT,
                        size_half_points=size_pt * 2.0,
                        color=color.lstrip("#"),
                        bold=bold if bold else None,
                    ),
                ),
            ),
        ),
    )


def _text_child(
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    *,
    size_pt: float = 9.0,
    color: str = "595959",
    bold: bool = False,
    align: Literal["left", "center", "right"] = "center",
    valign: Literal["t", "ctr", "b"] = "ctr",
) -> IRShapeChild:
    return IRShapeChild(
        x_emu=x,
        y_emu=y,
        width_emu=max(w, _EMU_PER_PT),
        height_emu=max(h, _EMU_PER_PT),
        preset="rect",
        fill=IRShapeFillNone(),
        stroke=IRShapeStrokeNone(),
        text=_label_block(text, size_pt=size_pt, color=color, bold=bold, align=align),
        text_vertical_anchor=valign,
        text_insets_emu=(0.0, 0.0, 0.0, 0.0),
    )


def _rect_child(
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fill: str | None = None,
    stroke: str | None = None,
    stroke_pt: float = 0.75,
) -> IRShapeChild:
    return IRShapeChild(
        x_emu=x,
        y_emu=y,
        width_emu=max(w, 1.0),
        height_emu=max(h, 1.0),
        preset="rect",
        fill=IRShapeFillSolid(color=fill) if fill else IRShapeFillNone(),
        stroke=(
            IRShapeStrokeSolid(color=stroke, width_pt=stroke_pt)
            if stroke
            else IRShapeStrokeNone()
        ),
    )


def _path_child(
    x: float,
    y: float,
    w: float,
    h: float,
    path: ShapePath,
    *,
    fill: str | None = None,
    stroke: str | None = None,
    stroke_pt: float = 1.5,
) -> IRShapeChild:
    return IRShapeChild(
        x_emu=x,
        y_emu=y,
        width_emu=max(w, 1.0),
        height_emu=max(h, 1.0),
        preset="rect",
        custom=path,
        fill=IRShapeFillSolid(color=fill) if fill else IRShapeFillNone(),
        stroke=(
            IRShapeStrokeSolid(color=stroke, width_pt=stroke_pt)
            if stroke
            else IRShapeStrokeNone()
        ),
    )


def _line_child(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    color: str = "#b3b3b3",
    width_pt: float = 0.75,
) -> IRShapeChild:
    min_x = min(x1, x2)
    min_y = min(y1, y2)
    bw = max(abs(x2 - x1), _EMU_PER_PT * 0.5)
    bh = max(abs(y2 - y1), _EMU_PER_PT * 0.5)
    nx1 = (x1 - min_x) / bw
    ny1 = (y1 - min_y) / bh
    nx2 = (x2 - min_x) / bw
    ny2 = (y2 - min_y) / bh
    return _path_child(
        min_x,
        min_y,
        bw,
        bh,
        ShapePath(segments=(PathMoveTo(nx1, ny1), PathLineTo(nx2, ny2))),
        stroke=color,
        stroke_pt=width_pt,
    )


def _nice_scale(
    data_min: float,
    data_max: float,
    *,
    explicit_min: float | None = None,
    explicit_max: float | None = None,
    explicit_step: float | None = None,
    target_ticks: int = 6,
) -> tuple[float, float, float]:
    lo = explicit_min if explicit_min is not None else min(0.0, data_min)
    hi = explicit_max if explicit_max is not None else max(0.0, data_max)
    if hi <= lo:
        hi = lo + 1.0
    span = hi - lo
    if explicit_step is not None and explicit_step > 0:
        step = explicit_step
    else:
        raw_step = span / max(2, target_ticks)
        mag = 10.0 ** math.floor(math.log10(raw_step))
        norm = raw_step / mag
        if norm <= 1.0:
            step = 1.0 * mag
        elif norm <= 2.0:
            step = 2.0 * mag
        elif norm <= 5.0:
            step = 5.0 * mag
        else:
            step = 10.0 * mag
    if explicit_min is None:
        lo = math.floor(lo / step) * step
    if explicit_max is None:
        hi = math.ceil(hi / step) * step
        # Add one step of headroom when the max data point sits close to the top gridline.
        if data_max > 0 and hi - data_max < step * 0.25:
            hi += step
    return lo, hi, step


def _format_tick(v: float) -> str:
    if abs(v) < 1e-9:
        return "0"
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _pie_wedge_path(
    a0: float, a1: float, inner_r: float = 0.0
) -> ShapePath:
    """Normalized (0..1) cubic-Bezier circular wedge from angle a0 to a1 (radians)."""
    cx, cy, r = 0.5, 0.5, 0.48
    span = a1 - a0
    n_seg = max(1, int(math.ceil(abs(span) / (math.pi / 2.0))))
    da = span / n_seg
    k = (4.0 / 3.0) * math.tan(da / 4.0)

    segs: list[Any] = []
    if inner_r > 0.0:
        ir = r * inner_r
        segs.append(PathMoveTo(cx + ir * math.cos(a0), cy + ir * math.sin(a0)))
        segs.append(PathLineTo(cx + r * math.cos(a0), cy + r * math.sin(a0)))
    else:
        segs.append(PathMoveTo(cx, cy))
        segs.append(PathLineTo(cx + r * math.cos(a0), cy + r * math.sin(a0)))

    for i in range(n_seg):
        t0 = a0 + i * da
        t1 = t0 + da
        c0, s0 = math.cos(t0), math.sin(t0)
        c1, s1 = math.cos(t1), math.sin(t1)
        segs.append(
            PathCubicBezierTo(
                x1=cx + r * (c0 - k * s0),
                y1=cy + r * (s0 + k * c0),
                x2=cx + r * (c1 + k * s1),
                y2=cy + r * (s1 - k * c1),
                x=cx + r * c1,
                y=cy + r * s1,
            )
        )

    if inner_r > 0.0:
        ir = r * inner_r
        segs.append(PathLineTo(cx + ir * math.cos(a1), cy + ir * math.sin(a1)))
        for i in range(n_seg - 1, -1, -1):
            t1 = a0 + (i + 1) * da
            t0 = a0 + i * da
            c1, s1 = math.cos(t1), math.sin(t1)
            c0, s0 = math.cos(t0), math.sin(t0)
            segs.append(
                PathCubicBezierTo(
                    x1=cx + ir * (c1 + k * s1),
                    y1=cy + ir * (s1 - k * c1),
                    x2=cx + ir * (c0 - k * s0),
                    y2=cy + ir * (s0 + k * c0),
                    x=cx + ir * c0,
                    y=cy + ir * s0,
                )
            )
    segs.append(PathClose())
    return ShapePath(segments=tuple(segs))


def _data_bounds(spec: ChartSpec) -> tuple[float, float]:
    n_cats = max((len(s.values) for s in spec.series), default=0)
    if spec.grouping == "percentStacked":
        return 0.0, 100.0
    if spec.grouping == "stacked":
        pos_max = 0.0
        neg_min = 0.0
        for ci in range(n_cats):
            pos = sum(
                v
                for s in spec.series
                if ci < len(s.values) and (v := s.values[ci]) is not None and v > 0
            )
            neg = sum(
                v
                for s in spec.series
                if ci < len(s.values) and (v := s.values[ci]) is not None and v < 0
            )
            pos_max = max(pos_max, pos)
            neg_min = min(neg_min, neg)
        return neg_min, pos_max
    vals = [v for s in spec.series for v in s.values if v is not None]
    if not vals:
        return 0.0, 1.0
    return min(vals), max(vals)


def _build_chart_kids(spec: ChartSpec, w: float, h: float) -> list[IRShapeChild]:
    """Layout a parsed :class:`ChartSpec` into ``IRShapeChild`` vector primitives."""
    kids: list[IRShapeChild] = []
    # Optional chart-level frame.
    if spec.chart_fill or spec.chart_stroke:
        kids.append(_rect_child(0.0, 0.0, w, h, fill=spec.chart_fill, stroke=spec.chart_stroke))

    pad = _EMU_PER_PT * 8.0
    top_y = pad
    bottom_y = h - pad
    left_x = pad
    right_x = w - pad

    # Title at top.
    if spec.title:
        title_h = _EMU_PER_PT * 22.0
        kids.append(
            _text_child(
                left_x, top_y, right_x - left_x, title_h,
                spec.title, size_pt=13.5, color="595959", bold=False, align="center",
            )
        )
        top_y += title_h + _EMU_PER_PT * 4.0

    # Legend items: categories for pie/doughnut, series names otherwise.
    legend_entries: list[tuple[str, str]] = []
    if spec.legend_pos != "none":
        if spec.kind in ("pie", "doughnut") and spec.series:
            s0 = spec.series[0]
            for i in range(len(s0.values)):
                lbl = spec.categories[i] if i < len(spec.categories) else str(i + 1)
                pt_col = s0.point_colors[i] if i < len(s0.point_colors) else None
                col = pt_col or DEFAULT_CHART_PALETTE[i % len(DEFAULT_CHART_PALETTE)]
                legend_entries.append((lbl, col))
        else:
            for i, s in enumerate(spec.series):
                col = (
                    s.fill_color
                    or s.stroke_color
                    or DEFAULT_CHART_PALETTE[i % len(DEFAULT_CHART_PALETTE)]
                )
                legend_entries.append((s.name, col))

    # Reserve legend box.
    legend_box: tuple[float, float, float, float] | None = None
    if legend_entries:
        if spec.legend_pos in ("r", "tr"):
            max_lbl = max((len(lbl) for lbl, _ in legend_entries), default=6)
            leg_w = min(w * 0.28, max(_EMU_PER_PT * 62.0, _EMU_PER_PT * (22.0 + max_lbl * 5.2)))
            legend_box = (right_x - leg_w, top_y, leg_w, bottom_y - top_y)
            right_x -= leg_w + _EMU_PER_PT * 6.0
        elif spec.legend_pos == "l":
            max_lbl = max((len(lbl) for lbl, _ in legend_entries), default=6)
            leg_w = min(w * 0.28, max(_EMU_PER_PT * 62.0, _EMU_PER_PT * (22.0 + max_lbl * 5.2)))
            legend_box = (left_x, top_y, leg_w, bottom_y - top_y)
            left_x += leg_w + _EMU_PER_PT * 6.0
        elif spec.legend_pos == "b":
            leg_h = _EMU_PER_PT * 18.0
            legend_box = (left_x, bottom_y - leg_h, right_x - left_x, leg_h)
            bottom_y -= leg_h + _EMU_PER_PT * 4.0
        elif spec.legend_pos == "t":
            leg_h = _EMU_PER_PT * 18.0
            legend_box = (left_x, top_y, right_x - left_x, leg_h)
            top_y += leg_h + _EMU_PER_PT * 4.0

    # Render chart body.
    if spec.kind in ("pie", "doughnut"):
        _render_pie(kids, spec, left_x, top_y, right_x - left_x, bottom_y - top_y)
    elif spec.kind == "radar":
        _render_radar(kids, spec, left_x, top_y, right_x - left_x, bottom_y - top_y)
    elif spec.kind == "scatter":
        _render_scatter(kids, spec, left_x, top_y, right_x - left_x, bottom_y - top_y)
    else:
        _render_cartesian(kids, spec, left_x, top_y, right_x - left_x, bottom_y - top_y)

    # Render legend on top.
    if legend_box is not None and legend_entries:
        _render_legend(kids, legend_entries, legend_box, horizontal=spec.legend_pos in ("b", "t"))
    return kids


def build_chart_shape(
    spec: ChartSpec,
    container: XmlNode,
    anchor: XmlNode | None,
    ctx: ParseCtx,
    *,
    chart_payload: ChartPayload | None = None,
) -> IRInlineShape | None:
    """Layout a parsed :class:`ChartSpec` as a grouped vector ``IRInlineShape``."""
    extent = el(container, "wp:extent")
    w = num_attr(extent, "cx") or _DEFAULT_CHART_W_EMU
    h = num_attr(extent, "cy") or _DEFAULT_CHART_H_EMU
    if w <= 0 or h <= 0:
        return None
    kids = _build_chart_kids(spec, w, h)
    group = IRShapeGroup(
        child_off_x_emu=0.0,
        child_off_y_emu=0.0,
        child_ext_x_emu=w,
        child_ext_y_emu=h,
        children=tuple(kids),
    )
    kwargs: dict[str, Any] = {
        "preset": "rect",
        "group": group,
        "width_emu": w,
        "height_emu": h,
    }
    if chart_payload is not None:
        kwargs["chart_payload"] = chart_payload
    if anchor is not None:
        apply_shape_anchor(kwargs, anchor, ctx)
    apply_drawing_ids(kwargs, container)
    return IRInlineShape(**kwargs)


def _ir_kids_to_model_children(
    kids: list[IRShapeChild],
    block_id: str,
    *,
    emu_per_px: float = 9525.0,
) -> tuple[ShapeGroupChild, ...]:
    out_children: list[ShapeGroupChild] = []
    for idx, ch in enumerate(kids):
        fill: ShapeFillSolid | ShapeFillNone = (
            ShapeFillSolid(color=ch.fill.color)
            if isinstance(ch.fill, IRShapeFillSolid)
            else ShapeFillNone()
        )
        stroke: ShapeStrokeSolid | ShapeStrokeNone = (
            ShapeStrokeSolid(
                color=ch.stroke.color,
                width_pt=ch.stroke.width_pt,
                dash=cast(
                    Literal["solid", "dash", "dot", "dashDot", "lgDash"] | None,
                    ch.stroke.dash,
                ),
            )
            if isinstance(ch.stroke, IRShapeStrokeSolid)
            else ShapeStrokeNone()
        )
        text_body: ShapeTextBody | None = None
        if ch.text:
            paras: list[Paragraph] = []
            for pi, irb in enumerate(ch.text):
                if not isinstance(irb, IRParagraph):
                    continue
                runs: list[Run] = []
                for irr in irb.inlines:
                    if not isinstance(irr, IRInlineRun):
                        continue
                    rp = irr.props
                    col = rp.color if rp and rp.color else "#000000"
                    if col and not col.startswith("#"):
                        col = "#" + col
                    cs = CharStyle(
                        font_family=(rp.font_ascii if rp and rp.font_ascii else None)
                        or DEFAULT_CHAR_STYLE.font_family,
                        font_size_px=(
                            (rp.size_half_points / 2.0)
                            if (rp and rp.size_half_points)
                            else 9.0
                        )
                        * (96.0 / 72.0),
                        bold=bool(rp.bold) if rp else False,
                        italic=bool(rp.italic) if rp else False,
                        underline=False,
                        strikethrough=False,
                        color=col,
                    )
                    runs.append(Run(text=irr.text, style=cs))
                raw_align = irb.props.align if irb.props else "left"
                align_val: Literal["left", "center", "right"] = (
                    raw_align if raw_align in ("left", "center", "right") else "left"
                )
                ps = ParaStyle(
                    align=align_val,
                    line_height=1.1,
                    space_before_px=0.0,
                    space_after_px=0.0,
                    indent_first_line_px=0.0,
                    indent_left_px=0.0,
                )
                paras.append(
                    Paragraph(
                        id=f"{block_id}_c{idx}_p{pi}",
                        revision=0,
                        runs=tuple(runs) if runs else (Run(text="", style=DEFAULT_CHAR_STYLE),),
                        style=ps,
                    )
                )
            if paras:
                va_raw = ch.text_vertical_anchor
                va: Literal["t", "ctr", "b"] = (
                    va_raw if va_raw in ("t", "ctr", "b") else "ctr"
                )
                text_body = ShapeTextBody(
                    tuple(paras),
                    insets_px=(0.0, 0.0, 0.0, 0.0),
                    vertical_anchor=va,
                    wrap_none=bool(ch.text_wrap_none),
                )
        preset = cast(ShapePreset, ch.preset or "rect")
        geom = ShapeGeometry(preset=preset, custom=ch.custom)
        out_children.append(
            ShapeGroupChild(
                x_px=round(ch.x_emu / emu_per_px, 2),
                y_px=round(ch.y_emu / emu_per_px, 2),
                shape=ShapeBlock(
                    id=f"{block_id}_c{idx}",
                    revision=0,
                    geometry=geom,
                    width_px=round(max(0.5, (ch.width_emu or 0.0) / emu_per_px), 2),
                    height_px=round(max(0.5, (ch.height_emu or 0.0) / emu_per_px), 2),
                    align="left",
                    fill=fill,
                    stroke=stroke,
                    text=text_body,
                    rotation=ch.rotation_deg,
                ),
            )
        )
    return tuple(out_children)


def chart_spec_to_shape_block(
    spec: ChartSpec,
    width_px: float,
    height_px: float,
    block_id: str,
) -> ShapeBlock:
    """Layout a format-neutral :class:`ChartSpec` directly into a ``ShapeBlock``."""
    emu_per_px = 9525.0
    w_px = max(1.0, width_px)
    h_px = max(1.0, height_px)
    kids = _build_chart_kids(spec, w_px * emu_per_px, h_px * emu_per_px)
    out_children = _ir_kids_to_model_children(kids, block_id, emu_per_px=emu_per_px)
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=round(w_px, 2),
        height_px=round(h_px, 2),
        align="left",
        fill=ShapeFillNone(),
        stroke=ShapeStrokeNone(),
        group=ShapeGroup(
            child_offset_x_px=0.0,
            child_offset_y_px=0.0,
            child_extent_x_px=round(w_px, 2),
            child_extent_y_px=round(h_px, 2),
            children=out_children,
        ),
    )


def chart_spec_for_payload(payload: ChartPayload | None) -> ChartSpec | None:
    """Parse a :class:`ChartPayload` using its preserved document theme colours."""
    if payload is None or not payload.chart_xml:
        return None
    theme = Theme(colors=dict(payload.theme_colors)) if payload.theme_colors else EMPTY_THEME
    spec = parse_chart_xml(payload.chart_xml, theme=theme)
    if spec is None:
        spec = parse_chartex_xml(payload.chart_xml, theme=theme)
    return spec


def _chart_colors_changed(old_spec: ChartSpec | None, new_spec: ChartSpec) -> bool:
    if old_spec is None:
        return True
    if (
        old_spec.plot_fill != new_spec.plot_fill
        or old_spec.plot_stroke != new_spec.plot_stroke
        or old_spec.chart_fill != new_spec.chart_fill
        or old_spec.chart_stroke != new_spec.chart_stroke
    ):
        return True
    for old_s, new_s in zip(old_spec.series, new_spec.series, strict=False):
        if (
            (old_s.fill_color or "").lower() != (new_s.fill_color or "").lower()
            or (old_s.stroke_color or "").lower() != (new_s.stroke_color or "").lower()
            or old_s.point_colors != new_s.point_colors
        ):
            return True
    return False


def _extract_group_palette(block: ShapeBlock) -> tuple[str, ...]:
    """Read the visible solid fill colours from an imported diagram's vector shapes."""
    if block.group is None:
        return ()
    seen: list[str] = []
    for child in block.group.children:
        fill = child.shape.fill
        if isinstance(fill, ShapeFillSolid) and fill.color:
            col = fill.color.lower()
            if col not in ("#ffffff", "#000000", "#f2f2f2", "#d9d9d9") and col not in seen:
                seen.append(col)
    return tuple(seen)


def diagram_spec_for_block(block: ShapeBlock | None) -> DiagramSpec | None:
    """Parse a diagram block's ``DiagramSpec`` while preserving its visible palette."""
    if block is None or block.diagram is None or not block.diagram.data_xml:
        return None
    parsed = parse_diagram_data_xml(block.diagram.data_xml)
    if parsed is None:
        return None
    live_palette = _extract_group_palette(block)
    if live_palette:
        return DiagramSpec(
            layout=parsed.layout,
            nodes=parsed.nodes,
            palette=live_palette,
        )
    return parsed


def build_live_chart_shape_block(
    spec: ChartSpec,
    width_px: float,
    height_px: float,
    block_id: str,
    *,
    style_xml: str | None = None,
    colors_xml: str | None = None,
    xlsx_bytes: bytes | None = None,
    chart_id: str | None = None,
    align: Literal["left", "center", "right"] = "center",
    existing: ShapeBlock | None = None,
) -> ShapeBlock:
    """Build a live chart ``ShapeBlock`` carrying both vector layout and OOXML payload."""
    base = chart_spec_to_shape_block(spec, width_px, height_px, block_id)
    wb_bytes = xlsx_bytes if xlsx_bytes is not None else build_embedded_chart_xlsx(spec)
    old_chart = existing.chart if existing is not None else None
    if old_chart is not None and old_chart.chart_xml:
        old_spec = chart_spec_for_payload(old_chart)
        colors_changed = _chart_colors_changed(old_spec, spec)
        chart_xml = patch_chart_xml(
            old_chart.chart_xml,
            spec,
            external_data_rid="rId1",
            preserve_style=True,
            explicit_colors=colors_changed,
        )
    else:
        chart_xml = emit_chart_xml(spec, external_data_rid="rId1")
    payload = ChartPayload(
        chart_xml=chart_xml,
        style_xml=style_xml,
        colors_xml=colors_xml,
        xlsx_bytes=wb_bytes,
        chart_id=chart_id or (old_chart.chart_id if old_chart else None),
        theme_colors=old_chart.theme_colors if old_chart else (),
    )
    return ShapeBlock(
        id=existing.id if existing is not None else base.id,
        revision=(existing.revision + 1) if existing is not None else 0,
        geometry=base.geometry,
        width_px=base.width_px,
        height_px=base.height_px,
        align=existing.align if existing is not None else align,
        group=base.group,
        fill=base.fill,
        stroke=base.stroke,
        wrap=existing.wrap if existing is not None else None,
        anchor=existing.anchor if existing is not None else None,
        drawing_id=existing.drawing_id if existing is not None else None,
        wrap_xml=existing.wrap_xml if existing is not None else None,
        alt_text=existing.alt_text if existing is not None else spec.title,
        chart=payload,
    )


def build_live_diagram_shape_block(
    spec: DiagramSpec,
    width_px: float,
    height_px: float,
    block_id: str,
    *,
    align: Literal["left", "center", "right"] = "center",
    existing: ShapeBlock | None = None,
) -> ShapeBlock:
    """Build a live Diagram ``ShapeBlock`` carrying both vector layout and 5-part payload."""
    from solidwriting.formats.docx._parser.state import _new_ctx
    from solidwriting.formats.docx.types import WarningSink

    emu_per_px = 9525.0
    w_px = max(1.0, width_px)
    h_px = max(1.0, height_px)
    w_emu = int(round(w_px * emu_per_px))
    h_emu = int(round(h_px * emu_per_px))
    parts = emit_diagram_parts(spec, width_emu=w_emu, height_emu=h_emu)
    old_sa = existing.diagram if existing is not None else None
    same_palette = (
        existing is not None
        and _extract_group_palette(existing) == spec.palette
    )
    payload = DiagramPayload(
        data_xml=parts["data"],
        layout_xml=parts["layout"],
        quick_style_xml=(
            old_sa.quick_style_xml
            if (same_palette and old_sa is not None and old_sa.quick_style_xml)
            else parts["quickStyle"]
        ),
        colors_xml=(
            old_sa.colors_xml
            if (same_palette and old_sa is not None and old_sa.colors_xml)
            else parts["colors"]
        ),
        drawing_xml=parts["drawing"],
    )
    ctx = _new_ctx(WarningSink(), False, {}, False)
    container_xml = (
        f'<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        f'<wp:extent cx="{w_emu}" cy="{h_emu}"/></wp:inline>'
    )
    container = parse_xml(container_xml, "diagram_live.xml")[0]
    ir_shape = parse_diagram_drawing(
        parts["drawing"], container, None, ctx, diagram_payload=payload
    )
    kids = (
        list(ir_shape.group.children)
        if ir_shape is not None and ir_shape.group is not None
        else []
    )
    out_children = _ir_kids_to_model_children(kids, block_id, emu_per_px=emu_per_px)
    return ShapeBlock(
        id=existing.id if existing is not None else block_id,
        revision=(existing.revision + 1) if existing is not None else 0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=round(w_px, 2),
        height_px=round(h_px, 2),
        align=existing.align if existing is not None else align,
        fill=ShapeFillNone(),
        stroke=ShapeStrokeNone(),
        group=ShapeGroup(
            child_offset_x_px=0.0,
            child_offset_y_px=0.0,
            child_extent_x_px=round(w_px, 2),
            child_extent_y_px=round(h_px, 2),
            children=out_children,
        ),
        wrap=existing.wrap if existing is not None else None,
        anchor=existing.anchor if existing is not None else None,
        drawing_id=existing.drawing_id if existing is not None else None,
        wrap_xml=existing.wrap_xml if existing is not None else None,
        alt_text=existing.alt_text if existing is not None else None,
        diagram=payload,
    )


def _render_legend(
    kids: list[IRShapeChild],
    entries: list[tuple[str, str]],
    box: tuple[float, float, float, float],
    *,
    horizontal: bool,
) -> None:
    bx, by, bw, bh = box
    swatch = _EMU_PER_PT * 6.5
    gap = _EMU_PER_PT * 3.5
    if horizontal:
        item_gap = _EMU_PER_PT * 10.0
        widths = [
            swatch + gap + max(_EMU_PER_PT * 18.0, len(lbl) * _EMU_PER_PT * 4.6)
            for lbl, _ in entries
        ]
        total_w = sum(widths) + item_gap * max(0, len(widths) - 1)
        scale = min(1.0, bw / total_w) if total_w > 0 else 1.0
        cur_x = bx + max(0.0, (bw - total_w * scale) / 2.0)
        cy = by + (bh - swatch) / 2.0
        for (lbl, color), iw in zip(entries, widths, strict=True):
            sw = iw * scale
            kids.append(_rect_child(cur_x, cy, swatch, swatch, fill=color))
            kids.append(
                _text_child(
                    cur_x + swatch + gap, by, max(_EMU_PER_PT * 10.0, sw - swatch - gap), bh,
                    lbl, size_pt=8.5, color="595959", align="left", valign="ctr",
                )
            )
            cur_x += sw + item_gap * scale
    else:
        row_h = _EMU_PER_PT * 14.0
        total_h = row_h * len(entries)
        start_y = by + max(0.0, (bh - total_h) / 2.0)
        for i, (lbl, color) in enumerate(entries):
            ry = start_y + i * row_h
            kids.append(
                _rect_child(
                    bx + _EMU_PER_PT * 2.0,
                    ry + (row_h - swatch) / 2.0,
                    swatch,
                    swatch,
                    fill=color,
                )
            )
            kids.append(
                _text_child(
                    bx + _EMU_PER_PT * 2.0 + swatch + gap,
                    ry,
                    max(_EMU_PER_PT * 12.0, bw - swatch - gap - _EMU_PER_PT * 4.0),
                    row_h,
                    lbl,
                    size_pt=8.5,
                    color="333333",
                    align="left",
                    valign="ctr",
                )
            )


def _render_cartesian(
    kids: list[IRShapeChild],
    spec: ChartSpec,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    is_hbar = spec.kind == "bar"
    n_cats = max(len(spec.categories), max((len(s.values) for s in spec.series), default=0))
    if n_cats <= 0:
        return
    cat_labels = [
        spec.categories[i] if i < len(spec.categories) else str(i + 1)
        for i in range(n_cats)
    ]

    d_min, d_max = _data_bounds(spec)
    val_ax = spec.val_axis
    cat_ax = spec.cat_axis
    v_lo, v_hi, v_step = _nice_scale(
        d_min,
        d_max,
        explicit_min=val_ax.min_value if val_ax else None,
        explicit_max=val_ax.max_value if val_ax else None,
        explicit_step=val_ax.major_unit if val_ax else None,
    )

    ticks: list[float] = []
    cur = v_lo
    while cur <= v_hi + v_step * 1e-4 and len(ticks) < 25:
        ticks.append(cur)
        cur += v_step

    y_lbl_w = _EMU_PER_PT * (42.0 if is_hbar else 28.0)
    x_lbl_h = _EMU_PER_PT * 18.0
    px = x + y_lbl_w
    py = y + _EMU_PER_PT * 4.0
    pw = max(_EMU_PER_PT * 20.0, w - y_lbl_w - _EMU_PER_PT * 4.0)
    ph = max(_EMU_PER_PT * 20.0, h - x_lbl_h - _EMU_PER_PT * 6.0)

    # Plot frame / fill.
    if spec.plot_fill or spec.plot_stroke:
        kids.append(
            _rect_child(
                px, py, pw, ph, fill=spec.plot_fill, stroke=spec.plot_stroke, stroke_pt=0.6
            )
        )

    grid_color = val_ax.gridline_color if val_ax else "#d9d9d9"
    show_grid = val_ax.show_gridlines if val_ax is not None else True
    v_span = max(v_hi - v_lo, 1e-9)

    # Value axis gridlines + tick labels.
    for tv in ticks:
        frac = (tv - v_lo) / v_span
        lbl = f"{_format_tick(tv)}%" if spec.grouping == "percentStacked" else _format_tick(tv)
        if is_hbar:
            tx = px + frac * pw
            if show_grid:
                kids.append(_line_child(tx, py, tx, py + ph, color=grid_color, width_pt=0.5))
            if val_ax is None or not val_ax.deleted:
                kids.append(
                    _text_child(
                        tx - _EMU_PER_PT * 16.0, py + ph + _EMU_PER_PT * 2.0,
                        _EMU_PER_PT * 32.0, _EMU_PER_PT * 14.0,
                        lbl, size_pt=8.5, color="595959", align="center",
                    )
                )
        else:
            ty = py + ph - frac * ph
            if show_grid:
                kids.append(_line_child(px, ty, px + pw, ty, color=grid_color, width_pt=0.5))
            if val_ax is None or not val_ax.deleted:
                kids.append(
                    _text_child(
                        x, ty - _EMU_PER_PT * 7.0,
                        y_lbl_w - _EMU_PER_PT * 4.0, _EMU_PER_PT * 14.0,
                        lbl, size_pt=8.5, color="595959", align="right",
                    )
                )

    # Axes lines.
    ax_color = cat_ax.line_color if cat_ax else "#d9d9d9"
    show_val_line = val_ax.has_line if val_ax is not None else True
    show_cat_line = cat_ax.has_line if cat_ax is not None else True
    if is_hbar:
        if show_cat_line:
            kids.append(_line_child(px, py, px, py + ph, color=ax_color, width_pt=0.75))
        if show_val_line:
            kids.append(_line_child(px, py + ph, px + pw, py + ph, color=ax_color, width_pt=0.75))
    else:
        zero_frac = max(0.0, min(1.0, (0.0 - v_lo) / v_span))
        zy = py + ph - zero_frac * ph
        if show_cat_line:
            kids.append(_line_child(px, zy, px + pw, zy, color=ax_color, width_pt=0.75))
        if show_val_line:
            kids.append(_line_child(px, py, px, py + ph, color=ax_color, width_pt=0.75))

    # Category labels.
    if cat_ax is None or not cat_ax.deleted:
        slot = (ph if is_hbar else pw) / n_cats
        for ci, lbl in enumerate(cat_labels):
            if is_hbar:
                cy = py + (n_cats - 1 - ci) * slot
                kids.append(
                    _text_child(
                        x, cy, y_lbl_w - _EMU_PER_PT * 4.0, slot,
                        lbl, size_pt=8.5, color="595959", align="right",
                    )
                )
            else:
                cx = px + ci * slot
                kids.append(
                    _text_child(
                        cx, py + ph + _EMU_PER_PT * 2.0, slot, x_lbl_h,
                        lbl, size_pt=8.5, color="595959", align="center",
                    )
                )

    # Series geometry.
    n_ser = len(spec.series)
    if spec.kind in ("col", "bar"):
        gap_ratio = max(0.0, spec.gap_width_pct) / 100.0
        stacked = spec.grouping in ("stacked", "percentStacked")
        slot = (ph if is_hbar else pw) / n_cats
        if stacked:
            bar_thick = slot / (1.0 + gap_ratio)
            bar_pad = (slot - bar_thick) / 2.0
            for ci in range(n_cats):
                cat_total = sum(
                    abs(v)
                    for s in spec.series
                    if ci < len(s.values) and (v := s.values[ci]) is not None
                )
                pos_acc = 0.0
                neg_acc = 0.0
                for si, s in enumerate(spec.series):
                    val = s.values[ci] if ci < len(s.values) else None
                    if val is None or val == 0:
                        continue
                    v = (
                        val / cat_total * 100.0
                        if (spec.grouping == "percentStacked" and cat_total > 0)
                        else val
                    )
                    base = pos_acc if v >= 0 else neg_acc
                    top_v = base + v
                    if v >= 0:
                        pos_acc = top_v
                    else:
                        neg_acc = top_v
                    color = s.fill_color or DEFAULT_CHART_PALETTE[si % len(DEFAULT_CHART_PALETTE)]
                    _emit_bar(
                        kids, is_hbar, px, py, pw, ph, v_lo, v_span,
                        ci, n_cats, bar_pad, bar_thick, base, top_v, color,
                    )
        else:
            step_ratio = max(0.1, 1.0 - spec.overlap_pct / 100.0)
            denom = 1.0 + max(0, n_ser - 1) * step_ratio + gap_ratio
            bar_thick = slot / max(denom, 1.0)
            group_w = bar_thick * (1.0 + max(0, n_ser - 1) * step_ratio)
            group_pad = (slot - group_w) / 2.0
            for ci in range(n_cats):
                for si, s in enumerate(spec.series):
                    val = s.values[ci] if ci < len(s.values) else None
                    if val is None:
                        continue
                    color = s.fill_color or DEFAULT_CHART_PALETTE[si % len(DEFAULT_CHART_PALETTE)]
                    offset = group_pad + si * bar_thick * step_ratio
                    _emit_bar(
                        kids, is_hbar, px, py, pw, ph, v_lo, v_span,
                        ci, n_cats, offset, bar_thick, 0.0, val, color,
                    )
    elif spec.kind == "area":
        slot = pw / max(1, n_cats)
        zero_y = py + ph - max(0.0, min(1.0, (0.0 - v_lo) / v_span)) * ph
        for si, s in enumerate(spec.series):
            pts: list[tuple[float, float]] = []
            for ci in range(n_cats):
                val = s.values[ci] if ci < len(s.values) else None
                if val is None:
                    continue
                tx = px + (ci + 0.5) * slot
                ty = py + ph - ((val - v_lo) / v_span) * ph
                pts.append((tx, ty))
            if len(pts) < 2:
                continue
            segs: list[Any] = [PathMoveTo((pts[0][0] - px) / pw, (zero_y - py) / ph)]
            for tx, ty in pts:
                segs.append(PathLineTo((tx - px) / pw, (ty - py) / ph))
            segs.append(PathLineTo((pts[-1][0] - px) / pw, (zero_y - py) / ph))
            segs.append(PathClose())
            color = s.fill_color or DEFAULT_CHART_PALETTE[si % len(DEFAULT_CHART_PALETTE)]
            kids.append(
                _path_child(
                    px, py, pw, ph,
                    ShapePath(segments=tuple(segs)),
                    fill=color,
                    stroke=s.stroke_color or color,
                    stroke_pt=1.0,
                )
            )
    else:  # line
        slot = pw / max(1, n_cats)
        for si, s in enumerate(spec.series):
            pts = []
            for ci in range(n_cats):
                val = s.values[ci] if ci < len(s.values) else None
                if val is None:
                    continue
                tx = px + (ci + 0.5) * slot
                ty = py + ph - ((val - v_lo) / v_span) * ph
                pts.append((tx, ty))
            if len(pts) < 2:
                continue
            segs = [PathMoveTo((pts[0][0] - px) / pw, (pts[0][1] - py) / ph)]
            for tx, ty in pts[1:]:
                segs.append(PathLineTo((tx - px) / pw, (ty - py) / ph))
            color = (
                s.stroke_color
                or s.fill_color
                or DEFAULT_CHART_PALETTE[si % len(DEFAULT_CHART_PALETTE)]
            )
            kids.append(
                _path_child(
                    px, py, pw, ph,
                    ShapePath(segments=tuple(segs)),
                    stroke=color,
                    stroke_pt=1.75,
                )
            )


def _emit_bar(
    kids: list[IRShapeChild],
    is_hbar: bool,
    px: float,
    py: float,
    pw: float,
    ph: float,
    v_lo: float,
    v_span: float,
    ci: int,
    n_cats: int,
    offset: float,
    thick: float,
    v0: float,
    v1: float,
    color: str,
) -> None:
    f0 = (v0 - v_lo) / v_span
    f1 = (v1 - v_lo) / v_span
    lo_f, hi_f = (f0, f1) if f0 <= f1 else (f1, f0)
    if is_hbar:
        slot = ph / n_cats
        by = py + (n_cats - 1 - ci) * slot + offset
        bx = px + lo_f * pw
        bw = (hi_f - lo_f) * pw
        if bw > 1.0:
            kids.append(_rect_child(bx, by, bw, thick, fill=color))
    else:
        slot = pw / n_cats
        bx = px + ci * slot + offset
        by = py + ph - hi_f * ph
        bh = (hi_f - lo_f) * ph
        if bh > 1.0:
            kids.append(_rect_child(bx, by, thick, bh, fill=color))


def _render_pie(
    kids: list[IRShapeChild],
    spec: ChartSpec,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    if not spec.series:
        return
    s0 = spec.series[0]
    vals = [max(0.0, v or 0.0) for v in s0.values]
    total = sum(vals)
    if total <= 0:
        return
    side = min(w, h)
    cx = x + (w - side) / 2.0
    cy = y + (h - side) / 2.0
    inner = (spec.hole_size_pct / 100.0) if spec.kind == "doughnut" else 0.0
    angle = -math.pi / 2.0
    for i, val in enumerate(vals):
        if val <= 0:
            continue
        sweep = (val / total) * (2.0 * math.pi)
        color = (
            s0.point_colors[i]
            if i < len(s0.point_colors) and s0.point_colors[i]
            else DEFAULT_CHART_PALETTE[i % len(DEFAULT_CHART_PALETTE)]
        )
        path = _pie_wedge_path(angle, angle + sweep, inner_r=inner)
        kids.append(
            _path_child(cx, cy, side, side, path, fill=color, stroke="#ffffff", stroke_pt=0.75)
        )
        angle += sweep


def _render_scatter(
    kids: list[IRShapeChild],
    spec: ChartSpec,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    xs = [v for s in spec.series for v in s.x_values if v is not None]
    ys = [v for s in spec.series for v in s.values if v is not None]
    if not xs or not ys:
        return
    x_lo, x_hi, x_step = _nice_scale(min(xs), max(xs))
    y_lo, y_hi, y_step = _nice_scale(min(ys), max(ys))
    y_lbl_w = _EMU_PER_PT * 28.0
    x_lbl_h = _EMU_PER_PT * 18.0
    px = x + y_lbl_w
    py = y + _EMU_PER_PT * 4.0
    pw = max(_EMU_PER_PT * 20.0, w - y_lbl_w - _EMU_PER_PT * 4.0)
    ph = max(_EMU_PER_PT * 20.0, h - x_lbl_h - _EMU_PER_PT * 6.0)
    x_span = max(x_hi - x_lo, 1e-9)
    y_span = max(y_hi - y_lo, 1e-9)

    cur = y_lo
    while cur <= y_hi + y_step * 1e-4:
        ty = py + ph - ((cur - y_lo) / y_span) * ph
        kids.append(_line_child(px, ty, px + pw, ty, color="#d9d9d9", width_pt=0.5))
        kids.append(
            _text_child(
                x, ty - _EMU_PER_PT * 7.0,
                y_lbl_w - _EMU_PER_PT * 4.0, _EMU_PER_PT * 14.0,
                _format_tick(cur), size_pt=8.5, align="right",
            )
        )
        cur += y_step
    cur = x_lo
    while cur <= x_hi + x_step * 1e-4:
        tx = px + ((cur - x_lo) / x_span) * pw
        kids.append(_line_child(tx, py, tx, py + ph, color="#d9d9d9", width_pt=0.5))
        kids.append(
            _text_child(
                tx - _EMU_PER_PT * 16.0, py + ph + _EMU_PER_PT * 2.0,
                _EMU_PER_PT * 32.0, x_lbl_h,
                _format_tick(cur), size_pt=8.5, align="center",
            )
        )
        cur += x_step

    dot = _EMU_PER_PT * 4.5
    for si, s in enumerate(spec.series):
        color = (
            s.fill_color
            or s.stroke_color
            or DEFAULT_CHART_PALETTE[si % len(DEFAULT_CHART_PALETTE)]
        )
        for xv, yv in zip(s.x_values, s.values, strict=False):
            if xv is None or yv is None:
                continue
            dx = px + ((xv - x_lo) / x_span) * pw - dot / 2.0
            dy = py + ph - ((yv - y_lo) / y_span) * ph - dot / 2.0
            kids.append(
                IRShapeChild(
                    x_emu=dx,
                    y_emu=dy,
                    width_emu=dot,
                    height_emu=dot,
                    preset="ellipse",
                    fill=IRShapeFillSolid(color=color),
                    stroke=IRShapeStrokeNone(),
                )
            )


def _render_radar(
    kids: list[IRShapeChild],
    spec: ChartSpec,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    n_cats = max(len(spec.categories), max((len(s.values) for s in spec.series), default=0))
    if n_cats < 3:
        return
    _, d_max = _data_bounds(spec)
    _, v_hi, _ = _nice_scale(0.0, d_max)
    side = min(w, h)
    bx = x + (w - side) / 2.0
    by = y + (h - side) / 2.0
    r_max = 0.42
    for ring in (0.25, 0.5, 0.75, 1.0):
        r = r_max * ring
        pts = [
            (0.5 + r * math.cos(-math.pi / 2.0 + 2.0 * math.pi * i / n_cats),
             0.5 + r * math.sin(-math.pi / 2.0 + 2.0 * math.pi * i / n_cats))
            for i in range(n_cats)
        ]
        segs: list[Any] = [PathMoveTo(pts[0][0], pts[0][1])]
        segs.extend(PathLineTo(px_, py_) for px_, py_ in pts[1:])
        segs.append(PathClose())
        kids.append(
            _path_child(
                bx, by, side, side,
                ShapePath(segments=tuple(segs)),
                stroke="#d9d9d9",
                stroke_pt=0.5,
            )
        )
    for si, s in enumerate(spec.series):
        pts = []
        for i in range(n_cats):
            val = max(0.0, (s.values[i] if i < len(s.values) else 0.0) or 0.0)
            r = r_max * (val / max(v_hi, 1e-9))
            ang = -math.pi / 2.0 + 2.0 * math.pi * i / n_cats
            pts.append((0.5 + r * math.cos(ang), 0.5 + r * math.sin(ang)))
        segs = [PathMoveTo(pts[0][0], pts[0][1])]
        segs.extend(PathLineTo(px_, py_) for px_, py_ in pts[1:])
        segs.append(PathClose())
        color = (
            s.stroke_color
            or s.fill_color
            or DEFAULT_CHART_PALETTE[si % len(DEFAULT_CHART_PALETTE)]
        )
        kids.append(
            _path_child(
                bx, by, side, side,
                ShapePath(segments=tuple(segs)),
                stroke=color,
                stroke_pt=1.5,
            )
        )


def parse_chart_drawing(
    chart_xml: str,
    container: XmlNode,
    anchor: XmlNode | None,
    ctx: ParseCtx,
    *,
    chart_payload: ChartPayload | None = None,
) -> IRInlineShape | None:
    """Parse ``word/charts/chart*.xml`` and return a grouped vector shape."""
    try:
        spec = parse_chart_xml(chart_xml, theme=ctx.theme)
    except Exception:
        return None
    if spec is None:
        return None
    return build_chart_shape(spec, container, anchor, ctx, chart_payload=chart_payload)


def _dsp_fill_stroke(
    sp_pr: XmlNode | None, ctx: ParseCtx
) -> tuple[IRShapeFill | None, IRShapeStroke | None]:
    if sp_pr is None:
        return None, None
    fill: IRShapeFill | None = None
    if el(sp_pr, "a:noFill") is not None:
        fill = IRShapeFillNone()
    else:
        solid = el(sp_pr, "a:solidFill")
        if solid is not None:
            srgb = el(solid, "a:srgbClr")
            val = attr(srgb, "val") if srgb is not None else None
            if val is None:
                scheme = el(solid, "a:schemeClr")
                if scheme is not None:
                    slot = attr(scheme, "val")
                    val = theme_color(ctx.theme, {
                        "tx1": "dk1", "tx2": "dk2", "bg1": "lt1", "bg2": "lt2",
                    }.get(slot or "", slot or ""))
            if val:
                fill = IRShapeFillSolid(color=f"#{val.lower()}")
    stroke: IRShapeStroke | None = None
    ln = el(sp_pr, "a:ln")
    if ln is not None:
        if el(ln, "a:noFill") is not None:
            stroke = IRShapeStrokeNone()
        else:
            solid = el(ln, "a:solidFill")
            srgb = el(solid, "a:srgbClr") if solid is not None else None
            val = attr(srgb, "val") if srgb is not None else None
            if val is None and solid is not None:
                scheme = el(solid, "a:schemeClr")
                if scheme is not None:
                    slot = attr(scheme, "val")
                    val = theme_color(ctx.theme, {
                        "tx1": "dk1", "tx2": "dk2", "bg1": "lt1", "bg2": "lt2",
                    }.get(slot or "", slot or ""))
            if val:
                w_n = outline_width_emu(ln)
                stroke = IRShapeStrokeSolid(
                    color=f"#{val.lower()}",
                    width_pt=1.0 if w_n is None else w_n / _EMU_PER_PT,
                )
    return fill, stroke


def _dsp_text_blocks(tx_body: XmlNode | None) -> tuple[IRBlock, ...] | None:
    if tx_body is None:
        return None
    paras: list[IRBlock] = []
    for ap in els(tx_body, "a:p"):
        runs: list[IRInlineRun] = []
        p_pr = el(ap, "a:pPr")
        algn = attr(p_pr, "algn") if p_pr is not None else None
        align: Literal["left", "center", "right"] = (
            "center" if algn == "ctr" else ("right" if algn == "r" else "left")
        )
        for ar in els(ap, "a:r"):
            at = el(ar, "a:t")
            txt = text_of(at) if at is not None else ""
            if not txt:
                continue
            r_pr = el(ar, "a:rPr")
            sz_raw = num_attr(r_pr, "sz") if r_pr is not None else None
            bold = attr(r_pr, "b") in ("1", "true") if r_pr is not None else False
            color_hex: str | None = None
            if r_pr is not None:
                sf = el(r_pr, "a:solidFill")
                sc = el(sf, "a:srgbClr") if sf is not None else None
                if sc is not None:
                    color_hex = attr(sc, "val")
            runs.append(
                IRInlineRun(
                    text=txt,
                    props=IRRunProps(
                        font_ascii=_DEFAULT_FONT,
                        font_h_ansi=_DEFAULT_FONT,
                        size_half_points=(sz_raw / 50.0) if sz_raw else 20.0,
                        bold=True if bold else None,
                        color=color_hex,
                    ),
                )
            )
        if runs:
            paras.append(
                IRParagraph(
                    props=IRParaProps(align=align, space_before_twips=0.0, space_after_twips=0.0),
                    inlines=tuple(runs),
                )
            )
    return tuple(paras) if paras else None


def parse_diagram_drawing(
    drawing_xml: str,
    container: XmlNode,
    anchor: XmlNode | None,
    ctx: ParseCtx,
    *,
    diagram_payload: DiagramPayload | None = None,
) -> IRInlineShape | None:
    """Parse a Diagram ``word/diagrams/drawing*.xml`` (``dsp:drawing``) into a grouped shape."""
    try:
        nodes = parse_xml(drawing_xml, "word/diagrams/drawing.xml")
    except Exception:
        return None
    sp_tree = None
    for n in nodes:
        sp_tree = find_deep(n, "dsp:spTree")
        if sp_tree is not None:
            break
    if sp_tree is None:
        return None

    kids: list[IRShapeChild] = []
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")

    def walk_tree(node: XmlNode) -> None:
        nonlocal min_x, min_y, max_x, max_y
        for child in children(node):
            if child.tagName == "dsp:sp":
                sp_pr = el(child, "dsp:spPr")
                x_e, y_e, cx_e, cy_e = xfrm_rect(sp_pr)
                if cx_e is None or cy_e is None or cx_e <= 0 or cy_e <= 0:
                    continue
                min_x = min(min_x, x_e)
                min_y = min(min_y, y_e)
                max_x = max(max_x, x_e + cx_e)
                max_y = max(max_y, y_e + cy_e)
                prst_geom = el(sp_pr, "a:prstGeom") if sp_pr is not None else None
                prst = attr(prst_geom, "prst") if prst_geom is not None else None
                cust_geom = el(sp_pr, "a:custGeom") if sp_pr is not None else None
                custom = parse_cust_geom(cust_geom, ctx) if cust_geom is not None else None
                xfrm = el(sp_pr, "a:xfrm") if sp_pr is not None else None
                rot = num_attr(xfrm, "rot")
                fill, stroke = _dsp_fill_stroke(sp_pr, ctx)
                text = _dsp_text_blocks(el(child, "dsp:txBody"))
                kids.append(
                    IRShapeChild(
                        x_emu=x_e,
                        y_emu=y_e,
                        width_emu=cx_e,
                        height_emu=cy_e,
                        preset=prst or "rect",
                        custom=custom,
                        rotation_deg=None if (rot is None or rot == 0) else rot / 60000.0,
                        fill=fill,
                        stroke=stroke,
                        text=text,
                        text_vertical_anchor="ctr",
                    )
                )
            elif child.tagName == "dsp:grpSp":
                walk_tree(child)

    walk_tree(sp_tree)
    if not kids or not math.isfinite(min_x):
        return None

    extent = el(container, "wp:extent")
    ext_w = num_attr(extent, "cx")
    ext_h = num_attr(extent, "cy")
    w = ext_w or max(max_x - min_x, _EMU_PER_PT)
    h = ext_h or max(max_y - min_y, _EMU_PER_PT)
    # Diagram drawing coordinates (dsp:spTree) live in the [0..extent] canvas
    # with explicit vertical/horizontal padding around the layout shapes.
    # Preserve that canvas when shapes sit within [0..extent] instead of
    # cropping min_x/min_y and stretching shapes vertically.
    if (
        ext_w is not None
        and ext_h is not None
        and min_x >= -_EMU_PER_PT * 2.0
        and min_y >= -_EMU_PER_PT * 2.0
        and max_x <= ext_w + _EMU_PER_PT * 4.0
        and max_y <= ext_h + _EMU_PER_PT * 4.0
    ):
        child_off_x = 0.0
        child_off_y = 0.0
        child_ext_x = max(ext_w, max_x, 1.0)
        child_ext_y = max(ext_h, max_y, 1.0)
    else:
        child_off_x = min_x
        child_off_y = min_y
        child_ext_x = max(max_x - min_x, 1.0)
        child_ext_y = max(max_y - min_y, 1.0)
    group = IRShapeGroup(
        child_off_x_emu=child_off_x,
        child_off_y_emu=child_off_y,
        child_ext_x_emu=child_ext_x,
        child_ext_y_emu=child_ext_y,
        children=tuple(kids),
    )
    kwargs: dict[str, Any] = {
        "preset": "rect",
        "group": group,
        "width_emu": w,
        "height_emu": h,
    }
    if diagram_payload is not None:
        kwargs["diagram_payload"] = diagram_payload
    if anchor is not None:
        apply_shape_anchor(kwargs, anchor, ctx)
    apply_drawing_ids(kwargs, container)
    return IRInlineShape(**kwargs)
