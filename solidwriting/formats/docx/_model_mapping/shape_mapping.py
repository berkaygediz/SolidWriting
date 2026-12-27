# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map DOCX inline images and DrawingML shapes onto model media and shapes."""

from __future__ import annotations

from typing import Any, Literal, cast

from solidwriting.formats.docx._model_mapping.defaults import (
    KNOWN_DASHES,
    KNOWN_PRESETS,
    LinkResolver,
)
from solidwriting.formats.docx._model_mapping.mapper_base import _MapperBase
from solidwriting.formats.docx._model_mapping.mapper_helpers import _map_shape_fill
from solidwriting.formats.docx.media import MediaStore
from solidwriting.formats.docx.types import (
    IRInlineImage,
    IRInlineShape,
    IRShapeChild,
    IRShapeStrokeNone,
)
from solidwriting.formats.docx.units import emu_to_px, round2
from solidwriting.model.document import (
    DrawingId,
    ImageAnchor,
    ImageBlock,
    ImageCrop,
    Paragraph,
    ShapeBlock,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapePreset,
    ShapeStroke,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
)


class _ShapesMixin(_MapperBase):
    """Image and shape mapping, including picture fills and text-box bodies."""

    def _map_image(
        self, inline: IRInlineImage, media: MediaStore, para_align: str
    ) -> ImageBlock | None:
        src = media.resolve(inline.rel_id)
        if not src:
            return None  # media store already warned
        if inline.width_emu is None or inline.height_emu is None:
            self._warnings.add(
                "images-unsized", "An image without explicit dimensions was skipped."
            )
            return None
        align = (
            inline.anchor_align
            if inline.anchor_align is not None
            else ("left" if para_align == "justify" else para_align)
        )
        kw: dict[str, Any] = {
            "id": self._id(),
            "revision": 0,
            "src": src,
            "width_px": round2(emu_to_px(inline.width_emu)),
            "height_px": round2(emu_to_px(inline.height_emu)),
            "align": cast(Literal["left", "center", "right"], align),
        }
        # Linked ("Link to File") image: keep the external URL as the portable handle
        # (src is a live-but-non-portable copy of it). Export re-emits r:link.
        external_url = media.external_url(inline.rel_id)
        if external_url:
            kw["external_src"] = external_url
        content_id = media.content_id(inline.rel_id)
        if content_id:
            kw["media_id"] = content_id
        if inline.svg_rel_id:
            svg = media.svg_companion(inline.svg_rel_id)
            if svg is not None:
                kw["svg_src"], kw["svg_media_id"] = svg
        # Preserve the source's 1/100000 crop precision and its visible window.
        if inline.crop is not None:
            kw["crop"] = ImageCrop(
                left=inline.crop.left,
                top=inline.crop.top,
                right=inline.crop.right,
                bottom=inline.crop.bottom,
            )
        # a:xfrm@rot rotation (degrees), rounded like the shape rotation.
        if inline.rotation_deg is not None:
            kw["rotation"] = round2(inline.rotation_deg)
        # wp:inline is the content of its own block-flow paragraph. Preserve
        # that distinction from legacy snapshots with unspecified wrap so
        # layout does not invent generic atomic gaps around the image.
        if not inline.anchored:
            kw["wrap"] = "block"
        # Anchored with square/tight wrap → an honest float; the model flows
        # following text around it.
        elif inline.anchor_wrap == "square":
            kw["wrap"] = "square"
        # A wrapNone anchor → absolutely-positioned behind/in-front image. An
        # anchored square keeps BOTH: the position reference and the text flow.
        if inline.anchor_float is not None:
            a = inline.anchor_float
            kw["anchor"] = ImageAnchor(
                behind=a.behind,
                offset_x_px=round2(emu_to_px(a.offset_x_emu)),
                offset_y_px=round2(emu_to_px(a.offset_y_emu)),
                rel_from_h=a.rel_from_h,
                rel_from_v=a.rel_from_v,
                decorative=True if a.decorative else None,
                z=a.z,
                align=inline.anchor_align,
                valign=inline.anchor_valign,
            )
        # wp14:anchorId/editId - persistent drawing identity, preserved verbatim.
        if inline.anchor_id or inline.edit_id:
            kw["drawing_id"] = DrawingId(anchor_id=inline.anchor_id, edit_id=inline.edit_id)
        if inline.wrap_xml:
            kw["wrap_xml"] = inline.wrap_xml
        if inline.alt_text:
            kw["alt_text"] = inline.alt_text
        return ImageBlock(**kw)

    def _map_shape(
        self,
        inline: IRInlineShape,
        para_align: str,
        media: MediaStore,
        resolve_link: LinkResolver,
    ):
        if inline.width_emu is None or inline.height_emu is None:
            self._warnings.add(
                "shapes-unsized", "A drawing shape without explicit dimensions was skipped."
            )
            return None
        align = (
            inline.anchor_align
            if inline.anchor_align is not None
            else ("left" if para_align == "justify" else para_align)
        )
        shape = self._build_shape_core(inline, align, media, resolve_link)
        # Anchored square/tight wrap → an honest float (text flows beside it).
        if inline.anchored and inline.anchor_wrap == "square":
            object.__setattr__(shape, "wrap", "square")
        # A wrapNone anchor → absolutely-positioned behind/in-front shape. An
        # anchored square keeps BOTH: the position reference and the text flow.
        if inline.anchor_float is not None:
            a = inline.anchor_float
            object.__setattr__(
                shape,
                "anchor",
                ImageAnchor(
                    behind=a.behind,
                    offset_x_px=round2(emu_to_px(a.offset_x_emu)),
                    offset_y_px=round2(emu_to_px(a.offset_y_emu)),
                    rel_from_h=a.rel_from_h,
                    rel_from_v=a.rel_from_v,
                    decorative=True if a.decorative else None,
                    z=a.z,
                    align=inline.anchor_align,
                    valign=inline.anchor_valign,
                ),
            )
        # wp14:anchorId/editId - persistent drawing identity, preserved verbatim.
        if inline.anchor_id or inline.edit_id:
            object.__setattr__(
                shape,
                "drawing_id",
                DrawingId(anchor_id=inline.anchor_id, edit_id=inline.edit_id),
            )
        if inline.wrap_xml:
            object.__setattr__(shape, "wrap_xml", inline.wrap_xml)
        if inline.alt_text:
            object.__setattr__(shape, "alt_text", inline.alt_text)
        if inline.chart_payload is not None:
            object.__setattr__(shape, "chart", inline.chart_payload)
        if inline.diagram_payload is not None:
            object.__setattr__(shape, "diagram", inline.diagram_payload)
        return shape

    def _build_shape_core(
        self,
        parts: IRInlineShape | IRShapeChild,
        align: str,
        media: MediaStore,
        resolve_link: LinkResolver,
    ):
        """
        The geometry/style fields shared by a leaf shape and a group member -
        enough to build a ShapeBlock. Size/anchor/wrap/drawing_id that only a
        top-level shape carries are added by the shape mapper.
        """
        # Recognized presets map through; any other maps to rect (a box) so the
        # shape still round-trips its size/fill/stroke. A group container uses a
        # placeholder rect (never painted) - don't warn about it.
        preset: str = "rect"
        if parts.preset in KNOWN_PRESETS:
            preset = parts.preset
        elif not parts.group:
            self._warnings.add(
                "shape-preset-unsupported",
                f'An unsupported shape preset "{parts.preset}" was imported as a rectangle.',
            )
        geometry_kw: dict[str, Any] = {"preset": cast(ShapePreset, preset)}
        # Adjust handles are only meaningful for the geometry that owns them, so keep
        # them only when the preset mapped through (a rect fallback has none).
        if parts.adjust is not None and preset == parts.preset:
            geometry_kw["adjust"] = parts.adjust
        # Freeform custom geometry (a:custGeom) - the escape hatch; the preset stays
        # as a schema fallback but the painters/export use this path.
        if parts.custom is not None:
            geometry_kw["custom"] = parts.custom
        kw: dict[str, Any] = {
            "id": self._id(),
            "revision": 0,
            "geometry": ShapeGeometry(**geometry_kw),
            "width_px": round2(emu_to_px(0 if parts.width_emu is None else parts.width_emu)),
            "height_px": round2(emu_to_px(0 if parts.height_emu is None else parts.height_emu)),
            "align": cast(Literal["left", "center", "right"], align),
        }
        if parts.rotation_deg is not None:
            kw["rotation"] = round2(parts.rotation_deg)
        if parts.fill is not None:
            kw["fill"] = _map_shape_fill(parts.fill)
        if parts.stroke is not None:
            if isinstance(parts.stroke, IRShapeStrokeNone):
                stroke: ShapeStroke = ShapeStrokeNone()
            else:
                dash = None
                if (
                    parts.stroke.dash
                    and parts.stroke.dash in KNOWN_DASHES
                    and parts.stroke.dash != "solid"
                ):
                    dash = cast(Any, parts.stroke.dash)
                stroke = ShapeStrokeSolid(
                    color=parts.stroke.color,
                    width_pt=round2(parts.stroke.width_pt),
                    dash=dash,
                )
            kw["stroke"] = stroke
        # Capture-only fill/effect extras: verbatim XML, copied 1:1.
        if parts.fill_extra_xml is not None:
            kw["fill_extra_xml"] = parts.fill_extra_xml
        if parts.effect_extra_xml is not None:
            kw["effect_extra_xml"] = parts.effect_extra_xml
        # Picture fill (a:blipFill): the bytes ride the same media store as
        # ordinary images, so they survive the collector path when they
        # resolve. Only when no modeled fill and no verbatim fill subtree was
        # captured - the model carries exactly one fill. When the relationship
        # cannot be resolved (or another captured fill took the slot), the
        # fill is dropped with a warning, as it was before capture-only
        # round trips existed for it.
        if parts.fill_image_rel_id is not None:
            if kw.get("fill") is not None:
                pass  # a modeled solid/none fill wins, like gradFill
            elif "fill_extra_xml" in kw:
                self._warnings.add(
                    "shape-fill-picture-dropped",
                    "A shape picture fill was dropped in favor of another captured fill.",
                )
            else:
                src = media.resolve(parts.fill_image_rel_id)
                if src:
                    kw["fill_image_src"] = src
                    media_id = media.content_id(parts.fill_image_rel_id)
                    if media_id:
                        kw["fill_image_media_id"] = media_id
                    kw["fill_image_stretch"] = parts.fill_image_stretch
                    self._warnings.add(
                        "shape-fill-picture-captured",
                        "A shape picture fill was captured; only plain stretch fills"
                        " are rendered.",
                    )
                else:
                    self._warnings.add(
                        "shape-fill-picture-dropped",
                        "A shape picture fill was dropped — the shape imported"
                        " without its fill.",
                    )
        # Text box body (wps:txbx → w:txbxContent). The model text body is a
        # paragraph flow; map the nested blocks and keep the paragraphs. A nested
        # table inside a text box is out of scope - drop it with a warning rather
        # than silently, so the loss is visible.
        if parts.text:
            mapped = self.map_blocks(parts.text, media, resolve_link, inline_textbox_images=True)
            paras = [b for b in mapped if isinstance(b, Paragraph)]
            if len(paras) < len(mapped):
                if any(isinstance(b, ImageBlock) for b in mapped):
                    self._warnings.add(
                        "shape-text-image-dropped",
                        "An image in a text box was dropped; it is not rendered or"
                        " retained in the exported document.",
                    )
                self._warnings.add(
                    "shape-text-nonpara-dropped",
                    "A text box contained non-paragraph content (e.g. a nested table)"
                    " that was dropped — only paragraphs are supported.",
                )
            if paras:
                insets = parts.text_insets_emu
                kw["text"] = ShapeTextBody(
                    blocks=tuple(paras),
                    vertical_anchor=parts.text_vertical_anchor or "ctr",
                    auto_fit=bool(parts.text_auto_fit),
                    wrap_none=bool(parts.text_wrap_none),
                    insets_px=(
                        (
                            None if insets[0] is None else emu_to_px(insets[0]),
                            None if insets[1] is None else emu_to_px(insets[1]),
                            None if insets[2] is None else emu_to_px(insets[2]),
                            None if insets[3] is None else emu_to_px(insets[3]),
                        )
                        if insets is not None else None
                    ),
                )
        # Group container (wpg:wgp): map the child coordinate space + members
        # recursively. A line can have one explicit zero extent, unlike a box.
        if parts.group is not None:
            g = parts.group
            children: list[ShapeGroupChild] = []
            for c in g.children:
                w, h = c.width_emu, c.height_emu
                if (
                    w is None or h is None or not (w >= 0 and h >= 0)
                    or ((w == 0 or h == 0) and (c.preset != "line" or w == h))
                ):
                    self._warnings.add(
                        "shape-group-child-unsized",
                        "A grouped shape member with missing or invalid dimensions was skipped.",
                    )
                    continue
                children.append(
                    ShapeGroupChild(
                        x_px=round2(emu_to_px(c.x_emu)),
                        y_px=round2(emu_to_px(c.y_emu)),
                        shape=self._build_shape_core(c, "left", media, resolve_link),
                    )
                )
            kw["group"] = ShapeGroup(
                children=tuple(children),
                child_offset_x_px=round2(emu_to_px(g.child_off_x_emu)),
                child_offset_y_px=round2(emu_to_px(g.child_off_y_emu)),
                child_extent_x_px=round2(emu_to_px(g.child_ext_x_emu)),
                child_extent_y_px=round2(emu_to_px(g.child_ext_y_emu)),
            )
        return ShapeBlock(**kw)
