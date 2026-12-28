# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DrawingML inline and anchored image parsing for the DOCX parser."""

from __future__ import annotations

import math
from typing import Any

from unified_libs.ooxml.chart_writer import ChartPayload, parse_chartex_xml
from unified_libs.ooxml.diagrams import (
    DiagramPayload,
    emit_diagram_parts,
    parse_diagram_data_xml,
)

from solidwriting.formats.docx._parser.anchors import parse_anchor_props
from solidwriting.formats.docx._parser.charts import (
    build_chart_shape,
    parse_chart_drawing,
    parse_diagram_drawing,
)
from solidwriting.formats.docx._parser.shapes import (
    apply_drawing_ids,
    parse_shape_group_drawing,
    parse_shape_wsp,
)
from solidwriting.formats.docx._parser.state import ParseCtx
from solidwriting.formats.docx.svg_namespaces import svg_embed
from solidwriting.formats.docx.types import IRCrop, IRInline, IRInlineImage
from solidwriting.formats.docx.xml import XmlNode, attr, el, find_deep, num_attr


def parse_drawing(drawing: XmlNode, ctx: ParseCtx) -> IRInline | None:
    """
    DrawingML: w:drawing → wp:inline|wp:anchor → … → a:blip r:embed. The exact
    nesting varies by producer, so the blip is found by deep search.
    """
    anchor = el(drawing, "wp:anchor")
    container = el(drawing, "wp:inline")
    if container is None:
        container = anchor
    if container is None:
        return None
    graphic_data = find_deep(container, "a:graphicData")
    graphic_uri = attr(graphic_data, "uri") if graphic_data is not None else None
    if graphic_uri in (
        "http://schemas.openxmlformats.org/drawingml/2006/chart",
        "http://schemas.microsoft.com/office/drawing/2014/chartex",
    ):
        is_chartex = graphic_uri.endswith("/chartex")
        chart_el = (
            find_deep(graphic_data, "cx:chart" if is_chartex else "c:chart")
            if graphic_data is not None
            else None
        )
        chart_rid = attr(chart_el, "r:id") if chart_el is not None else None
        if chart_rid:
            chart_payload: ChartPayload | None = (
                ctx.chart_package_resolver(chart_rid)
                if ctx.chart_package_resolver is not None
                else None
            )
            chart_xml = (
                chart_payload.chart_xml
                if chart_payload is not None
                else (ctx.part_resolver(chart_rid) if ctx.part_resolver is not None else None)
            )
            if chart_xml:
                theme_items = tuple(sorted(ctx.theme.colors.items()))
                if chart_payload is None:
                    chart_payload = ChartPayload(
                        chart_xml=chart_xml,
                        theme_colors=theme_items,
                    )
                elif not chart_payload.theme_colors and theme_items:
                    chart_payload = ChartPayload(
                        chart_xml=chart_payload.chart_xml,
                        style_xml=chart_payload.style_xml,
                        colors_xml=chart_payload.colors_xml,
                        xlsx_bytes=chart_payload.xlsx_bytes,
                        chart_id=chart_payload.chart_id,
                        theme_colors=theme_items,
                    )
                if is_chartex:
                    spec = parse_chartex_xml(chart_xml, theme=ctx.theme)
                    chart_shape = (
                        build_chart_shape(
                            spec, container, anchor, ctx, chart_payload=chart_payload
                        )
                        if spec is not None
                        else None
                    )
                else:
                    chart_shape = parse_chart_drawing(
                        chart_xml, container, anchor, ctx, chart_payload=chart_payload
                    )
                if chart_shape is not None:
                    return chart_shape
        ctx.warnings.add(
            "chart-skipped",
            "A chart drawing was skipped; chart import and rendering are not supported.",
        )
        return None
    if graphic_uri == "http://schemas.openxmlformats.org/drawingml/2006/diagram":
        rel_ids = find_deep(graphic_data, "dgm:relIds") if graphic_data is not None else None
        dm_rid = attr(rel_ids, "r:dm") if rel_ids is not None else None
        lo_rid = attr(rel_ids, "r:lo") if rel_ids is not None else None
        qs_rid = attr(rel_ids, "r:qs") if rel_ids is not None else None
        cs_rid = attr(rel_ids, "r:cs") if rel_ids is not None else None
        if dm_rid:
            diagram_payload: DiagramPayload | None = (
                ctx.diagram_package_resolver(dm_rid, lo_rid, qs_rid, cs_rid)
                if ctx.diagram_package_resolver is not None
                else None
            )
            diagram_xml = (
                diagram_payload.drawing_xml
                if diagram_payload is not None and diagram_payload.drawing_xml
                else (ctx.diagram_resolver(dm_rid) if ctx.diagram_resolver is not None else None)
            )
            if not diagram_xml and diagram_payload is not None and diagram_payload.data_xml:
                spec_sa = parse_diagram_data_xml(diagram_payload.data_xml)
                if spec_sa is not None:
                    extent_el = el(container, "wp:extent")
                    ew = int(num_attr(extent_el, "cx") or 4572000)
                    eh = int(num_attr(extent_el, "cy") or 2743200)
                    synthesized = emit_diagram_parts(spec_sa, width_emu=ew, height_emu=eh)
                    diagram_xml = synthesized["drawing"]
                    diagram_payload = DiagramPayload(
                        data_xml=diagram_payload.data_xml,
                        layout_xml=diagram_payload.layout_xml or synthesized["layout"],
                        quick_style_xml=(
                            diagram_payload.quick_style_xml or synthesized["quickStyle"]
                        ),
                        colors_xml=diagram_payload.colors_xml or synthesized["colors"],
                        drawing_xml=diagram_xml,
                    )
            if diagram_xml:
                diagram_shape = parse_diagram_drawing(
                    diagram_xml, container, anchor, ctx, diagram_payload=diagram_payload
                )
                if diagram_shape is not None:
                    return diagram_shape
    # A grouped-shapes container (…/wordprocessingGroup → wpg:wgp) - a wps:wsp
    # lives INSIDE it, so this must be checked BEFORE the plain-shape branch.
    wgp = find_deep(container, "wpg:wgp")
    if wgp is not None:
        group = parse_shape_group_drawing(wgp, container, anchor, ctx)
        if group is not None:
            return group
        ctx.warnings.add(
            "shape-skipped",
            "A grouped drawing without any supported member shapes was skipped.",
        )
        return None
    # A DrawingML preset shape (…/wordprocessingShape → wps:wsp) has no a:blip.
    wsp = find_deep(container, "wps:wsp")
    if wsp is not None:
        shape = parse_shape_wsp(wsp, container, anchor, ctx)
        if shape is not None:
            return shape
        ctx.warnings.add(
            "shape-skipped",
            "A drawing shape without a supported geometry (no preset or custom"
            " path) was skipped.",
        )
        return None
    blip = find_deep(container, "a:blip")
    # r:embed = image bytes packaged inside the docx; r:link = a "Link to File"
    # image whose bytes live outside the package. Accept either - the media
    # store resolves an external rel to its URL.
    rel_id = None
    if blip is not None:
        rel_id = attr(blip, "r:embed")
        if rel_id is None:
            rel_id = attr(blip, "r:link")
    if not rel_id:
        ctx.warnings.add(
            "images-skipped", "A drawing without an embedded image reference was skipped."
        )
        return None
    extent = el(container, "wp:extent")
    # assigns widthEmu/heightEmu/crop/rotationDeg/anchor* onto
    # `image` after the literal - collect, then freeze.
    kwargs: dict[str, Any] = {
        "rel_id": rel_id,
        "anchored": anchor is not None,
        "drawing_inline": anchor is None,
    }
    if blip is not None:
        svg_rel_id = svg_embed(blip)
        if svg_rel_id:
            kwargs["svg_rel_id"] = svg_rel_id
        elif svg_rel_id is not None:
            ctx.warnings.add(
                "svg-companion-unresolved",
                "An SVG companion has no embedded image relationship.",
            )
    # wp14:anchorId/editId - OOXML's persistent drawing ids, on the container.
    apply_drawing_ids(kwargs, container)
    cx = num_attr(extent, "cx")
    if cx is not None:
        kwargs["width_emu"] = cx
    cy = num_attr(extent, "cy")
    if cy is not None:
        kwargs["height_emu"] = cy
    # a:srcRect - crop insets in 1/1000 of a percent (so 10% = 10000).
    # Normalize to a 0..1 fraction per edge; skip a degenerate rect.
    src_rect = find_deep(container, "a:srcRect")
    if src_rect is not None:

        def inset(name: str) -> float:
            v = num_attr(src_rect, name)
            return v / 100000 if (v is not None and math.isfinite(v)) else 0.0

        crop = IRCrop(
            left=inset("l"), top=inset("t"), right=inset("r"), bottom=inset("b")
        )
        if (
            (crop.left or crop.top or crop.right or crop.bottom)
            and crop.left + crop.right < 1
            and crop.top + crop.bottom < 1
        ):
            kwargs["crop"] = crop
    # pic spPr a:xfrm@rot - clockwise rotation in 60000ths of a degree.
    pic_sp_pr = find_deep(container, "pic:spPr")
    xfrm = el(pic_sp_pr, "a:xfrm") if pic_sp_pr is not None else None
    pic_rot = num_attr(xfrm, "rot")
    if pic_rot is not None and pic_rot != 0:
        kwargs["rotation_deg"] = pic_rot / 60000
    if anchor is not None:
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
                "images-anchored",
                "Some floating images (overlapping or top-and-bottom wrap) were"
                " placed in the text flow.",
            )
        if ap.wrap_xml:
            kwargs["wrap_xml"] = ap.wrap_xml
    return IRInlineImage(**kwargs)
