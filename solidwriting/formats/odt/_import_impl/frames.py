# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Parse and normalize ODF text frames, custom shapes, and math frames."""

from __future__ import annotations

import math
import re
from dataclasses import replace
from typing import Literal

from unified_libs.ooxml.shapes import (
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
)
from unified_libs.svg import parse_svg_path
from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx._parser.charts import chart_spec_to_shape_block
from solidwriting.formats.odt._import_impl.images import (
    _image_frame_block,
    _is_simple_as_char_image_frame,
)
from solidwriting.formats.odt._import_impl.paragraphs import _paragraph
from solidwriting.formats.odt._import_impl.state import (
    _ImportState,
    _safe_math_object_path,
)
from solidwriting.formats.odt._import_impl.styles import (
    _char_style,
    _length,
    _para_style,
    _resolved_style,
    _symmetric_text_frame_padding,
    _text_frame_graphic,
    _text_frame_insets,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _attr,
    _elements,
    _in_namespace,
    _is,
    _only_known_attributes,
)
from solidwriting.formats.odt._namespaces import (
    _DRAW,
    _FO,
    _OFFICE,
    _STYLE,
    _SVG,
    _TEXT,
    _XLINK,
)
from solidwriting.layout.metrics import char_style_to_font
from solidwriting.model.document import (
    Block,
    CharStyle,
    EquationBlock,
    ImageAnchor,
    ImageBlock,
    Paragraph,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
)


def _word_fitted_text_frame_width(
    body: tuple[Paragraph, ...],
    graphic: dict[str, str],
    width: float,
) -> float | None:
    """Match OOXML reference fitted width for the narrow transparent-label frame subset.

    OOXML fits centered, one-line parallel frames with a fully transparent
    white background to the text plus their symmetric horizontal padding,
    despite retaining a larger svg:width in the ODT. Keep this compatibility
    normalization tightly scoped; fixed-width ODF frames remain fixed.
    """
    if (
        graphic.get(f"{_FO}|background-color", "").lower() != "#ffffff"
        or graphic.get(f"{_STYLE}|background-transparency") != "100%"
    ):
        return None

    horizontal_padding = _symmetric_text_frame_padding(graphic)
    if horizontal_padding is None:
        return None
    left, right = horizontal_padding
    if (
        len(body) != 1
    ):
        return None

    paragraph = body[0]
    if (
        paragraph.style.align != "center"
        or paragraph.style.list is not None
        or paragraph.style.space_before_px != 0
        or paragraph.style.space_after_px != 0
        or paragraph.style.indent_first_line_px != 0
        or paragraph.style.indent_left_px != 0
        or paragraph.style.indent_right_px not in (None, 0)
        or len(paragraph.runs) != 1
    ):
        return None
    run = paragraph.runs[0]
    if (
        not run.text.strip()
        or any(character in run.text for character in "\r\n\t")
        or run.style.hidden
        or run.style.letter_spacing_px not in (None, 0)
        or run.style.vertical_align is not None
        or run.style.width_scale_pct not in (None, 100)
        or run.style.fit_text_px is not None
        or run.style.caps
        or run.style.small_caps
        or run.style.symbol is not None
        or run.style.equation is not None
        or run.style.rtl
    ):
        return None

    try:
        from solidwriting.formats.pdf.measure_context import PdfMeasureContext
    except ModuleNotFoundError as exc:
        if exc.name == "fontTools":
            return None
        raise

    measure_context = PdfMeasureContext()
    measure_context.font = char_style_to_font(run.style)
    text_width = measure_context.measure_text(run.text).width
    fitted_width = text_width + left + right
    if (
        not math.isfinite(text_width)
        or text_width <= 0
        or not math.isfinite(fitted_width)
        or fitted_width >= width
    ):
        return None
    return fitted_width


def _word_fitted_empty_text_frame_width(
    body: tuple[Paragraph, ...],
    graphic: dict[str, str],
    width: float,
    fill: ShapeFillNone | ShapeFillSolid,
    stroke: ShapeStrokeNone | ShapeStrokeSolid,
    wrap: str,
) -> float | None:
    """Match OOXML reference minimum width for empty white bordered frames."""
    horizontal_padding = _symmetric_text_frame_padding(graphic)
    background = graphic.get(f"{_FO}|background-color", "").lower()
    if (
        wrap != "run-through"
        or background != "#ffffff"
        or graphic.get(f"{_STYLE}|background-transparency") != "0%"
        or not isinstance(fill, ShapeFillSolid)
        or fill.color.lower() != "#ffffff"
        or not isinstance(stroke, ShapeStrokeSolid)
        or stroke.color.lower() != "#000000"
        or not math.isclose(stroke.width_pt, 0.7344, abs_tol=0.01)
        or horizontal_padding is None
        or not math.isclose(horizontal_padding[0], 9.6, abs_tol=0.1)
        or len(body) != 1
        or len(body[0].runs) != 1
        or body[0].runs[0].text.strip()
    ):
        return None

    # OOXML renders these otherwise wide empty frames at 20.5pt.
    minimum_width = 20.5 * 96 / 72
    if minimum_width >= width:
        return None
    return minimum_width


def _extract_textbox_paragraphs(
    text_box: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
) -> tuple[Paragraph, ...] | None:
    """Extract paragraphs (including lists and nested table paragraphs) from a text-box."""
    from solidwriting.formats.odt._import_impl.blocks import _parse_blocks
    from solidwriting.model.document import TableBlock

    raw_children = [
        child
        for child in text_box.children
        if not (isinstance(child, str) and not child.strip())
    ]
    if not raw_children:
        return None
    # Fast path: only paragraphs/headings (preserves exact existing behavior).
    if all(
        isinstance(child, XmlNode)
        and (_is(child, _TEXT, "p", ns) or _is(child, _TEXT, "h", ns))
        for child in raw_children
    ):
        return tuple(
            _paragraph(child, ns, state)
            for child in raw_children
            if isinstance(child, XmlNode)
        )
    # General path: text-boxes containing lists, sections, or tables.
    parsed = _parse_blocks(raw_children, ns, state)
    out: list[Paragraph] = []

    def _collect(blocks: tuple[Block, ...]) -> None:
        for blk in blocks:
            if isinstance(blk, Paragraph):
                out.append(blk)
            elif isinstance(blk, TableBlock):
                for row in blk.rows:
                    for cell in row.cells:
                        _collect(cell.blocks)

    _collect(parsed)
    return tuple(out) if out else None


def _text_frame_shape(
    frame: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
    *,
    group_anchor_type: str | None = None,
    group_graphic: dict[str, str] | None = None,
    group_z: int | None = None,
) -> tuple[ShapeBlock, bool] | None:
    """Import a positioned paragraph- or page-relative text frame."""
    anchor_type = _attr(frame, _TEXT, "anchor-type", ns) or group_anchor_type
    if anchor_type not in ("char", "paragraph", "page"):
        return None
    style_name = _attr(frame, _DRAW, "style-name", ns)
    graphic, invalid_inherited_padding = _text_frame_graphic(style_name, state)
    if group_graphic:
        graphic = {**group_graphic, **graphic}
    h_pos = graphic.get(f"{_STYLE}|horizontal-pos")
    v_pos = graphic.get(f"{_STYLE}|vertical-pos")
    h_rel = graphic.get(f"{_STYLE}|horizontal-rel")
    v_rel = graphic.get(f"{_STYLE}|vertical-rel")
    if group_graphic is not None:
        h_pos = h_pos or "from-left"
        v_pos = v_pos or "from-top"
        h_rel = h_rel or "paragraph"
        v_rel = v_rel or "paragraph"
    if (
        h_pos != "from-left"
        or v_pos != "from-top"
        or h_rel not in ("paragraph", "paragraph-content", "page", "page-content", "char")
        or v_rel not in ("paragraph", "paragraph-content", "page", "page-content", "char", "text")
    ):
        return None
    expected = {
        f"{_STYLE}|horizontal-pos": h_pos,
        f"{_STYLE}|horizontal-rel": h_rel,
        f"{_STYLE}|vertical-pos": v_pos,
        f"{_STYLE}|vertical-rel": v_rel,
    }
    wrap = graphic.get(f"{_STYLE}|wrap")
    if wrap is None and group_graphic is not None:
        wrap = "run-through"
    if wrap not in ("run-through", "parallel", "dynamic", "none", "left", "right", "biggest"):
        return None
    run_through = graphic.get(f"{_STYLE}|run-through", "foreground")
    if run_through not in ("background", "foreground"):
        return None

    frame_children = [
        child
        for child in frame.children
        if not (isinstance(child, str) and not child.strip())
        and not (
            isinstance(child, XmlNode)
            and (_is(child, _SVG, "title", ns) or _is(child, _SVG, "desc", ns))
        )
    ]
    if (
        len(frame_children) != 1
        or not isinstance(frame_children[0], XmlNode)
        or not _is(frame_children[0], _DRAW, "text-box", ns)
    ):
        return None
    text_box = frame_children[0]
    body = _extract_textbox_paragraphs(text_box, ns, state)
    if not body:
        return None

    x = _length(_attr(frame, _SVG, "x", ns))
    y = _length(_attr(frame, _SVG, "y", ns))
    width = _length(_attr(frame, _SVG, "width", ns))
    height = _length(_attr(frame, _SVG, "height", ns))
    if x is None and anchor_type == "page":
        x = 0.0
    if y is None and anchor_type == "page":
        y = 0.0
    if x is None or y is None or width is None or width <= 0:
        return None
    z_value = _attr(frame, _DRAW, "z-index", ns)
    try:
        z = group_z if z_value is None else int(z_value)
    except ValueError:
        return None

    if height is None or height <= 0:
        min_h = _length(_attr(text_box, _FO, "min-height", ns))
        if min_h is None or min_h <= 0:
            return None
        estimated = sum(
            max(16.0, (p.runs[0].style.font_size_px if p.runs else 16.0) * 1.25)
            for p in body
        )
        height = max(min_h, estimated)
    fill: ShapeFillNone | ShapeFillSolid = ShapeFillNone()
    background = graphic.get(f"{_FO}|background-color")
    transparency = graphic.get(f"{_STYLE}|background-transparency")
    draw_fill = graphic.get(f"{_DRAW}|fill")
    draw_fill_color = graphic.get(f"{_DRAW}|fill-color")
    draw_opacity = graphic.get(f"{_DRAW}|opacity")
    insets, invalid_padding = _text_frame_insets(graphic)
    unsupported_formatting = invalid_padding or invalid_inherited_padding
    explicit_transparent = (
        (background is not None and background.lower() == "transparent")
        or transparency == "100%"
        or draw_opacity == "0%"
    )
    if explicit_transparent:
        fill = ShapeFillNone()
    elif draw_fill == "solid":
        valid_draw_fill = (
            draw_fill_color is not None
            and re.fullmatch(r"#[0-9a-fA-F]{6}", draw_fill_color) is not None
            and draw_opacity in (None, "100%")
        )
        matching_background = (
            background is None
            or (
                draw_fill_color is not None
                and transparency in (None, "0%")
                and background.lower() == draw_fill_color.lower()
            )
        )
        if valid_draw_fill and matching_background:
            assert draw_fill_color is not None
            fill = ShapeFillSolid(color=draw_fill_color)
        elif (
            background is not None
            and transparency in (None, "0%")
            and re.fullmatch(r"#[0-9a-fA-F]{6}", background) is not None
        ):
            fill = ShapeFillSolid(color=background)
        else:
            unsupported_formatting = True
    elif draw_fill == "none":
        # ODF's graphic default-style declares draw:fill-color; when an
        # explicit draw:fill="none" disables fill, inherited fill-color is inert.
        if background is not None and background.lower() != "transparent":
            if transparency in (None, "0%") and re.fullmatch(r"#[0-9a-fA-F]{6}", background):
                fill = ShapeFillSolid(color=background)
            elif transparency != "100%":
                unsupported_formatting = True
    elif draw_fill is not None:
        unsupported_formatting = True
    elif draw_fill_color is not None or draw_opacity is not None:
        unsupported_formatting = True
    if not explicit_transparent and draw_fill is None and background is not None:
        if (
            transparency in (None, "0%")
            and re.fullmatch(r"#[0-9a-fA-F]{6}", background) is not None
        ):
            fill = ShapeFillSolid(color=background)
        else:
            unsupported_formatting = True

    stroke: ShapeStrokeNone | ShapeStrokeSolid = ShapeStrokeNone()
    border = graphic.get(f"{_FO}|border")
    if border is not None and border.lower() not in ("none", "hidden"):
        parts = border.split()
        if (
            len(parts) == 3
            and parts[1].lower() == "solid"
            and re.fullmatch(r"#[0-9a-fA-F]{6}", parts[2]) is not None
        ):
            width_px = _length(parts[0])
            if width_px is not None and math.isfinite(width_px) and width_px > 0:
                stroke = ShapeStrokeSolid(
                    color=parts[2],
                    width_pt=width_px * 0.75,
                )
            else:
                unsupported_formatting = True
        else:
            unsupported_formatting = True

    if (
        not invalid_inherited_padding
        and wrap == "parallel"
        and isinstance(fill, ShapeFillNone)
        and isinstance(stroke, ShapeStrokeNone)
    ):
        fitted_width = _word_fitted_text_frame_width(body, graphic, width)
        if fitted_width is not None:
            width = fitted_width
            fill = ShapeFillSolid(color="#ffffff")
            state.warnings.add(
                "odt-text-frame-width-normalized",
                "A centered transparent text frame was narrowed to match "
                "OOXML text-fitting behavior; its declared ODF width changed.",
            )
            state.warnings.add(
                "odt-word-text-frame-fill-normalized",
                "A white text frame marked fully transparent was made opaque "
                "to match OOXML rendering; the ODF transparency was changed.",
            )

    fitted_empty_width = None
    if not invalid_inherited_padding:
        fitted_empty_width = _word_fitted_empty_text_frame_width(
            body,
            graphic,
            width,
            fill,
            stroke,
            wrap,
        )
    if fitted_empty_width is not None:
        width = fitted_empty_width
        state.warnings.add(
            "odt-text-frame-width-normalized",
            "An empty white bordered text frame was narrowed to OOXML "
            "observed minimum width; its declared ODF width changed.",
        )

    supported_graphic_properties = {
        *expected,
        f"{_STYLE}|wrap",
        f"{_STYLE}|run-through",
        f"{_STYLE}|flow-with-text",
        f"{_STYLE}|wrap-contour",
        f"{_STYLE}|shadow",
        f"{_FO}|background-color",
        f"{_STYLE}|background-transparency",
        f"{_FO}|border",
        f"{_FO}|padding",
        f"{_FO}|margin-left",
        f"{_FO}|margin-right",
        f"{_FO}|margin-top",
        f"{_FO}|margin-bottom",
        f"{_FO}|padding-left",
        f"{_FO}|padding-right",
        f"{_FO}|padding-top",
        f"{_FO}|padding-bottom",
        f"{_FO}|wrap-option",
        f"{_STYLE}|number-wrapped-paragraphs",
        f"{_DRAW}|fill",
        f"{_DRAW}|fill-color",
        f"{_DRAW}|opacity",
        f"{_DRAW}|stroke",
        f"{_DRAW}|stroke-linejoin",
        f"{_DRAW}|stroke-linecap",
        f"{_DRAW}|shadow",
        f"{_DRAW}|shadow-offset-x",
        f"{_DRAW}|shadow-offset-y",
        f"{_DRAW}|shadow-color",
        f"{_DRAW}|shadow-opacity",
        f"{_DRAW}|start-line-spacing-horizontal",
        f"{_DRAW}|start-line-spacing-vertical",
        f"{_DRAW}|end-line-spacing-horizontal",
        f"{_DRAW}|end-line-spacing-vertical",
        f"{_DRAW}|textarea-vertical-align",
        f"{_SVG}|stroke-color",
        f"{_SVG}|stroke-width",
        f"{_SVG}|stroke-opacity",
    }
    unsupported_formatting |= bool(
        graphic.keys() - supported_graphic_properties
    )
    if any(
        graphic.get(f"{_FO}|{property_name}") is not None
        and _length(graphic[f"{_FO}|{property_name}"]) not in (None, 0.0)
        and abs((_length(graphic[f"{_FO}|{property_name}"]) or 0.0) - 12.0576) > 0.2
        for property_name in (
            "margin-left",
            "margin-right",
            "margin-top",
            "margin-bottom",
        )
    ):
        unsupported_formatting = True
    if graphic.get(f"{_DRAW}|stroke") not in (None, "none"):
        unsupported_formatting = True

    frame_properties = {
        f"{_DRAW}|name",
        f"{_DRAW}|style-name",
        f"{_DRAW}|text-style-name",
        f"{_DRAW}|z-index",
        f"{_TEXT}|anchor-type",
        f"{_TEXT}|anchor-page-number",
        f"{_STYLE}|rel-width",
        f"{_STYLE}|rel-height",
        f"{_SVG}|x",
        f"{_SVG}|y",
        f"{_SVG}|width",
        f"{_SVG}|height",
    }
    if not _only_known_attributes(frame, ns, frozenset(frame_properties)):
        unsupported_formatting = True

    rel_h: Literal["page", "column", "character"] = (
        "page"
        if anchor_type == "page" or h_rel in ("page", "page-content")
        else ("column" if anchor_type == "paragraph" else "character")
    )
    rel_v: Literal["page", "paragraph"] = (
        "page"
        if anchor_type == "page" or v_rel in ("page", "page-content")
        else "paragraph"
    )
    return (
        ShapeBlock(
            id=state.next_id("shape"),
            revision=0,
            geometry=ShapeGeometry("rect"),
            width_px=width,
            height_px=height,
            align="left",
            fill=fill,
            stroke=stroke,
            text=ShapeTextBody(body, insets_px=insets),
            wrap="square" if wrap == "parallel" else None,
            anchor=ImageAnchor(
                behind=run_through == "background",
                offset_x_px=x,
                offset_y_px=y,
                rel_from_h=rel_h,
                rel_from_v=rel_v,
                z=z,
            ),
        ),
        unsupported_formatting,
    )


def _text_frame_paragraph_blocks(
    node: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
) -> tuple[Block, ...] | None:
    """Import a paragraph and its supported drawing objects."""
    drawings: list[XmlNode] = []
    unsupported_drawings: list[XmlNode] = []
    allowed_inline = {
        "span",
        "a",
        "s",
        "tab",
        "line-break",
        "note",
        "bookmark",
        "bookmark-start",
        "bookmark-end",
        "bookmark-ref",
        "reference-mark",
        "reference-mark-start",
        "reference-mark-end",
        "sequence",
        "sequence-ref",
        "page-number",
        "page-count",
        "date",
        "time",
        "title",
        "author-name",
        "change-start",
        "change-end",
        "soft-page-break",
    }

    def inspect_inline(child: XmlNode | str) -> bool:
        if isinstance(child, str):
            return True
        if (
            _is(child, _DRAW, "frame", ns)
            or _is(child, _DRAW, "custom-shape", ns)
            or _is(child, _DRAW, "g", ns)
            or any(_is(child, _DRAW, tag, ns) for tag in _ODF_VECTOR_TAGS)
        ):
            if not _is_simple_as_char_image_frame(child, ns):
                drawings.append(child)
            return True
        if _in_namespace(child, _DRAW, ns):
            unsupported_drawings.append(child)
            return True
        if (
            any(_is(child, _TEXT, local, ns) for local in ("span", "a"))
        ):
            return all(inspect_inline(nested) for nested in child.children)
        if (
            _is(child, _OFFICE, "annotation", ns)
            or _is(child, _OFFICE, "annotation-end", ns)
        ):
            return True
        if any(_is(child, _TEXT, local, ns) for local in allowed_inline):
            return True
        return False

    if not all(inspect_inline(child) for child in node.children):
        return None
    if not drawings:
        return None

    mapped_objects: list[Block] = []
    mapped_text_frames: list[tuple[ShapeBlock, bool]] = []
    mapped_custom_shapes: list[tuple[ShapeBlock, bool]] = []
    mapped_images: list[tuple[ImageBlock | ShapeBlock, bool]] = []
    unmapped_drawings = 0

    def _map_drawing(
        frame: XmlNode,
        *,
        group_anchor_type: str | None = None,
        group_graphic: dict[str, str] | None = None,
        group_z: int | None = None,
    ) -> None:
        nonlocal unmapped_drawings
        if _is(frame, _DRAW, "g", ns):
            g_anchor = _attr(frame, _TEXT, "anchor-type", ns) or group_anchor_type
            g_style = _attr(frame, _DRAW, "style-name", ns)
            g_graphic = dict(group_graphic) if group_graphic else {}
            if g_style:
                own_g, _ = _text_frame_graphic(g_style, state)
                g_graphic.update(own_g)
            g_z_raw = _attr(frame, _DRAW, "z-index", ns)
            try:
                g_z = group_z if g_z_raw is None else int(g_z_raw)
            except ValueError:
                g_z = group_z
            for sub in _elements(frame.children):
                if _in_namespace(sub, _DRAW, ns):
                    _map_drawing(
                        sub,
                        group_anchor_type=g_anchor,
                        group_graphic=g_graphic or None,
                        group_z=g_z,
                    )
            return
        if _is(frame, _DRAW, "custom-shape", ns):
            parsed_custom_shape = _in_flow_custom_shape(frame, ns, state)
            if parsed_custom_shape is None:
                parsed_custom_shape = _anchored_custom_shape(
                    frame,
                    ns,
                    state,
                    group_anchor_type=group_anchor_type,
                    group_graphic=group_graphic,
                    group_z=group_z,
                )
            if parsed_custom_shape is not None:
                mapped_custom_shapes.append(parsed_custom_shape)
                mapped_objects.append(parsed_custom_shape[0])
                return
            unmapped_drawings += 1
            return
        if any(_is(frame, _DRAW, tag, ns) for tag in _ODF_VECTOR_TAGS):
            parsed_vec = _odf_vector_shape(
                frame,
                ns,
                state,
                group_anchor_type=group_anchor_type,
                group_graphic=group_graphic,
                group_z=group_z,
            )
            if parsed_vec is not None:
                mapped_objects.append(parsed_vec)
                return
            unmapped_drawings += 1
            return
        parsed_math = _math_object_block(frame, ns, state)
        if parsed_math is not None:
            mapped_objects.append(parsed_math)
            return
        parsed_chart = _chart_object_block(
            frame,
            ns,
            state,
            group_anchor_type=group_anchor_type,
            group_graphic=group_graphic,
            group_z=group_z,
        )
        if parsed_chart is not None:
            mapped_objects.append(parsed_chart)
            return
        parsed_caption = _caption_frame_blocks(frame, ns, state)
        if parsed_caption is not None:
            mapped_objects.extend(parsed_caption)
            return
        parsed_shape = _text_frame_shape(
            frame,
            ns,
            state,
            group_anchor_type=group_anchor_type,
            group_graphic=group_graphic,
            group_z=group_z,
        )
        if parsed_shape is not None:
            mapped_text_frames.append(parsed_shape)
            mapped_objects.append(parsed_shape[0])
            return
        parsed_image = _image_frame_block(frame, ns, state)
        if parsed_image is not None:
            mapped_images.append(parsed_image)
            mapped_objects.append(parsed_image[0])
            return
        unmapped_drawings += 1

    for frame in drawings:
        _map_drawing(frame)
    if not mapped_objects:
        return None
    if unsupported_drawings or unmapped_drawings:
        state.warnings.add(
            "odt-drawing-skipped",
            "Embedded ODT images or objects are not yet imported.",
        )
    if any(unsupported for _, unsupported in mapped_text_frames):
        state.warnings.add(
            "odt-text-frame-format-flattened",
            "Some ODT text-frame margins, padding, or graphic formatting were not represented.",
        )
    if any(unsupported for _, unsupported in mapped_custom_shapes):
        state.warnings.add(
            "odt-custom-shape-format-flattened",
            "Some ODT custom-shape styling or geometry was not represented.",
        )
    if any(unsupported for _, unsupported in mapped_images):
        state.warnings.add(
            "odt-image-format-flattened",
            "Some ODT image filters, margins, padding, or frame formatting "
            "were not represented.",
        )
    has_inline_content = any(
        isinstance(child, str) and child.strip()
        or isinstance(child, XmlNode)
        and not _in_namespace(child, _DRAW, ns)
        for child in node.children
    )
    if has_inline_content:
        state.warnings.add(
            "odt-text-frame-order-flattened",
            "Text and anchored frames in one paragraph were separated in the model.",
        )
    elif all(
        isinstance(block, EquationBlock)
        or isinstance(block, ShapeBlock) and block.anchor is None
        for block in mapped_objects
    ):
        if (
            len(mapped_objects) == 1
            and isinstance(mapped_objects[0], ShapeBlock)
            and mapped_objects[0].anchor is None
        ):
            style_name = _attr(node, _TEXT, "style-name", ns)
            resolved = _resolved_style(style_name, "paragraph", state)
            para_style = _para_style(resolved.paragraph, None, state.warnings)
            extra_leading_px = 0.0
            if para_style.line_rule is None and para_style.line_height > 1.0:
                base_char = _char_style(
                    CharStyle(
                        font_family="Times New Roman, serif",
                        font_size_px=16.0,
                        bold=False,
                        italic=False,
                        underline=False,
                        strikethrough=False,
                        color="#000000",
                    ),
                    resolved.text,
                    font_faces=state.font_faces,
                )
                extra_leading_px = (para_style.line_height - 1.0) * (
                    base_char.font_size_px * 1.15
                )
            return (
                replace(
                    mapped_objects[0],
                    space_before_px=para_style.space_before_px,
                    space_after_px=para_style.space_after_px + extra_leading_px,
                ),
            )
        return tuple(mapped_objects)
    anchor_paragraph = _paragraph(
        node,
        ns,
        state,
        ignore_drawings=True,
        allow_inline_images=True,
    )
    has_inline_image = any(r.style.inline_image is not None for r in anchor_paragraph.runs)
    multi_anchored = len(mapped_objects) > 1
    leading_anchored = [
        block
        for block in mapped_objects
        if isinstance(block, (ImageBlock, ShapeBlock))
        and block.anchor is not None
        and block.anchor.rel_from_v == "paragraph"
        and (block.anchor.rel_from_h != "character" or has_inline_image or multi_anchored)
    ]
    trailing_objects = [
        block for block in mapped_objects if block not in leading_anchored
    ]
    return (*leading_anchored, anchor_paragraph, *trailing_objects)


def _anchored_custom_shape(
    shape: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
    *,
    group_anchor_type: str | None = None,
    group_graphic: dict[str, str] | None = None,
    group_z: int | None = None,
) -> tuple[ShapeBlock, bool] | None:
    """Import a positioned ODF custom-shape (rect/roundRect/ellipse/etc.) with optional text."""
    anchor_type = _attr(shape, _TEXT, "anchor-type", ns) or group_anchor_type
    if anchor_type not in ("char", "paragraph", "page"):
        return None
    width = _length(_attr(shape, _SVG, "width", ns))
    height = _length(_attr(shape, _SVG, "height", ns))
    if (
        width is None
        or height is None
        or not math.isfinite(width)
        or not math.isfinite(height)
        or width <= 0
        or height <= 0
    ):
        return None
    x = _length(_attr(shape, _SVG, "x", ns)) or 0.0
    y = _length(_attr(shape, _SVG, "y", ns)) or 0.0
    z_value = _attr(shape, _DRAW, "z-index", ns)
    try:
        z = group_z if z_value is None else int(z_value)
    except ValueError:
        z = group_z

    graphic, _ = _text_frame_graphic(_attr(shape, _DRAW, "style-name", ns), state)
    if group_graphic:
        graphic = {**group_graphic, **graphic}
    h_rel = graphic.get(f"{_STYLE}|horizontal-rel")
    v_rel = graphic.get(f"{_STYLE}|vertical-rel")
    wrap = graphic.get(f"{_STYLE}|wrap")
    run_through = graphic.get(f"{_STYLE}|run-through", "foreground")

    fill: ShapeFillNone | ShapeFillSolid = ShapeFillNone()
    fill_kind = graphic.get(f"{_DRAW}|fill")
    fill_color = graphic.get(f"{_DRAW}|fill-color")
    opacity = graphic.get(f"{_DRAW}|opacity")
    if (
        fill_kind == "solid"
        and fill_color is not None
        and re.fullmatch(r"#[0-9a-fA-F]{6}", fill_color) is not None
        and opacity != "0%"
    ):
        fill = ShapeFillSolid(color=fill_color)

    stroke: ShapeStrokeNone | ShapeStrokeSolid = ShapeStrokeNone()
    stroke_kind = graphic.get(f"{_DRAW}|stroke")
    stroke_color = graphic.get(f"{_SVG}|stroke-color")
    stroke_width = _length(graphic.get(f"{_SVG}|stroke-width"))
    if (
        stroke_kind == "solid"
        and stroke_color is not None
        and re.fullmatch(r"#[0-9a-fA-F]{6}", stroke_color) is not None
    ):
        stroke = ShapeStrokeSolid(
            color=stroke_color,
            width_pt=(stroke_width * 0.75) if (stroke_width and stroke_width > 0) else 0.75,
        )

    geom_node = next(
        (c for c in _elements(shape.children) if _is(c, _DRAW, "enhanced-geometry", ns)),
        None,
    )
    odf_type = (
        (_attr(geom_node, _DRAW, "type", ns) or "rectangle").lower()
        if geom_node
        else "rectangle"
    )
    from solidwriting.model.document import ShapePreset

    preset_map: dict[str, ShapePreset] = {
        "rectangle": "rect",
        "ooxml-rect": "rect",
        "round-rectangle": "roundRect",
        "ooxml-roundrect": "roundRect",
        "ellipse": "ellipse",
        "ooxml-ellipse": "ellipse",
        "circle": "ellipse",
        "isosceles-triangle": "triangle",
        "ooxml-triangle": "triangle",
        "diamond": "diamond",
        "ooxml-diamond": "diamond",
        "pentagon": "pentagon",
        "ooxml-pentagon": "pentagon",
        "hexagon": "hexagon",
        "ooxml-hexagon": "hexagon",
        "star5": "star5",
        "ooxml-star5": "star5",
        "parallelogram": "parallelogram",
        "ooxml-parallelogram": "parallelogram",
        "trapezoid": "trapezoid",
        "ooxml-trapezoid": "trapezoid",
        "right-arrow": "rightArrow",
        "ooxml-rightarrow": "rightArrow",
        "left-arrow": "leftArrow",
        "ooxml-leftarrow": "leftArrow",
        "up-arrow": "upArrow",
        "ooxml-uparrow": "upArrow",
        "down-arrow": "downArrow",
        "ooxml-downarrow": "downArrow",
        "line": "line",
        "ooxml-line": "line",
    }
    preset: ShapePreset = preset_map.get(odf_type, "rect")

    body_paras = _extract_textbox_paragraphs(shape, ns, state)
    insets, _ = _text_frame_insets(graphic)
    text_body = ShapeTextBody(body_paras, insets_px=insets) if body_paras else None

    rel_h: Literal["page", "column", "character"] = (
        "page"
        if anchor_type == "page" or h_rel in ("page", "page-content")
        else ("column" if anchor_type == "paragraph" else "character")
    )
    rel_v: Literal["page", "paragraph"] = (
        "page"
        if anchor_type == "page" or v_rel in ("page", "page-content")
        else "paragraph"
    )
    return (
        ShapeBlock(
            id=state.next_id("shape"),
            revision=0,
            geometry=ShapeGeometry(preset),
            width_px=width,
            height_px=height,
            align="left",
            fill=fill,
            stroke=stroke,
            text=text_body,
            wrap="square" if wrap == "parallel" else None,
            anchor=ImageAnchor(
                behind=run_through == "background",
                offset_x_px=x,
                offset_y_px=y,
                rel_from_h=rel_h,
                rel_from_v=rel_v,
                z=z,
            ),
        ),
        False,
    )


def _in_flow_custom_shape(
    shape: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
) -> tuple[ShapeBlock, bool] | None:
    """Import an as-character rectangular custom shape as an in-flow block."""
    if _attr(shape, _TEXT, "anchor-type", ns) != "as-char":
        return None

    width = _length(_attr(shape, _SVG, "width", ns))
    height = _length(_attr(shape, _SVG, "height", ns))
    if (
        width is None
        or height is None
        or not math.isfinite(width)
        or not math.isfinite(height)
        or width <= 0
        or height <= 0
    ):
        return None

    paragraphs: list[XmlNode] = []
    geometry_nodes: list[XmlNode] = []
    for child in shape.children:
        if isinstance(child, str):
            if child.strip():
                return None
        elif _is(child, _TEXT, "p", ns) or _is(child, _TEXT, "h", ns):
            paragraphs.append(child)
        elif _is(child, _DRAW, "enhanced-geometry", ns):
            geometry_nodes.append(child)
        else:
            return None
    if not paragraphs or len(geometry_nodes) != 1:
        return None

    geometry = geometry_nodes[0]
    if _attr(geometry, _DRAW, "type", ns) != "ooxml-rect":
        return None
    if any(
        not _is(child, _DRAW, "equation", ns)
        for child in _elements(geometry.children)
    ):
        return None

    graphic = _resolved_style(
        _attr(shape, _DRAW, "style-name", ns), "graphic", state
    ).graphic
    fill: ShapeFillNone | ShapeFillSolid = ShapeFillNone()
    stroke: ShapeStrokeNone | ShapeStrokeSolid = ShapeStrokeNone()
    unsupported_formatting = False

    fill_kind = graphic.get(f"{_DRAW}|fill")
    fill_color = graphic.get(f"{_DRAW}|fill-color")
    opacity = graphic.get(f"{_DRAW}|opacity")
    if fill_kind == "solid":
        if (
            fill_color is not None
            and re.fullmatch(r"#[0-9a-fA-F]{6}", fill_color) is not None
            and opacity in (None, "100%")
        ):
            fill = ShapeFillSolid(color=fill_color)
        else:
            unsupported_formatting = True
    elif fill_kind not in (None, "none"):
        unsupported_formatting = True

    stroke_kind = graphic.get(f"{_DRAW}|stroke")
    stroke_color = graphic.get(f"{_SVG}|stroke-color")
    stroke_width = _length(graphic.get(f"{_SVG}|stroke-width"))
    if stroke_kind == "solid":
        if (
            stroke_color is not None
            and re.fullmatch(r"#[0-9a-fA-F]{6}", stroke_color) is not None
            and stroke_width is not None
            and math.isfinite(stroke_width)
            and stroke_width > 0
        ):
            stroke = ShapeStrokeSolid(
                color=stroke_color,
                width_pt=stroke_width * 0.75,
            )
        else:
            unsupported_formatting = True
    elif stroke_kind not in (None, "none"):
        unsupported_formatting = True

    insets, invalid_padding = _text_frame_insets(graphic)
    unsupported_formatting |= invalid_padding

    vertical_align_raw = graphic.get(f"{_DRAW}|textarea-vertical-align")
    vertical_anchor_map: dict[str | None, Literal["t", "ctr", "b"]] = {
        None: "ctr",
        "top": "t",
        "middle": "ctr",
        "bottom": "b",
    }
    if vertical_align_raw in vertical_anchor_map:
        vertical_anchor = vertical_anchor_map[vertical_align_raw]
    else:
        vertical_anchor = "ctr"
        unsupported_formatting = True

    wrap_option = graphic.get(f"{_FO}|wrap-option")
    if wrap_option in (None, "wrap"):
        wrap_none = False
    elif wrap_option == "no-wrap":
        wrap_none = True
    else:
        wrap_none = False
        unsupported_formatting = True

    supported_graphic_properties = {
        f"{_DRAW}|fill",
        f"{_DRAW}|fill-color",
        f"{_DRAW}|opacity",
        f"{_DRAW}|stroke",
        f"{_SVG}|stroke-color",
        f"{_SVG}|stroke-width",
        f"{_DRAW}|textarea-vertical-align",
        f"{_FO}|wrap-option",
        f"{_FO}|padding",
        f"{_FO}|padding-left",
        f"{_FO}|padding-right",
        f"{_FO}|padding-top",
        f"{_FO}|padding-bottom",
    }
    unsupported_formatting |= bool(
        graphic.keys() - supported_graphic_properties
    )
    allowed_shape_properties = frozenset(
        (
            f"{_TEXT}|anchor-type",
            f"{_DRAW}|name",
            f"{_DRAW}|style-name",
            f"{_DRAW}|text-style-name",
            f"{_DRAW}|z-index",
            f"{_SVG}|width",
            f"{_SVG}|height",
        )
    )
    unsupported_formatting |= not _only_known_attributes(
        shape, ns, allowed_shape_properties
    )
    unsupported_formatting |= not _only_known_attributes(
        geometry,
        ns,
        frozenset(
            (
                f"{_DRAW}|mirror-horizontal",
                f"{_DRAW}|mirror-vertical",
                f"{_DRAW}|glue-points",
                f"{_DRAW}|text-areas",
                f"{_DRAW}|type",
                f"{_DRAW}|enhanced-path",
                f"{_SVG}|viewBox",
            )
        ),
    )
    unsupported_formatting |= any(
        not _only_known_attributes(
            child, ns, frozenset((f"{_DRAW}|name", f"{_DRAW}|formula"))
        )
        for child in _elements(geometry.children)
    )

    body = tuple(_paragraph(paragraph, ns, state) for paragraph in paragraphs)
    return (
        ShapeBlock(
            id=state.next_id("shape"),
            revision=0,
            geometry=ShapeGeometry("rect"),
            width_px=width,
            height_px=height,
            align="left",
            fill=fill,
            stroke=stroke,
            text=ShapeTextBody(
                body,
                vertical_anchor=vertical_anchor,
                insets_px=insets,
                wrap_none=wrap_none,
            ),
        ),
        unsupported_formatting,
    )


def _math_object_block(
    frame: XmlNode, ns: dict[str, str], state: _ImportState
) -> EquationBlock | None:
    """Map a frame's embedded MathML object, leaving its visual fallback unused."""
    objects = [
        child
        for child in _elements(frame.children)
        if _is(child, _DRAW, "object", ns)
    ]
    if len(objects) != 1:
        return None
    equation = state.flat_math_objects.get(id(objects[0]))
    if equation is None:
        href = _attr(objects[0], _XLINK, "href", ns)
        path = None if href is None else _safe_math_object_path(href)
        equation = None if path is None else state.math_objects.get(path)
    if equation is None:
        return None
    return EquationBlock(
        id=state.next_id("equation"),
        revision=0,
        equation=equation,
    )


_ODF_VECTOR_TAGS = frozenset(
    {"rect", "ellipse", "circle", "line", "polygon", "polyline", "path", "connector"}
)
_VEC_NUM_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)")


def _caption_frame_blocks(
    frame: XmlNode, ns: dict[str, str], state: _ImportState
) -> tuple[Block, ...] | None:
    """Unpack ODF caption frames (``draw:frame/draw:text-box`` wrapping a figure or chart)."""
    if not _is(frame, _DRAW, "frame", ns):
        return None
    tb = next(
        (c for c in _elements(frame.children) if _is(c, _DRAW, "text-box", ns)),
        None,
    )
    if tb is None:
        return None
    # Only unpack when the text-box actually wraps a nested draw:frame/object/image.
    has_nested_media = any(
        _is(desc, _DRAW, "frame", ns) or _is(desc, _DRAW, "object", ns)
        for p in _elements(tb.children)
        for desc in _elements(p.children)
    )
    if not has_nested_media:
        return None
    from solidwriting.formats.odt._import_impl.blocks import _parse_blocks

    raw_children = [
        ch for ch in tb.children if not (isinstance(ch, str) and not ch.strip())
    ]
    if not raw_children:
        return None
    parsed = _parse_blocks(raw_children, ns, state)
    if not any(isinstance(b, (ImageBlock, ShapeBlock, EquationBlock)) for b in parsed):
        return None
    # Demote nested anchors to in-flow blocks so captioned figures occupy vertical space.
    out: list[Block] = []
    for blk in parsed:
        if isinstance(blk, (ImageBlock, ShapeBlock)) and blk.anchor is not None:
            out.append(replace(blk, anchor=None, wrap="block"))
        else:
            out.append(blk)
    return tuple(out)


def _chart_object_block(
    frame: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
    *,
    group_anchor_type: str | None = None,
    group_graphic: dict[str, str] | None = None,
    group_z: int | None = None,
) -> ShapeBlock | None:
    """Map a ``draw:frame`` containing an ODF ``office:chart`` into a vector ``ShapeBlock``."""
    objects = [
        child
        for child in _elements(frame.children)
        if _is(child, _DRAW, "object", ns)
    ]
    if len(objects) != 1:
        return None
    href = _attr(objects[0], _XLINK, "href", ns)
    path = None if href is None else _safe_math_object_path(href)
    spec = None if path is None else state.chart_objects.get(path)
    if spec is None:
        return None
    width = _length(_attr(frame, _SVG, "width", ns)) or 420.0
    height = _length(_attr(frame, _SVG, "height", ns)) or 240.0
    anchor_type = _attr(frame, _TEXT, "anchor-type", ns) or group_anchor_type
    anchor: ImageAnchor | None = None
    wrap: Literal["block", "square"] | None = "block"
    chart_align: Literal["left", "center", "right"] = "left"
    if anchor_type in ("paragraph", "page", "char"):
        graphic, _ = _text_frame_graphic(_attr(frame, _DRAW, "style-name", ns), state)
        if group_graphic:
            graphic = {**group_graphic, **graphic}
        x = _length(_attr(frame, _SVG, "x", ns)) or 0.0
        y = _length(_attr(frame, _SVG, "y", ns)) or 0.0
        h_rel = graphic.get(f"{_STYLE}|horizontal-rel")
        v_rel = graphic.get(f"{_STYLE}|vertical-rel")
        w_raw = graphic.get(f"{_STYLE}|wrap")
        run_through = graphic.get(f"{_STYLE}|run-through", "foreground")
        z_raw = _attr(frame, _DRAW, "z-index", ns)
        z = int(z_raw) if (z_raw and z_raw.lstrip("-").isdigit()) else group_z
        # Anchor when page-anchored, side-wrapped, run-through, or explicitly offset.
        if anchor_type == "page" or w_raw in ("parallel", "run-through") or x > 8.0:
            rel_h: Literal["page", "column", "character"] = (
                "page"
                if anchor_type == "page" or h_rel in ("page", "page-content")
                else ("column" if anchor_type == "paragraph" else "character")
            )
            rel_v: Literal["page", "paragraph"] = (
                "page"
                if anchor_type == "page" or v_rel in ("page", "page-content")
                else "paragraph"
            )
            anchor = ImageAnchor(
                behind=run_through == "background",
                offset_x_px=x,
                offset_y_px=y,
                rel_from_h=rel_h,
                rel_from_v=rel_v,
                z=z,
            )
            wrap = "square" if w_raw == "parallel" else None
        elif x > 20.0:
            chart_align = "center"
    shape = chart_spec_to_shape_block(spec, width, height, state.next_id("chart"))
    return replace(shape, align=chart_align, wrap=wrap, anchor=anchor)


def _odf_vector_shape(
    node: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
    *,
    group_anchor_type: str | None = None,
    group_graphic: dict[str, str] | None = None,
    group_z: int | None = None,
) -> ShapeBlock | None:
    """Import ODF vector primitives (rect, ellipse, line, polygon, path, connector)."""
    tag = node.tagName.rsplit(":", 1)[-1].rsplit("}", 1)[-1]
    if tag not in _ODF_VECTOR_TAGS:
        return None
    anchor_type = _attr(node, _TEXT, "anchor-type", ns) or group_anchor_type or "paragraph"
    graphic, _ = _text_frame_graphic(_attr(node, _DRAW, "style-name", ns), state)
    if group_graphic:
        graphic = {**group_graphic, **graphic}

    fill: ShapeFillNone | ShapeFillSolid = ShapeFillNone()
    fill_kind = graphic.get(f"{_DRAW}|fill")
    fill_color = graphic.get(f"{_DRAW}|fill-color")
    opacity = graphic.get(f"{_DRAW}|opacity")
    if (
        tag not in ("line", "connector", "polyline")
        and fill_kind in (None, "solid")
        and fill_color is not None
        and re.fullmatch(r"#[0-9a-fA-F]{6}", fill_color) is not None
        and opacity != "0%"
    ):
        fill = ShapeFillSolid(color=fill_color)

    stroke: ShapeStrokeNone | ShapeStrokeSolid = ShapeStrokeNone()
    stroke_kind = graphic.get(f"{_DRAW}|stroke")
    stroke_color = graphic.get(f"{_SVG}|stroke-color")
    stroke_width = _length(graphic.get(f"{_SVG}|stroke-width"))
    if stroke_kind != "none":
        col = (
            stroke_color
            if (stroke_color and re.fullmatch(r"#[0-9a-fA-F]{6}", stroke_color))
            else ("#000000" if tag in ("line", "connector", "polyline", "path") else None)
        )
        if col is not None:
            stroke = ShapeStrokeSolid(
                color=col,
                width_pt=(stroke_width * 0.75) if (stroke_width and stroke_width > 0) else 0.75,
            )

    x = _length(_attr(node, _SVG, "x", ns)) or 0.0
    y = _length(_attr(node, _SVG, "y", ns)) or 0.0
    w = _length(_attr(node, _SVG, "width", ns))
    h = _length(_attr(node, _SVG, "height", ns))
    geom: ShapeGeometry

    if tag in ("line", "connector"):
        x1_raw = _length(_attr(node, _SVG, "x1", ns))
        y1_raw = _length(_attr(node, _SVG, "y1", ns))
        x2_raw = _length(_attr(node, _SVG, "x2", ns))
        y2_raw = _length(_attr(node, _SVG, "y2", ns))
        d_attr = _attr(node, _SVG, "d", ns)
        if d_attr is None and (
            x1_raw is None or y1_raw is None or x2_raw is None or y2_raw is None
        ):
            return None
        x1 = x1_raw or 0.0
        y1 = y1_raw or 0.0
        x2 = x2_raw or 0.0
        y2 = y2_raw or 0.0
        x0, y0 = min(x1, x2), min(y1, y2)
        bw = max(abs(x2 - x1), 1.0)
        bh = max(abs(y2 - y1), 1.0)
        if tag == "connector" and d_attr:
            ops = parse_svg_path(d_attr)
            coords = [
                (op.coords[i], op.coords[i + 1])
                for op in ops
                for i in range(0, len(op.coords) - 1, 2)
            ]
            if len(coords) >= 2:
                vb = _attr(node, _SVG, "viewBox", ns)
                vb_nums = [float(v) for v in _VEC_NUM_RE.findall(vb)] if vb else []
                vx = vb_nums[0] if len(vb_nums) >= 4 else min(p[0] for p in coords)
                vy = vb_nums[1] if len(vb_nums) >= 4 else min(p[1] for p in coords)
                vw = (
                    vb_nums[2]
                    if (len(vb_nums) >= 4 and vb_nums[2] > 0)
                    else max(max(p[0] for p in coords) - vx, 1.0)
                )
                vh = (
                    vb_nums[3]
                    if (len(vb_nums) >= 4 and vb_nums[3] > 0)
                    else max(max(p[1] for p in coords) - vy, 1.0)
                )
                segs: list[PathMoveTo | PathLineTo | PathCubicBezierTo | PathClose] = []
                for op in ops:
                    if op.kind == "M" and len(op.coords) >= 2:
                        segs.append(PathMoveTo((op.coords[0] - vx) / vw, (op.coords[1] - vy) / vh))
                    elif op.kind == "L" and len(op.coords) >= 2:
                        segs.append(PathLineTo((op.coords[0] - vx) / vw, (op.coords[1] - vy) / vh))
                    elif op.kind == "C" and len(op.coords) >= 6:
                        segs.append(
                            PathCubicBezierTo(
                                (op.coords[0] - vx) / vw,
                                (op.coords[1] - vy) / vh,
                                (op.coords[2] - vx) / vw,
                                (op.coords[3] - vy) / vh,
                                (op.coords[4] - vx) / vw,
                                (op.coords[5] - vy) / vh,
                            )
                        )
                    elif op.kind == "Z":
                        segs.append(PathClose())
                geom = ShapeGeometry(preset="rect", custom=ShapePath(segments=tuple(segs)))
            else:
                geom = ShapeGeometry(
                    preset="rect",
                    custom=ShapePath(
                        segments=(
                            PathMoveTo((x1 - x0) / bw, (y1 - y0) / bh),
                            PathLineTo((x2 - x0) / bw, (y2 - y0) / bh),
                        )
                    ),
                )
        else:
            geom = ShapeGeometry(
                preset="rect",
                custom=ShapePath(
                    segments=(
                        PathMoveTo((x1 - x0) / bw, (y1 - y0) / bh),
                        PathLineTo((x2 - x0) / bw, (y2 - y0) / bh),
                    )
                ),
            )
        x, y, w, h = x0, y0, bw, bh
    elif tag == "rect":
        if not w or not h or w <= 0 or h <= 0:
            return None
        cr = _length(_attr(node, _DRAW, "corner-radius", ns)) or 0.0
        geom = ShapeGeometry(preset="roundRect" if cr > 0.5 else "rect")
    elif tag in ("ellipse", "circle"):
        if not w or not h or w <= 0 or h <= 0:
            return None
        geom = ShapeGeometry(preset="ellipse")
    elif tag in ("polygon", "polyline"):
        if not w or not h or w <= 0 or h <= 0:
            return None
        pts_raw = _attr(node, _DRAW, "points", ns)
        if not pts_raw:
            return None
        nums = [float(v) for v in _VEC_NUM_RE.findall(pts_raw)]
        if len(nums) < 4:
            return None
        pts = [(nums[i], nums[i + 1]) for i in range(0, len(nums) - 1, 2)]
        vb = _attr(node, _SVG, "viewBox", ns)
        vb_nums = [float(v) for v in _VEC_NUM_RE.findall(vb)] if vb else []
        vx = vb_nums[0] if len(vb_nums) >= 4 else min(p[0] for p in pts)
        vy = vb_nums[1] if len(vb_nums) >= 4 else min(p[1] for p in pts)
        vw = (
            vb_nums[2]
            if (len(vb_nums) >= 4 and vb_nums[2] > 0)
            else max(max(p[0] for p in pts) - vx, 1.0)
        )
        vh = (
            vb_nums[3]
            if (len(vb_nums) >= 4 and vb_nums[3] > 0)
            else max(max(p[1] for p in pts) - vy, 1.0)
        )
        segs = [PathMoveTo((pts[0][0] - vx) / vw, (pts[0][1] - vy) / vh)]
        for px, py in pts[1:]:
            segs.append(PathLineTo((px - vx) / vw, (py - vy) / vh))
        if tag == "polygon":
            segs.append(PathClose())
        geom = ShapeGeometry(preset="rect", custom=ShapePath(segments=tuple(segs)))
    else:  # draw:path
        if not w or not h or w <= 0 or h <= 0:
            return None
        d_attr = _attr(node, _SVG, "d", ns)
        if not d_attr:
            return None
        ops = parse_svg_path(d_attr)
        coords = [
            (op.coords[i], op.coords[i + 1])
            for op in ops
            for i in range(0, len(op.coords) - 1, 2)
        ]
        if len(coords) < 2:
            return None
        vb = _attr(node, _SVG, "viewBox", ns)
        vb_nums = [float(v) for v in _VEC_NUM_RE.findall(vb)] if vb else []
        vx = vb_nums[0] if len(vb_nums) >= 4 else min(p[0] for p in coords)
        vy = vb_nums[1] if len(vb_nums) >= 4 else min(p[1] for p in coords)
        vw = (
            vb_nums[2]
            if (len(vb_nums) >= 4 and vb_nums[2] > 0)
            else max(max(p[0] for p in coords) - vx, 1.0)
        )
        vh = (
            vb_nums[3]
            if (len(vb_nums) >= 4 and vb_nums[3] > 0)
            else max(max(p[1] for p in coords) - vy, 1.0)
        )
        segs = []
        for op in ops:
            if op.kind == "M" and len(op.coords) >= 2:
                segs.append(PathMoveTo((op.coords[0] - vx) / vw, (op.coords[1] - vy) / vh))
            elif op.kind == "L" and len(op.coords) >= 2:
                segs.append(PathLineTo((op.coords[0] - vx) / vw, (op.coords[1] - vy) / vh))
            elif op.kind == "C" and len(op.coords) >= 6:
                segs.append(
                    PathCubicBezierTo(
                        (op.coords[0] - vx) / vw,
                        (op.coords[1] - vy) / vh,
                        (op.coords[2] - vx) / vw,
                        (op.coords[3] - vy) / vh,
                        (op.coords[4] - vx) / vw,
                        (op.coords[5] - vy) / vh,
                    )
                )
            elif op.kind == "Z":
                segs.append(PathClose())
        if not segs:
            return None
        geom = ShapeGeometry(preset="rect", custom=ShapePath(segments=tuple(segs)))

    body_paras = _extract_textbox_paragraphs(node, ns, state)
    insets, _ = _text_frame_insets(graphic)
    text_body = ShapeTextBody(body_paras, insets_px=insets) if body_paras else None

    if anchor_type == "as-char":
        return ShapeBlock(
            id=state.next_id("shape"),
            revision=0,
            geometry=geom,
            width_px=w,
            height_px=h,
            align="left",
            fill=fill,
            stroke=stroke,
            text=text_body,
        )

    h_rel = graphic.get(f"{_STYLE}|horizontal-rel")
    v_rel = graphic.get(f"{_STYLE}|vertical-rel")
    wrap_raw = graphic.get(f"{_STYLE}|wrap")
    run_through = graphic.get(f"{_STYLE}|run-through", "foreground")
    z_raw = _attr(node, _DRAW, "z-index", ns)
    z = int(z_raw) if (z_raw and z_raw.lstrip("-").isdigit()) else group_z
    rel_h: Literal["page", "column", "character"] = (
        "page"
        if anchor_type == "page" or h_rel in ("page", "page-content")
        else ("column" if anchor_type == "paragraph" else "character")
    )
    rel_v: Literal["page", "paragraph"] = (
        "page"
        if anchor_type == "page" or v_rel in ("page", "page-content")
        else "paragraph"
    )
    return ShapeBlock(
        id=state.next_id("shape"),
        revision=0,
        geometry=geom,
        width_px=w,
        height_px=h,
        align="left",
        fill=fill,
        stroke=stroke,
        text=text_body,
        wrap="square" if wrap_raw == "parallel" else None,
        anchor=ImageAnchor(
            behind=run_through == "background",
            offset_x_px=x,
            offset_y_px=y,
            rel_from_h=rel_h,
            rel_from_v=rel_v,
            z=z,
        ),
    )
