# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DrawingML shape, group, and text-box XML emission."""

from __future__ import annotations

import re
from typing import Literal

from unified_libs.xml.write import el

from solidwriting.formats.docx._document_writer.blocks import emit_blocks
from solidwriting.formats.docx._document_writer.context import PartCtx, drawing_id_attrs
from solidwriting.formats.docx._document_writer.images import (
    _anchor_wrap_el,
    _doc_pr_attrs,
)
from solidwriting.formats.docx.content_types_writer import CT
from solidwriting.formats.docx.mappings import hex_color
from solidwriting.formats.docx.rel_writer import REL, RelManager, rels_xml
from solidwriting.formats.docx.units import _round_half_up
from solidwriting.formats.export_units import px_to_emu
from solidwriting.model.document import (
    ShapeBlock,
    ShapeFillNone,
    ShapeGroup,
    ShapeGroupChild,
    ShapePath,
    ShapeStrokeNone,
)

# EMU per point - a:ln@w (outline width) is in EMU.
EMU_PER_PT = 12700

# The path coordinate space a custom geometry is emitted in (a:path@w/@h).
CUSTOM_PATH_UNIT = 100000

WPS_URI = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
WPG_URI = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
CHART_URI = "http://schemas.openxmlformats.org/drawingml/2006/chart"
DIAGRAM_URI = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_RE_EXTERNAL_DATA_RID = re.compile(r'(<c:externalData\b[^>]*\br:id=")[^"]*(")')
_RE_DGM_EXT_RID = re.compile(r'(<dsp:dataModelExt\b[^>]*\brelId=")[^"]*(")')


def cust_geom_xml(path: ShapePath) -> str:

    def pt(x: float, y: float) -> str:
        return el(
            "a:pt",
            {"x": _round_half_up(x * CUSTOM_PATH_UNIT), "y": _round_half_up(y * CUSTOM_PATH_UNIT)},
        )

    segs = ""
    for seg in path.segments:
        if seg.type == "moveTo":
            segs += el("a:moveTo", None, pt(seg.x, seg.y))
        elif seg.type == "lineTo":
            segs += el("a:lnTo", None, pt(seg.x, seg.y))
        elif seg.type == "cubicBezierTo":
            segs += el(
                "a:cubicBezTo",
                None,
                pt(seg.x1, seg.y1) + pt(seg.x2, seg.y2) + pt(seg.x, seg.y),
            )
        else:
            segs += el("a:close")
    return el(
        "a:custGeom",
        None,
        el("a:avLst")
        + el("a:gdLst")
        + el("a:ahLst")
        + el("a:cxnLst")
        + el("a:rect", {"l": 0, "t": 0, "r": CUSTOM_PATH_UNIT, "b": CUSTOM_PATH_UNIT})
        + el(
            "a:pathLst",
            None,
            el("a:path", {"w": CUSTOM_PATH_UNIT, "h": CUSTOM_PATH_UNIT}, segs),
        ),
    )


def wsp_xml(
    shape: ShapeBlock,
    ctx: PartCtx,
    off_x: float,
    off_y: float,
    ext_cx: float,
    ext_cy: float,
) -> str:
    # Fill: solid → a:solidFill; explicit none → a:noFill; absent → omit (default).
    # A capture-only gradFill/pattFill is re-emitted verbatim INSTEAD of a
    # modeled fill. A capture-only picture fill rebuilds its `a:blipFill` from
    # the content address with a fresh rId. Only one of the three is ever
    # set; prefer the modeled fill, then the verbatim subtree, then the picture.
    fill_xml = ""
    if shape.fill is not None:
        if isinstance(shape.fill, ShapeFillNone):
            fill_xml = el("a:noFill")
        else:
            fill_xml = el(
                "a:solidFill", None, el("a:srgbClr", {"val": hex_color(shape.fill.color)})
            )
    elif shape.fill_extra_xml is not None:
        fill_xml = shape.fill_extra_xml
    elif shape.fill_image_src or shape.fill_image_media_id:
        target = ctx.media.resolve(shape.fill_image_src) if shape.fill_image_src else None
        if target is None and shape.fill_image_media_id:
            target = ctx.media.resolve(f"sw-media:{shape.fill_image_media_id}")
        if target is None:
            ctx.warn(
                "shape-fill-picture-unpreserved",
                "The shape picture fill bytes were missing — the fill was not written out.",
            )
        else:
            rel_id = ctx.rels.add(REL["image"], target)
            fill_xml = el(
                "a:blipFill",
                None,
                el("a:blip", {"r:embed": rel_id})
                + el("a:stretch", None, el("a:fillRect")),
            )
    # Outline: a:ln with a width + solidFill + optional a:prstDash; explicit none →
    # a:noFill inside a:ln; absent → omit (default). w (EMU) rounds the point width.
    ln_xml = ""
    if shape.stroke is not None:
        if isinstance(shape.stroke, ShapeStrokeNone):
            ln_xml = el("a:ln", None, el("a:noFill"))
        else:
            dash_xml = el("a:prstDash", {"val": shape.stroke.dash}) if shape.stroke.dash else ""
            ln_xml = el(
                "a:ln",
                {"w": _round_half_up(shape.stroke.width_pt * EMU_PER_PT)},
                el("a:solidFill", None, el("a:srgbClr", {"val": hex_color(shape.stroke.color)}))
                + dash_xml,
            )
    # Effects: a capture-only a:effectLst/a:effectDag re-emitted verbatim
    # AFTER a:ln (the schema order inside a:spPr).
    effect_xml = shape.effect_extra_xml if shape.effect_extra_xml is not None else ""

    # a:avLst - the parametric adjust guides (name → `val N` formula).
    av_lst_xml = el(
        "a:avLst",
        None,
        "".join(
            el("a:gd", {"name": name, "fmla": f"val {_round_half_up(v)}"})
            for name, v in (shape.geometry.adjust or {}).items()
        ),
    )
    # a:xfrm@rot - clockwise rotation in 60000ths of a degree (normalized 0..360).
    xfrm_attrs: dict[str, int] | None = None
    if shape.rotation:
        xfrm_attrs = {"rot": _round_half_up((((shape.rotation % 360) + 360) % 360) * 60000)}
    # Geometry: a freeform a:custGeom when a custom path is present, else the preset.
    geom_xml = (
        cust_geom_xml(shape.geometry.custom)
        if shape.geometry.custom is not None
        else el("a:prstGeom", {"prst": shape.geometry.preset}, av_lst_xml)
    )
    sp_pr = el(
        "wps:spPr",
        None,
        el(
            "a:xfrm",
            xfrm_attrs,
            el("a:off", {"x": off_x, "y": off_y}) + el("a:ext", {"cx": ext_cx, "cy": ext_cy}),
        )
        + geom_xml
        + fill_xml
        + ln_xml
        + effect_xml,
    )
    # Text box body: wps:txbx → w:txbxContent (an empty w:p when the body is empty).
    txbx_xml = ""
    if shape.text is not None:
        inner = emit_blocks(shape.text.blocks, 0, ctx) if len(shape.text.blocks) > 0 else el("w:p")
        txbx_xml = el("wps:txbx", None, el("w:txbxContent", None, inner))
    body_attrs: dict[str, str | int] = {
        "rot": 0, "anchor": shape.text.vertical_anchor if shape.text else "ctr"
    }
    if shape.text is not None and shape.text.wrap_none:
        body_attrs["wrap"] = "none"
    if shape.text is not None and shape.text.insets_px is not None:
        for name, value in zip(("lIns", "tIns", "rIns", "bIns"), shape.text.insets_px, strict=True):
            if value is not None:
                body_attrs[name] = px_to_emu(value)
    return el(
        "wps:wsp",
        None,
        el("wps:cNvPr", {"id": ctx.nextId(), "name": "Shape"})
        + el("wps:cNvSpPr")
        + sp_pr
        + txbx_xml
        + el(
            "wps:bodyPr",
            body_attrs,
            el("a:spAutoFit") if shape.text is not None and shape.text.auto_fit else "",
        ),
    )


def group_child_xml(child: ShapeGroupChild, ctx: PartCtx) -> str:
    s = child.shape
    off_x = px_to_emu(child.x_px)
    off_y = px_to_emu(child.y_px)
    cx = px_to_emu(s.width_px)
    cy = px_to_emu(s.height_px)
    if s.group is not None:
        return group_shape_xml("wpg:grpSp", s, s.group, ctx, off_x, off_y, cx, cy)
    return wsp_xml(s, ctx, off_x, off_y, cx, cy)


def group_shape_xml(
    tag: Literal["wpg:wgp", "wpg:grpSp"],
    shape: ShapeBlock,
    group: ShapeGroup,
    ctx: PartCtx,
    off_x: float,
    off_y: float,
    ext_cx: float,
    ext_cy: float,
) -> str:
    rot_attrs: dict[str, int] | None = None
    if shape.rotation:
        rot_attrs = {"rot": _round_half_up((((shape.rotation % 360) + 360) % 360) * 60000)}
    grp_sp_pr = el(
        "wpg:grpSpPr",
        None,
        el(
            "a:xfrm",
            rot_attrs,
            el("a:off", {"x": off_x, "y": off_y})
            + el("a:ext", {"cx": ext_cx, "cy": ext_cy})
            + el(
                "a:chOff",
                {
                    "x": px_to_emu(group.child_offset_x_px),
                    "y": px_to_emu(group.child_offset_y_px),
                },
            )
            + el(
                "a:chExt",
                {
                    "cx": px_to_emu(group.child_extent_x_px),
                    "cy": px_to_emu(group.child_extent_y_px),
                },
            ),
        ),
    )
    children = "".join(group_child_xml(c, ctx) for c in group.children)
    return el(
        tag,
        None,
        el("wpg:cNvPr", {"id": ctx.nextId(), "name": "Group"})
        + el("wpg:cNvGrpSpPr")
        + grp_sp_pr
        + children,
    )


def _emit_native_chart_graphic(shape: ShapeBlock, ctx: PartCtx) -> str | None:
    chart = shape.chart
    if chart is None or ctx.add_opc_part is None or ctx.next_part_index is None:
        return None
    idx = ctx.next_part_index("chart")
    chart_part = f"word/charts/chart{idx}.xml"
    chart_rels = RelManager()
    chart_xml = chart.chart_xml
    if chart.xlsx_bytes is not None:
        xlsx_part = f"word/embeddings/chart{idx}.xlsx"
        ctx.add_opc_part(xlsx_part, chart.xlsx_bytes, None)
        if ctx.ensure_content_extension is not None:
            ctx.ensure_content_extension("xlsx", CT["xlsx"])
        xlsx_rid = chart_rels.add(REL["package"], f"../embeddings/chart{idx}.xlsx")
        if _RE_EXTERNAL_DATA_RID.search(chart_xml):
            chart_xml = _RE_EXTERNAL_DATA_RID.sub(
                rf"\g<1>{xlsx_rid}\g<2>", chart_xml, count=1
            )
        elif "</c:chartSpace>" in chart_xml:
            chart_xml = chart_xml.replace(
                "</c:chartSpace>",
                f'<c:externalData r:id="{xlsx_rid}"><c:autoUpdate val="0"/></c:externalData>'
                "</c:chartSpace>",
                1,
            )
    if chart.style_xml:
        style_part = f"word/charts/style{idx}.xml"
        ctx.add_opc_part(style_part, chart.style_xml, CT["chartStyle"])
        chart_rels.add(REL["chartStyle"], f"style{idx}.xml")
    if chart.colors_xml:
        colors_part = f"word/charts/colors{idx}.xml"
        ctx.add_opc_part(colors_part, chart.colors_xml, CT["chartColors"])
        chart_rels.add(REL["chartColors"], f"colors{idx}.xml")
    ctx.add_opc_part(chart_part, chart_xml, CT["chart"])
    if not chart_rels.is_empty():
        ctx.add_opc_part(
            f"word/charts/_rels/chart{idx}.xml.rels",
            rels_xml(chart_rels.list_rels()),
            None,
        )
    rel_id = ctx.rels.add(REL["chart"], f"charts/chart{idx}.xml")
    return el(
        "a:graphic",
        None,
        el(
            "a:graphicData",
            {"uri": CHART_URI},
            el("c:chart", {"xmlns:c": CHART_URI, "xmlns:r": _R_NS, "r:id": rel_id}),
        ),
    )


def _emit_native_diagram_graphic(shape: ShapeBlock, ctx: PartCtx) -> str | None:
    sa = shape.diagram
    if (
        sa is None
        or not sa.data_xml
        or ctx.add_opc_part is None
        or ctx.next_part_index is None
    ):
        return None
    idx = ctx.next_part_index("diagram")
    drawing_rid: str | None = None
    if sa.drawing_xml:
        ctx.add_opc_part(
            f"word/diagrams/drawing{idx}.xml", sa.drawing_xml, CT["diagramDrawing"]
        )
        drawing_rid = ctx.rels.add(REL["diagramDrawing"], f"diagrams/drawing{idx}.xml")
    data_xml = sa.data_xml
    if drawing_rid and _RE_DGM_EXT_RID.search(data_xml):
        data_xml = _RE_DGM_EXT_RID.sub(rf"\g<1>{drawing_rid}\g<2>", data_xml, count=1)
    ctx.add_opc_part(f"word/diagrams/data{idx}.xml", data_xml, CT["diagramData"])
    dm_rid = ctx.rels.add(REL["diagramData"], f"diagrams/data{idx}.xml")
    rel_attrs: dict[str, str] = {
        "xmlns:dgm": DIAGRAM_URI,
        "xmlns:r": _R_NS,
        "r:dm": dm_rid,
    }
    if sa.layout_xml:
        ctx.add_opc_part(
            f"word/diagrams/layout{idx}.xml", sa.layout_xml, CT["diagramLayout"]
        )
        rel_attrs["r:lo"] = ctx.rels.add(REL["diagramLayout"], f"diagrams/layout{idx}.xml")
    if sa.quick_style_xml:
        ctx.add_opc_part(
            f"word/diagrams/quickStyle{idx}.xml",
            sa.quick_style_xml,
            CT["diagramQuickStyle"],
        )
        rel_attrs["r:qs"] = ctx.rels.add(
            REL["diagramQuickStyle"], f"diagrams/quickStyle{idx}.xml"
        )
    if sa.colors_xml:
        ctx.add_opc_part(
            f"word/diagrams/colors{idx}.xml", sa.colors_xml, CT["diagramColors"]
        )
        rel_attrs["r:cs"] = ctx.rels.add(REL["diagramColors"], f"diagrams/colors{idx}.xml")
    return el(
        "a:graphic",
        None,
        el("a:graphicData", {"uri": DIAGRAM_URI}, el("dgm:relIds", rel_attrs)),
    )


def shape_paragraph_xml(shape: ShapeBlock, ctx: PartCtx) -> str:
    id_attrs = drawing_id_attrs(shape.drawing_id, ctx)
    cx = px_to_emu(shape.width_px)
    cy = px_to_emu(shape.height_px)

    # Prefer native OOXML Chart or Diagram graphicData when payloads exist,
    # falling back to standard DrawingML group (wpg:wgp) or shape (wps:wsp).
    graphic = _emit_native_chart_graphic(shape, ctx)
    doc_pr_name = "Chart" if graphic is not None else "Shape"
    if graphic is None:
        graphic = _emit_native_diagram_graphic(shape, ctx)
        if graphic is not None:
            doc_pr_name = "Diagram"
    if graphic is None:
        if shape.group is not None:
            payload = group_shape_xml("wpg:wgp", shape, shape.group, ctx, 0, 0, cx, cy)
        else:
            payload = wsp_xml(shape, ctx, 0, 0, cx, cy)
        graphic = el(
            "a:graphic",
            None,
            el("a:graphicData", {"uri": WPG_URI if shape.group else WPS_URI}, payload),
        )
    align = "center" if shape.align == "center" else "right" if shape.align == "right" else "left"

    # Anchored behind/in-front shape: mirrors the image anchor path,
    # and - like it - keeps the shape's own wrap instead of forcing wrapNone.
    if shape.anchor is not None:
        a = shape.anchor
        anchor = el(
            "wp:anchor",
            {
                **id_attrs,
                "distT": 0,
                "distB": 0,
                "distL": 0,
                "distR": 0,
                "simplePos": 0,
                "relativeHeight": max(0, _round_half_up(a.z if a.z is not None else 0)),
                "behindDoc": 1 if a.behind else 0,
                "locked": 0,
                "layoutInCell": 1,
                "allowOverlap": 1,
            },
            el("wp:simplePos", {"x": 0, "y": 0})
            + el(
                "wp:positionH",
                {"relativeFrom": a.rel_from_h},
                el("wp:posOffset", None, str(px_to_emu(a.offset_x_px))),
            )
            + el(
                "wp:positionV",
                {"relativeFrom": a.rel_from_v},
                el("wp:posOffset", None, str(px_to_emu(a.offset_y_px))),
            )
            + el("wp:extent", {"cx": cx, "cy": cy})
            + _anchor_wrap_el(shape.wrap, shape.wrap_xml)
            + el("wp:docPr", _doc_pr_attrs(ctx, doc_pr_name, shape.alt_text))
            + graphic,
        )
        return el("w:p", None, el("w:r", None, el("w:drawing", None, anchor)))

    # Square-wrapped shape (text flows beside it) - round-trips wrap faithfully.
    if shape.wrap == "square":
        anchor = el(
            "wp:anchor",
            {
                **id_attrs,
                "distT": 0,
                "distB": 0,
                "distL": 45720,
                "distR": 45720,
                "simplePos": 0,
                "relativeHeight": 0,
                "behindDoc": 0,
                "locked": 0,
                "layoutInCell": 1,
                "allowOverlap": 1,
            },
            el("wp:simplePos", {"x": 0, "y": 0})
            + el("wp:positionH", {"relativeFrom": "margin"}, el("wp:align", None, align))
            + el("wp:positionV", {"relativeFrom": "paragraph"}, el("wp:posOffset", None, "0"))
            + el("wp:extent", {"cx": cx, "cy": cy})
            + _anchor_wrap_el(shape.wrap, shape.wrap_xml)
            + el("wp:docPr", _doc_pr_attrs(ctx, doc_pr_name, shape.alt_text))
            + graphic,
        )
        return el("w:p", None, el("w:r", None, el("w:drawing", None, anchor)))

    drawing = el(
        "w:drawing",
        None,
        el(
            "wp:inline",
            {**id_attrs, "distT": 0, "distB": 0, "distL": 0, "distR": 0},
            el("wp:extent", {"cx": cx, "cy": cy})
            + el("wp:docPr", _doc_pr_attrs(ctx, doc_pr_name, shape.alt_text))
            + graphic,
        ),
    )
    # Pin zero paragraph spacing + single line (like the image path) so OOXML lays
    # the shape flush.
    spacing = el("w:spacing", {"w:before": 0, "w:after": 0, "w:line": 240, "w:lineRule": "auto"})
    return el(
        "w:p",
        None,
        el("w:pPr", None, spacing + el("w:jc", {"w:val": align}))
        + el("w:r", None, drawing),
    )
