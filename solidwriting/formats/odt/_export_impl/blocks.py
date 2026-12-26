# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Block, frame, image, and table XML writers for OpenDocument Text export."""

from __future__ import annotations

import base64
from math import isfinite
from xml.etree import ElementTree as ET

from unified_libs.math.mathml.serialize import serialize_mathml

from solidwriting.formats.export_types import ImageBytes
from solidwriting.formats.export_warnings import WarningSink
from solidwriting.formats.odt._export_impl.common import (
    _is_hex_color,
    _package_image,
    _points,
    _q,
    _supports_character_image_anchor,
    _supports_page_image_anchor,
    _supports_paragraph_image_anchor,
    _warn_table_cell,
)
from solidwriting.formats.odt._export_impl.runs import _write_paragraph
from solidwriting.formats.odt._export_impl.styles import _NoteBook, _StyleBook
from solidwriting.formats.odt._namespaces import (
    _DRAW,
    _OFFICE,
    _SVG,
    _TABLE,
    _TEXT,
    _XLINK,
)
from solidwriting.model.document import (
    Block,
    EquationBlock,
    ImageBlock,
    Paragraph,
    ParaStyle,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    TableBlock,
)
from solidwriting.model.table_grid import build_table_grid


def _supports_text_frame(shape: ShapeBlock) -> bool:
    anchor = shape.anchor
    fill_supported = isinstance(shape.fill, ShapeFillNone) or (
        isinstance(shape.fill, ShapeFillSolid)
        and _is_hex_color(shape.fill.color)
    )
    stroke_supported = isinstance(shape.stroke, ShapeStrokeNone) or (
        isinstance(shape.stroke, ShapeStrokeSolid)
        and _is_hex_color(shape.stroke.color)
        and isfinite(shape.stroke.width_pt)
        and shape.stroke.width_pt > 0
        and shape.stroke.dash in (None, "solid")
    )
    return (
        anchor is not None
        and anchor.rel_from_h == "character"
        and anchor.rel_from_v in ("paragraph", "page")
        and anchor.align is None
        and anchor.valign is None
        and anchor.decorative is None
        and shape.geometry.preset == "rect"
        and shape.geometry.adjust is None
        and shape.geometry.custom is None
        and shape.group is None
        and fill_supported
        and stroke_supported
        and shape.text is not None
        and shape.rotation in (None, 0)
        and shape.wrap in (None, "square")
        and shape.width_px > 0
        and shape.height_px > 0
        and isfinite(shape.width_px)
        and isfinite(shape.height_px)
        and isfinite(anchor.offset_x_px)
        and isfinite(anchor.offset_y_px)
    )


def _write_text_frame(
    parent: ET.Element,
    shape: ShapeBlock,
    styles: _StyleBook,
    warnings: WarningSink,
    images: ImageBytes,
    media: dict[str, tuple[bytes, str]],
    notes: _NoteBook,
    *,
    flat: bool = False,
) -> bool:
    if not _supports_text_frame(shape):
        return False
    anchor = shape.anchor
    assert (
        anchor is not None
        and shape.text is not None
        and isinstance(shape.fill, (ShapeFillNone, ShapeFillSolid))
        and isinstance(shape.stroke, (ShapeStrokeNone, ShapeStrokeSolid))
    )
    insets = shape.text.insets_px
    if insets is not None and any(
        value is not None and (not isfinite(value) or value < 0)
        for value in insets
    ):
        warnings.warn(
            "odt-text-frame-insets-flattened",
            "Invalid text-frame padding was omitted from the ODT export.",
        )
        def valid_inset(value: float | None) -> float | None:
            return value if value is None or (isfinite(value) and value >= 0) else None

        insets = (
            valid_inset(insets[0]),
            valid_inset(insets[1]),
            valid_inset(insets[2]),
            valid_inset(insets[3]),
        )
    frame_attrs = {
        _q(_TEXT, "anchor-type"): "char",
        _q(_DRAW, "style-name"): styles.text_frame_style(
            anchor.behind,
            shape.wrap == "square",
            shape.fill,
            shape.stroke,
            insets,
        ),
        _q(_SVG, "x"): _points(anchor.offset_x_px),
        _q(_SVG, "y"): _points(anchor.offset_y_px),
        _q(_SVG, "width"): _points(shape.width_px),
        _q(_SVG, "height"): _points(shape.height_px),
    }
    if anchor.z is not None:
        frame_attrs[_q(_DRAW, "z-index")] = str(anchor.z)
    frame = ET.SubElement(parent, _q(_DRAW, "frame"), frame_attrs)
    text_box = ET.SubElement(frame, _q(_DRAW, "text-box"))
    _write_blocks(
        text_box,
        shape.text.blocks,
        styles,
        warnings,
        images,
        media,
        notes,
        flat=flat,
    )
    return True


def _supports_in_flow_custom_shape(shape: ShapeBlock) -> bool:
    fill = ShapeFillNone() if shape.fill is None else shape.fill
    stroke = ShapeStrokeNone() if shape.stroke is None else shape.stroke
    fill_supported = isinstance(fill, ShapeFillNone) or (
        isinstance(fill, ShapeFillSolid) and _is_hex_color(fill.color)
    )
    stroke_supported = isinstance(stroke, ShapeStrokeNone) or (
        isinstance(stroke, ShapeStrokeSolid)
        and _is_hex_color(stroke.color)
        and isfinite(stroke.width_pt)
        and stroke.width_pt > 0
        and stroke.dash in (None, "solid")
    )
    return (
        shape.anchor is None
        and shape.geometry.preset == "rect"
        and shape.geometry.adjust is None
        and shape.geometry.custom is None
        and shape.group is None
        and fill_supported
        and stroke_supported
        and shape.text is not None
        and shape.rotation in (None, 0)
        and shape.width_px > 0
        and shape.height_px > 0
        and isfinite(shape.width_px)
        and isfinite(shape.height_px)
    )


def _write_in_flow_custom_shape(
    parent: ET.Element,
    shape: ShapeBlock,
    styles: _StyleBook,
    warnings: WarningSink,
    images: ImageBytes,
    media: dict[str, tuple[bytes, str]],
    notes: _NoteBook,
    *,
    master_page_name: str | None = None,
    flat: bool = False,
) -> bool:
    if not _supports_in_flow_custom_shape(shape):
        return False
    assert shape.text is not None
    fill: ShapeFillNone | ShapeFillSolid = (
        ShapeFillNone()
        if shape.fill is None
        else shape.fill  # type: ignore[assignment]
    )
    stroke: ShapeStrokeNone | ShapeStrokeSolid = (
        ShapeStrokeNone()
        if shape.stroke is None
        else shape.stroke  # type: ignore[assignment]
    )
    paragraph_node = ET.SubElement(
        parent,
        _q(_TEXT, "p"),
        {
            _q(_TEXT, "style-name"): styles.paragraph(
                ParaStyle(
                    align=shape.align,
                    line_height=1.0,
                    space_before_px=shape.space_before_px or 0.0,
                    space_after_px=shape.space_after_px or 0.0,
                    indent_first_line_px=0.0,
                    indent_left_px=0.0,
                ),
                master_page_name=master_page_name,
            )
        },
    )
    custom = ET.SubElement(
        paragraph_node,
        _q(_DRAW, "custom-shape"),
        {
            _q(_TEXT, "anchor-type"): "as-char",
            _q(_DRAW, "style-name"): styles.custom_shape_style(
                fill,
                stroke,
                shape.text.insets_px,
                shape.text.vertical_anchor,
                shape.text.wrap_none,
            ),
            _q(_SVG, "width"): _points(shape.width_px),
            _q(_SVG, "height"): _points(shape.height_px),
        },
    )
    _write_blocks(
        custom,
        shape.text.blocks,
        styles,
        warnings,
        images,
        media,
        notes,
        flat=flat,
    )
    ET.SubElement(
        custom,
        _q(_DRAW, "enhanced-geometry"),
        {
            _q(_DRAW, "type"): "ooxml-rect",
            _q(_SVG, "viewBox"): "0 0 21600 21600",
            _q(_DRAW, "enhanced-path"): "M 0 0 L 21600 0 21600 21600 0 21600 Z N",
        },
    )
    return True


def _write_image(
    parent: ET.Element,
    image: ImageBlock,
    styles: _StyleBook,
    images: ImageBytes,
    media: dict[str, tuple[bytes, str]],
    warnings: WarningSink,
    *,
    master_page_name: str | None = None,
    flat: bool = False,
) -> bool:
    paragraph = ET.SubElement(
        parent,
        _q(_TEXT, "p"),
        {
            _q(_TEXT, "style-name"): styles.paragraph(
                ParaStyle(
                    align=image.align,
                    line_height=1.0,
                    space_before_px=0.0,
                    space_after_px=0.0,
                    indent_first_line_px=0.0,
                    indent_left_px=0.0,
                ),
                master_page_name=master_page_name,
            )
        },
    )
    if not _write_image_frame(
        paragraph, image, styles, images, media, warnings, flat=flat
    ):
        parent.remove(paragraph)
        return False
    return True


def _write_image_frame(
    parent: ET.Element,
    image: ImageBlock,
    styles: _StyleBook,
    images: ImageBytes,
    media: dict[str, tuple[bytes, str]],
    warnings: WarningSink,
    *,
    flat: bool = False,
) -> bool:
    path = _package_image(image, images, media, warnings)
    if path is None:
        return False
    if _supports_page_image_anchor(image):
        anchor = image.anchor
        assert anchor is not None
        frame_attrs = {
            _q(_TEXT, "anchor-type"): "page",
            _q(_DRAW, "style-name"): styles.page_image_style(
                anchor.behind, wrap_square=(image.wrap == "square")
            ),
            _q(_SVG, "x"): _points(anchor.offset_x_px),
            _q(_SVG, "y"): _points(anchor.offset_y_px),
            _q(_SVG, "width"): _points(image.width_px),
            _q(_SVG, "height"): _points(image.height_px),
        }
        if anchor.z is not None:
            frame_attrs[_q(_DRAW, "z-index")] = str(anchor.z)
    elif _supports_paragraph_image_anchor(image):
        anchor = image.anchor
        assert anchor is not None
        frame_attrs = {
            _q(_TEXT, "anchor-type"): "paragraph",
            _q(_DRAW, "style-name"): styles.paragraph_image_style(
                anchor, wrap_square=(image.wrap == "square")
            ),
            _q(_SVG, "x"): _points(anchor.offset_x_px),
            _q(_SVG, "y"): _points(anchor.offset_y_px),
            _q(_SVG, "width"): _points(image.width_px),
            _q(_SVG, "height"): _points(image.height_px),
        }
        if anchor.z is not None:
            frame_attrs[_q(_DRAW, "z-index")] = str(anchor.z)
    elif _supports_character_image_anchor(image):
        anchor = image.anchor
        assert anchor is not None
        frame_attrs = {
            _q(_TEXT, "anchor-type"): "char",
            _q(_DRAW, "style-name"): styles.character_image_style(anchor),
            _q(_SVG, "x"): _points(anchor.offset_x_px),
            _q(_SVG, "y"): _points(anchor.offset_y_px),
            _q(_SVG, "width"): _points(image.width_px),
            _q(_SVG, "height"): _points(image.height_px),
        }
        if anchor.z is not None:
            frame_attrs[_q(_DRAW, "z-index")] = str(anchor.z)
    else:
        frame_attrs = {
            _q(_TEXT, "anchor-type"): "as-char",
            _q(_SVG, "width"): _points(image.width_px),
            _q(_SVG, "height"): _points(image.height_px),
        }
    frame = ET.SubElement(parent, _q(_DRAW, "frame"), frame_attrs)
    if flat:
        data, mime = media[path]
        image_node = ET.SubElement(
            frame,
            _q(_DRAW, "image"),
            {_q(_DRAW, "mime-type"): mime},
        )
        binary = ET.SubElement(image_node, _q(_OFFICE, "binary-data"))
        binary.text = base64.b64encode(data).decode("ascii")
    else:
        ET.SubElement(
            frame,
            _q(_DRAW, "image"),
            {
                _q(_XLINK, "href"): path,
                _q(_XLINK, "type"): "simple",
                _q(_XLINK, "show"): "embed",
                _q(_XLINK, "actuate"): "onLoad",
            },
        )
    return True


def _write_anchored_objects(
    parent: ET.Element,
    blocks: tuple[Block, ...],
    index: int,
    styles: _StyleBook,
    warnings: WarningSink,
    images: ImageBytes,
    media: dict[str, tuple[bytes, str]],
    notes: _NoteBook,
    *,
    flat: bool = False,
) -> int:
    while index < len(blocks):
        block = blocks[index]
        if isinstance(block, ShapeBlock):
            written = _write_text_frame(
                parent,
                block,
                styles,
                warnings,
                images,
                media,
                notes,
                flat=flat,
            )
        elif isinstance(block, ImageBlock) and _supports_character_image_anchor(
            block
        ):
            written = _write_image_frame(
                parent,
                block,
                styles,
                images,
                media,
                warnings,
                flat=flat,
            )
        else:
            break
        if not written:
            break
        index += 1
    return index


def _write_blocks(
    parent: ET.Element,
    blocks: tuple[Block, ...],
    styles: _StyleBook,
    warnings: WarningSink,
    images: ImageBytes,
    media: dict[str, tuple[bytes, str]],
    notes: _NoteBook,
    *,
    main_flow: bool = False,
    flat: bool = False,
    _partition_sections: bool = True,
) -> None:
    if main_flow and _partition_sections:
        # Partition continuous multi-column section spans into <text:section> wrappers.
        has_multi_col = any(
            isinstance(b, Paragraph)
            and b.style.section_break is not None
            and b.style.section_break.type == "continuous"
            and b.style.section_break.props.columns is not None
            and getattr(b.style.section_break.props.columns, "count", 0) > 1
            for b in blocks
        )
        if has_multi_col:
            span_start = 0
            sec_num = 0
            first_span = True
            for i, blk in enumerate(blocks):
                if (
                    isinstance(blk, Paragraph)
                    and blk.style.section_break is not None
                    and blk.style.section_break.type == "continuous"
                ):
                    span = blocks[span_start : i + 1]
                    cols = blk.style.section_break.props.columns
                    col_count = getattr(cols, "count", 0) if cols is not None else 0
                    if col_count > 1:
                        sec_num += 1
                        gap_px = float(getattr(cols, "gap_px", 36.0))
                        sect_style = styles.section_style(col_count, gap_px)
                        sect_el = ET.SubElement(
                            parent,
                            _q(_TEXT, "section"),
                            {
                                _q(_TEXT, "style-name"): sect_style,
                                _q(_TEXT, "name"): f"Section{sec_num}",
                            },
                        )
                        _write_blocks(
                            sect_el,
                            span,
                            styles,
                            warnings,
                            images,
                            media,
                            notes,
                            main_flow=first_span,
                            flat=flat,
                            _partition_sections=False,
                        )
                    else:
                        _write_blocks(
                            parent,
                            span,
                            styles,
                            warnings,
                            images,
                            media,
                            notes,
                            main_flow=first_span,
                            flat=flat,
                            _partition_sections=False,
                        )
                    first_span = False
                    span_start = i + 1
            if span_start < len(blocks):
                _write_blocks(
                    parent,
                    blocks[span_start:],
                    styles,
                    warnings,
                    images,
                    media,
                    notes,
                    main_flow=first_span,
                    flat=flat,
                    _partition_sections=False,
                )
            return
    index = 0
    seen_list_ids: set[str] = set()
    first_flow_pending = main_flow
    while index < len(blocks):
        block = blocks[index]
        if isinstance(block, Paragraph):
            list_ref = block.style.list
            list_style = (
                None
                if list_ref is None or list_ref.numbering_change_xml is not None
                else styles.list_style(list_ref.list_id, list_ref.level)
            )
            if list_ref is not None and list_style is not None:
                if list_ref.list_id in seen_list_ids:
                    warnings.warn(
                        "odt-list-continuation-flattened",
                        "Separated ODT list groups restart instead of "
                        "continuing the prior counter.",
                    )
                seen_list_ids.add(list_ref.list_id)
                list_node = ET.SubElement(
                    parent,
                    _q(_TEXT, "list"),
                    {_q(_TEXT, "style-name"): list_style},
                )
                while index < len(blocks):
                    item = blocks[index]
                    item_ref = (
                        item.style.list if isinstance(item, Paragraph) else None
                    )
                    if (
                        not isinstance(item, Paragraph)
                        or item_ref is None
                        or item_ref.list_id != list_ref.list_id
                        or item_ref.level != 0
                        or item_ref.numbering_change_xml is not None
                    ):
                        break
                    list_item = ET.SubElement(list_node, _q(_TEXT, "list-item"))
                    _write_paragraph(
                        list_item,
                        item,
                        styles,
                        warnings,
                        notes,
                        list_supported=True,
                        master_page_name=(
                            "Default" if first_flow_pending else None
                        ),
                        flat=flat,
                    )
                    first_flow_pending = False
                    index += 1
                    index = _write_anchored_objects(
                        list_item,
                        blocks,
                        index,
                        styles,
                        warnings,
                        images,
                        media,
                        notes,
                        flat=flat,
                    )
                continue
            paragraph_node = _write_paragraph(
                parent,
                block,
                styles,
                warnings,
                notes,
                master_page_name=("Default" if first_flow_pending else None),
                flat=flat,
            )
            first_flow_pending = False
            index += 1
            index = _write_anchored_objects(
                paragraph_node,
                blocks,
                index,
                styles,
                warnings,
                images,
                media,
                notes,
                flat=flat,
            )
            continue
        if isinstance(block, ImageBlock):
            image_written = _write_image(
                parent,
                block,
                styles,
                images,
                media,
                warnings,
                master_page_name=("Default" if first_flow_pending else None),
                flat=flat,
            )
            if image_written:
                first_flow_pending = False
            index += 1
            continue
        if isinstance(block, TableBlock):
            table_attrs: dict[str, str] = {}
            table_style = styles.table_style(
                block,
                master_page_name=("Default" if first_flow_pending else None),
            )
            first_flow_pending = False
            if table_style is not None:
                table_attrs[_q(_TABLE, "style-name")] = table_style
            table = ET.SubElement(parent, _q(_TABLE, "table"), table_attrs)
            if (
                (block.width_mode not in (None, "fixed"))
                or (
                    block.preferred_width is not None
                    and block.width_mode not in (None, "fixed")
                )
                or (block.preferred_width is not None and block.preferred_width.value <= 0)
                or (block.align not in (None, "left", "center"))
                or (block.indent_px is not None and not isfinite(block.indent_px))
            ):
                warnings.warn(
                    "odt-table-width-flattened",
                    "Some table width, alignment, or layout properties are not "
                    "exported by the ODT subset.",
                )
            grid = build_table_grid(block)
            if grid.cols:
                for style_name, repeat in styles.table_column_specs(
                    block.col_fractions,
                    grid.cols,
                    table_width_px=(
                        block.preferred_width.value
                        if block.width_mode in (None, "fixed")
                        and block.preferred_width is not None
                        and block.preferred_width.type == "px"
                        else None
                    ),
                ):
                    column_attrs = {_q(_TABLE, "style-name"): style_name}
                    if repeat > 1:
                        column_attrs[_q(_TABLE, "number-columns-repeated")] = str(
                            repeat
                        )
                    ET.SubElement(
                        table,
                        _q(_TABLE, "table-column"),
                        column_attrs,
                    )
            header_row_count = 0
            for row in block.rows:
                if row.props is None or row.props.repeat_header is not True:
                    break
                header_row_count += 1
            header_rows_node = (
                ET.SubElement(table, _q(_TABLE, "table-header-rows"))
                if header_row_count
                else None
            )
            has_grid_holes = False
            for row_index, grid_row in enumerate(grid.slots):
                row_props = block.rows[row_index].props
                row_attrs: dict[str, str] = {}
                if row_props is not None:
                    if row_props.height is not None:
                        row_attrs[_q(_TABLE, "style-name")] = styles.table_row_style(
                            row_props.height
                        )
                    if any(
                        (
                            row_props.cant_split is not None,
                            (
                                row_props.repeat_header is True
                                and row_index >= header_row_count
                            ),
                            row_props.row_change_xml is not None,
                            row_props.tbl_prex_xml is not None,
                        )
                    ):
                        warnings.warn(
                            "odt-table-row-properties-flattened",
                            "Some table-row properties are not exported by the ODT subset.",
                        )
                row_parent = (
                    header_rows_node
                    if header_rows_node is not None and row_index < header_row_count
                    else table
                )
                row_node = ET.SubElement(
                    row_parent,
                    _q(_TABLE, "table-row"),
                    row_attrs,
                )
                last_occupied_column = max(
                    (
                        column_index
                        for column_index, slot in enumerate(grid_row)
                        if slot is not None
                    ),
                    default=-1,
                )
                column = 0
                while column < grid.cols:
                    slot = grid_row[column]
                    if slot is None:
                        if column > last_occupied_column:
                            break
                        has_grid_holes = True
                        cell_node = ET.SubElement(row_node, _q(_TABLE, "table-cell"))
                        ET.SubElement(cell_node, _q(_TEXT, "p"))
                        column += 1
                        continue
                    if slot.origin_row != row_index or slot.origin_col != column:
                        ET.SubElement(row_node, _q(_TABLE, "covered-table-cell"))
                        column += 1
                        continue
                    attrs: dict[str, str] = {}
                    if slot.col_span > 1:
                        attrs[_q(_TABLE, "number-columns-spanned")] = str(
                            slot.col_span
                        )
                    if slot.row_span > 1:
                        attrs[_q(_TABLE, "number-rows-spanned")] = str(slot.row_span)
                    _warn_table_cell(slot.cell, warnings)
                    cell_style = styles.cell(slot.cell)
                    if cell_style is not None:
                        attrs[_q(_TABLE, "style-name")] = cell_style
                    cell_node = ET.SubElement(
                        row_node, _q(_TABLE, "table-cell"), attrs
                    )
                    if slot.cell.blocks:
                        _write_blocks(
                            cell_node,
                            slot.cell.blocks,
                            styles,
                            warnings,
                            images,
                            media,
                            notes,
                            flat=flat,
                        )
                    else:
                        ET.SubElement(cell_node, _q(_TEXT, "p"))
                    for _ in range(1, slot.col_span):
                        ET.SubElement(row_node, _q(_TABLE, "covered-table-cell"))
                    column += slot.col_span
            if has_grid_holes:
                warnings.warn(
                    "odt-table-grid-hole-filled",
                    "Blank cells were added for unowned positions in a table grid.",
                )
            index += 1
            continue
        if isinstance(block, ShapeBlock):
            if _supports_in_flow_custom_shape(block):
                _write_in_flow_custom_shape(
                    parent,
                    block,
                    styles,
                    warnings,
                    images,
                    media,
                    notes,
                    master_page_name=("Default" if first_flow_pending else None),
                    flat=flat,
                )
                first_flow_pending = False
                index += 1
                continue
            if _supports_text_frame(block):
                paragraph_node = ET.SubElement(
                    parent,
                    _q(_TEXT, "p"),
                    {
                        _q(_TEXT, "style-name"): styles.paragraph(
                            ParaStyle(
                                align="left",
                                line_height=1.0,
                                space_before_px=0.0,
                                space_after_px=0.0,
                                indent_first_line_px=0.0,
                                indent_left_px=0.0,
                            ),
                            master_page_name=(
                                "Default" if first_flow_pending else None
                            ),
                        )
                    },
                )
                _write_text_frame(
                    paragraph_node,
                    block,
                    styles,
                    warnings,
                    images,
                    media,
                    notes,
                    flat=flat,
                )
                first_flow_pending = False
                index += 1
                continue
        if isinstance(block, EquationBlock):
            obj_name = styles.next_math_object_name()
            if not flat:
                mathml = (
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    + serialize_mathml(block.equation)
                ).encode("utf-8")
                media[f"{obj_name}/content.xml"] = (mathml, "text/xml")
            paragraph_node = ET.SubElement(
                parent,
                _q(_TEXT, "p"),
                {
                    _q(_TEXT, "style-name"): styles.paragraph(
                        ParaStyle(
                            align="center" if block.equation.display else "left",
                            line_height=1.0,
                            space_before_px=0.0,
                            space_after_px=0.0,
                            indent_first_line_px=0.0,
                            indent_left_px=0.0,
                        ),
                        master_page_name=(
                            "Default" if first_flow_pending else None
                        ),
                    )
                },
            )
            frame_node = ET.SubElement(
                paragraph_node,
                _q(_DRAW, "frame"),
                {
                    _q(_TEXT, "anchor-type"): "as-char",
                    _q(_DRAW, "name"): obj_name,
                },
            )
            if flat:
                object_node = ET.SubElement(frame_node, _q(_DRAW, "object"))
                object_node.append(ET.fromstring(serialize_mathml(block.equation)))
            else:
                ET.SubElement(
                    frame_node,
                    _q(_DRAW, "object"),
                    {
                        _q(_XLINK, "href"): f"./{obj_name}",
                        _q(_XLINK, "type"): "simple",
                        _q(_XLINK, "show"): "embed",
                        _q(_XLINK, "actuate"): "onLoad",
                    },
                )
            first_flow_pending = False
            index += 1
            continue
        else:
            warnings.warn(
                "odt-object-skipped",
                "Images, shapes, and custom blocks are not yet exported to ODT.",
            )
        index += 1
