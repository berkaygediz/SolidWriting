# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DrawingML image XML, anchors, and shared picture/shape layout helpers."""

from __future__ import annotations

from typing import Literal

from unified_libs.xml.write import el

from solidwriting.formats.docx._document_writer.context import PartCtx, drawing_id_attrs
from solidwriting.formats.docx.rel_writer import REL
from solidwriting.formats.docx.units import _round_half_up
from solidwriting.formats.export_units import px_to_emu
from solidwriting.model.document import ImageBlock


def _anchor_wrap_el(
    wrap: Literal["block", "square"] | None, wrap_xml: str | None = None
) -> str:
    """The single wrap child of a ``wp:anchor``.

    ECMA-376 wants exactly one ``wp:wrapX`` element between ``wp:extent`` and ``wp:docPr``, so
    the choice belongs to the object's own ``wrap`` and not to the mere presence of an anchor.
    ``wp:anchor`` names the POSITION reference and ``wp:wrapSquare`` the TEXT FLOW; they are
    orthogonal, which is why OOXML can keep an anchored picture beside its paragraph and still
    let the text flow round it. Emitting ``wp:wrapNone`` unconditionally - as this writer
    would - threw the wrap away on every round trip.
    """
    if wrap_xml:
        return wrap_xml
    if wrap == "square":
        return el("wp:wrapSquare", {"wrapText": "bothSides"})
    return el("wp:wrapNone")


def _doc_pr_attrs(
    ctx: PartCtx, name: str, alt_text: str | None
) -> dict[str, str | int]:
    attrs: dict[str, str | int] = {"id": ctx.nextId(), "name": name}
    if alt_text:
        attrs["descr"] = alt_text
    return attrs


def image_paragraph_xml(
    img: ImageBlock, ctx: PartCtx, *, inline: bool = False, run_properties: str = ""
) -> str:
    # Linked ("Link to File") image: no packed bytes - re-emit the external URL.
    if img.external_src:
        rel_id = ctx.rels.add(REL["image"], img.external_src, True)
    else:
        target = ctx.media.resolve(img.src)
        if target is None and img.media_id:
            target = ctx.media.resolve(f"sw-media:{img.media_id}")
        if target is None:
            ctx.warn("image-unresolved", img.src)
            return "" if inline else el("w:p")
        rel_id = ctx.rels.add(REL["image"], target)
    blip_attr: dict[str, str] = (
        {"r:link": rel_id} if img.external_src else {"r:embed": rel_id}
    )
    svg_extension = ""
    if img.svg_src or img.svg_media_id:
        svg_target = ctx.media.resolve(img.svg_src, svg=True) if img.svg_src else None
        if svg_target is None and img.svg_media_id:
            svg_target = ctx.media.resolve(f"sw-media:{img.svg_media_id}", svg=True)
        if svg_target is None:
            ctx.warn("image-svg-companion-unpreserved", "The SVG companion bytes are missing.")
        else:
            svg_id = ctx.rels.add(REL["image"], svg_target)
            svg_extension = el(
                "a:extLst",
                None,
                el(
                    "a:ext",
                    {"uri": "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"},
                    el(
                        "asvg:svgBlip",
                        {
                            "xmlns:asvg": "http://schemas.microsoft.com/office/drawing/2016/SVG/main",
                            "r:embed": svg_id,
                        },
                    ),
                ),
            )
    # wp14:anchorId/editId go on the wp:anchor|wp:inline container.
    id_attrs = drawing_id_attrs(img.drawing_id, ctx)
    cx = px_to_emu(img.width_px)
    cy = px_to_emu(img.height_px)
    # a:xfrm@rot - clockwise rotation in 60000ths of a degree (normalized 0..360).
    xfrm_attrs: dict[str, int] | None = None
    if img.rotation:
        xfrm_attrs = {"rot": _round_half_up((((img.rotation % 360) + 360) % 360) * 60000)}
    # a:srcRect crop (insets as 1/1000 of a percent); omitted when there's no crop.
    def pct(frac: float) -> int:
        return _round_half_up(frac * 100000)

    src_rect = (
        el(
            "a:srcRect",
            {
                "l": pct(img.crop.left),
                "t": pct(img.crop.top),
                "r": pct(img.crop.right),
                "b": pct(img.crop.bottom),
            },
        )
        if img.crop is not None
        else ""
    )
    graphic = el(
        "a:graphic",
        None,
        el(
            "a:graphicData",
            {"uri": "http://schemas.openxmlformats.org/drawingml/2006/picture"},
            el(
                "pic:pic",
                None,
                el(
                    "pic:nvPicPr",
                    None,
                    el("pic:cNvPr", {"id": 0, "name": "image"}) + el("pic:cNvPicPr"),
                )
                + el(
                    "pic:blipFill",
                    None,
                    el("a:blip", blip_attr, svg_extension)
                    + src_rect
                    + el("a:stretch", None, el("a:fillRect")),
                )
                + el(
                    "pic:spPr",
                    None,
                    el(
                        "a:xfrm",
                        xfrm_attrs,
                        el("a:off", {"x": 0, "y": 0}) + el("a:ext", {"cx": cx, "cy": cy}),
                    )
                    + el("a:prstGeom", {"prst": "rect"}, el("a:avLst")),
                ),
            ),
        ),
    )

    # Anchored behind/in-front image: re-emit as a wp:anchor, keeping its own wrap.
    if img.anchor is not None:
        a = img.anchor
        anchor = el(
            "wp:anchor",
            {
                **id_attrs,
                "distT": 0,
                "distB": 0,
                "distL": 0,
                "distR": 0,
                "simplePos": 0,
                # relativeHeight is an unsigned int in OOXML; clamp a negative z.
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
            + _anchor_wrap_el(img.wrap, img.wrap_xml)
            + el("wp:docPr", _doc_pr_attrs(ctx, "image", img.alt_text))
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
            + el("wp:docPr", _doc_pr_attrs(ctx, "image", img.alt_text))
            + graphic,
        ),
    )
    if inline:
        return el("w:r", None, run_properties + drawing)
    align = "center" if img.align == "center" else "right" if img.align == "right" else "left"
    # Pin zero paragraph spacing + single line so OOXML lays the image flush.
    # w:spacing precedes w:jc in the CT_PPr schema sequence.
    spacing = el("w:spacing", {"w:before": 0, "w:after": 0, "w:line": 240, "w:lineRule": "auto"})
    return el(
        "w:p",
        None,
        el("w:pPr", None, spacing + el("w:jc", {"w:val": align}))
        + el("w:r", None, drawing),
    )
