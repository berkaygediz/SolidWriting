# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Parse ODF block containers, lists, and tables."""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator
from dataclasses import replace
from typing import Literal, cast

from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx.types import WarningSink
from solidwriting.formats.odt._import_impl.frames import (
    _ODF_VECTOR_TAGS,
    _anchored_custom_shape,
    _caption_frame_blocks,
    _chart_object_block,
    _math_object_block,
    _odf_vector_shape,
    _text_frame_paragraph_blocks,
    _text_frame_shape,
)
from solidwriting.formats.odt._import_impl.images import _image_frame_block
from solidwriting.formats.odt._import_impl.paragraphs import (
    _image_only_paragraph,
    _paragraph,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_REPEAT,
    _NUMBER_RE,
    _ImportState,
)
from solidwriting.formats.odt._import_impl.styles import (
    _length,
    _parse_odf_border,
    _property,
    _resolved_style,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _attr,
    _elements,
    _int_attr,
    _is,
)
from solidwriting.formats.odt._namespaces import _DRAW, _FO, _STYLE, _TABLE, _TEXT
from solidwriting.model.document import (
    Block,
    CellBorders,
    CellMargin,
    ColumnsSpec,
    Paragraph,
    ParaListRef,
    RowHeight,
    RowProps,
    SectionBreak,
    SectionPatch,
    TableBlock,
    TableCell,
    TablePreferredWidth,
    TableRow,
)
from solidwriting.model.table_grid import build_table_grid


def _parse_blocks(
    nodes: Iterable[XmlNode | str],
    ns: dict[str, str],
    state: _ImportState,
    *,
    allow_lists: bool = True,
) -> tuple[Block, ...]:
    out: list[Block] = []
    for node in _elements(nodes):
        if _is(node, _TEXT, "p", ns) or _is(node, _TEXT, "h", ns):
            image = _image_only_paragraph(node, ns, state)
            if image is not None:
                out.append(image)
            else:
                text_frames = _text_frame_paragraph_blocks(node, ns, state)
                out.extend(
                    text_frames
                    if text_frames is not None
                    else (_paragraph(node, ns, state),)
                )
        elif _is(node, _TABLE, "table", ns):
            out.append(_table(node, ns, state))
        elif _is(node, _TEXT, "list", ns):
            if allow_lists:
                out.extend(_parse_list(node, ns, state))
            else:
                state.warnings.add(
                    "odt-nested-lists-flattened",
                    "Nested or unsupported ODT lists were imported as plain paragraphs.",
                )
                out.extend(
                    _parse_blocks(node.children, ns, state, allow_lists=False)
                )
        elif _is(node, _TEXT, "section", ns):
            sec_style_name = _attr(node, _TEXT, "style-name", ns)
            sec_cols = (
                _resolved_style(sec_style_name, "section", state).section_columns
                if sec_style_name
                else None
            )
            inner = list(_parse_blocks(node.children, ns, state, allow_lists=allow_lists))
            if sec_cols is not None and sec_cols[0] > 1 and inner:
                col_count, col_gap = sec_cols
                state.has_continuous_section = True
                for idx in range(len(out) - 1, -1, -1):
                    prev = out[idx]
                    if isinstance(prev, Paragraph):
                        if prev.style.section_break is None:
                            # SectionBreak.props describes the section being terminated
                            # (1-column before entering the multi-column ODF section).
                            out[idx] = replace(
                                prev,
                                style=replace(
                                    prev.style,
                                    section_break=SectionBreak(
                                        type="continuous",
                                        props=SectionPatch(),
                                    ),
                                ),
                            )
                        break
                # Balance short multi-column sections across columns when no explicit
                # column breaks exist inside the section.
                para_indices = [i for i, b in enumerate(inner) if isinstance(b, Paragraph)]
                if len(para_indices) >= col_count and not any(
                    isinstance(b, Paragraph) and b.style.column_break_before
                    for b in inner
                ):
                    per_col = math.ceil(len(para_indices) / col_count)
                    for col_i in range(1, col_count):
                        target_pos = col_i * per_col
                        if target_pos < len(para_indices):
                            p_idx = para_indices[target_pos]
                            target_p = inner[p_idx]
                            assert isinstance(target_p, Paragraph)
                            inner[p_idx] = replace(
                                target_p,
                                style=replace(target_p.style, column_break_before=True),
                            )
                for idx in range(len(inner) - 1, -1, -1):
                    last = inner[idx]
                    if isinstance(last, Paragraph):
                        if last.style.section_break is None:
                            # SectionBreak.props describes this multi-column section
                            # being terminated so following blocks return to doc.section.
                            inner[idx] = replace(
                                last,
                                style=replace(
                                    last.style,
                                    section_break=SectionBreak(
                                        type="continuous",
                                        props=SectionPatch(
                                            columns=ColumnsSpec(
                                                count=col_count, gap_px=col_gap
                                            )
                                        ),
                                    ),
                                ),
                            )
                        break
            out.extend(inner)
        elif _is(node, _TEXT, "list-item", ns):
            out.extend(
                _parse_blocks(node.children, ns, state, allow_lists=allow_lists)
            )
        elif _is(node, _TEXT, "list-header", ns):
            out.extend(
                _parse_blocks(node.children, ns, state, allow_lists=False)
            )
        elif _is(node, _TEXT, "numbered-paragraph", ns):
            state.warnings.add(
                "odt-list-form-unsupported",
                "ODT numbered paragraphs were imported without list markers.",
            )
            out.append(_paragraph(node, ns, state))
        elif _is(node, _DRAW, "frame", ns):
            parsed_math = _math_object_block(node, ns, state)
            if parsed_math is not None:
                out.append(parsed_math)
                continue
            parsed_chart = _chart_object_block(node, ns, state)
            if parsed_chart is not None:
                out.append(parsed_chart)
                continue
            parsed_caption = _caption_frame_blocks(node, ns, state)
            if parsed_caption is not None:
                out.extend(parsed_caption)
                continue
            parsed_frame = _text_frame_shape(node, ns, state)
            if parsed_frame is not None:
                shape, unsupported_formatting = parsed_frame
                out.append(shape)
                if unsupported_formatting:
                    state.warnings.add(
                        "odt-text-frame-format-flattened",
                        "Some ODT text-frame margins, padding, or graphic "
                        "formatting were not represented.",
                    )
                continue
            parsed_img = _image_frame_block(node, ns, state)
            if parsed_img is not None:
                img_blk, unsupported_formatting = parsed_img
                out.append(img_blk)
                if unsupported_formatting:
                    state.warnings.add(
                        "odt-image-format-flattened",
                        "Some ODT image filters, margins, padding, or frame formatting "
                        "were not represented.",
                    )
                continue
            state.warnings.add(
                "odt-drawing-skipped",
                "Embedded ODT images or objects are not yet imported.",
            )
        elif _is(node, _DRAW, "custom-shape", ns):
            parsed_cs = _anchored_custom_shape(node, ns, state)
            if parsed_cs is not None:
                out.append(parsed_cs[0])
            else:
                state.warnings.add(
                    "odt-drawing-skipped",
                    "Embedded ODT images or objects are not yet imported.",
                )
        elif any(_is(node, _DRAW, tag, ns) for tag in _ODF_VECTOR_TAGS):
            parsed_vec = _odf_vector_shape(node, ns, state)
            if parsed_vec is not None:
                out.append(parsed_vec)
            else:
                state.warnings.add(
                    "odt-drawing-skipped",
                    "Embedded ODT images or objects are not yet imported.",
                )
        elif _is(node, _DRAW, "g", ns):
            out.extend(_parse_blocks(node.children, ns, state, allow_lists=allow_lists))
        elif _is(node, _DRAW, "object", ns):
            state.warnings.add(
                "odt-drawing-skipped",
                "Embedded ODT images or objects are not yet imported.",
            )
    return tuple(out)


def _parse_list(
    node: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
    *,
    list_level: int = 0,
    parent_list_id: str | None = None,
) -> tuple[Block, ...]:
    style_name = _attr(node, _TEXT, "style-name", ns)
    definition = None if style_name is None else state.list_styles.get(style_name)
    if definition is None and parent_list_id is not None:
        list_id: str | None = parent_list_id
    elif definition is None:
        state.warnings.add(
            "odt-list-style-unsupported",
            "An ODT list without a supported list style was flattened.",
        )
        return _parse_blocks(node.children, ns, state, allow_lists=False)
    else:
        continue_num = _attr(node, _TEXT, "continue-numbering", ns)
        continue_id = _attr(node, _TEXT, "continue-list", ns)
        xml_id = node.attributes.get("xml:id")
        list_id = parent_list_id if list_level > 0 else None
        if list_id is None and continue_id and continue_id in state.lists_by_xml_id:
            list_id = state.lists_by_xml_id[continue_id]
        elif (
            list_id is None
            and continue_num == "true"
            and style_name
            and style_name in state.last_list_by_style
        ):
            list_id = state.last_list_by_style[style_name]
        elif list_id is None and (continue_num is not None or continue_id is not None):
            state.warnings.add(
                "odt-list-continuation-flattened",
                "ODT list continuation target was not found and started a new list.",
            )

        if list_id is None:
            list_id = state.next_id("list")
            state.lists[list_id] = replace(definition, id=list_id)
        if style_name and list_level == 0:
            state.last_list_by_style[style_name] = list_id
        if xml_id:
            state.lists_by_xml_id[xml_id] = list_id

    assert list_id is not None
    effective_level = min(8, max(0, list_level))
    existing_def = state.lists.get(list_id)
    if existing_def is not None and effective_level >= len(existing_def.levels):
        base_lvl = existing_def.levels[-1]
        padded = list(existing_def.levels)
        while len(padded) <= effective_level:
            padded.append(
                replace(base_lvl, indent_left_px=24.0 * (len(padded) + 1))
            )
        state.lists[list_id] = replace(existing_def, levels=tuple(padded))

    reference = ParaListRef(list_id=list_id, level=effective_level)
    out: list[Block] = []
    for item in _elements(node.children):
        if _is(item, _TEXT, "list-header", ns):
            out.extend(_parse_blocks(item.children, ns, state, allow_lists=True))
            continue
        if not _is(item, _TEXT, "list-item", ns):
            state.warnings.add(
                "odt-list-form-unsupported",
                "ODT list headers or non-item children were imported as plain paragraphs.",
            )
            out.extend(_parse_blocks((item,), ns, state, allow_lists=False))
            continue

        marker_attached = False
        for child in _elements(item.children):
            if _is(child, _TEXT, "p", ns) or _is(child, _TEXT, "h", ns):
                image = _image_only_paragraph(child, ns, state)
                if image is not None:
                    if isinstance(image, Paragraph) and not marker_attached:
                        image = replace(
                            image,
                            style=replace(image.style, list=reference),
                        )
                        marker_attached = True
                    out.append(image)
                else:
                    text_frames = _text_frame_paragraph_blocks(child, ns, state)
                    blocks = (
                        text_frames
                        if text_frames is not None
                        else (_paragraph(child, ns, state),)
                    )
                    for block in blocks:
                        if isinstance(block, Paragraph) and not marker_attached:
                            block = replace(
                                block,
                                style=replace(block.style, list=reference),
                            )
                            marker_attached = True
                        out.append(block)
            elif _is(child, _TEXT, "list", ns):
                out.extend(
                    _parse_list(
                        child,
                        ns,
                        state,
                        list_level=effective_level + 1,
                        parent_list_id=list_id,
                    )
                )
            else:
                out.extend(
                    _parse_blocks((child,), ns, state, allow_lists=False)
                )
    return tuple(out)


def _row_nodes(
    node: XmlNode,
    ns: dict[str, str],
    *,
    in_header_group: bool = False,
) -> Iterator[tuple[XmlNode, bool]]:
    for child in _elements(node.children):
        if _is(child, _TABLE, "table-row", ns):
            yield child, in_header_group
        elif _is(child, _TABLE, "table-header-rows", ns):
            yield from _row_nodes(child, ns, in_header_group=True)
        elif _is(child, _TABLE, "table-row-group", ns):
            yield from _row_nodes(
                child,
                ns,
                in_header_group=in_header_group,
            )


def _column_nodes(node: XmlNode, ns: dict[str, str]) -> Iterator[XmlNode]:
    for child in _elements(node.children):
        if _is(child, _TABLE, "table-column", ns):
            yield child
        elif _is(child, _TABLE, "table-column-group", ns) or _is(
            child, _TABLE, "table-header-columns", ns
        ):
            yield from _column_nodes(child, ns)


def _table_column_fractions(
    node: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
    grid_columns: int,
) -> tuple[float, ...] | None:
    widths: list[tuple[str, float]] = []
    supported = {
        f"{_STYLE}|column-width",
        f"{_STYLE}|rel-column-width",
    }
    for column_node in _column_nodes(node, ns):
        style_name = _attr(column_node, _TABLE, "style-name", ns)
        properties = _resolved_style(style_name, "table-column", state).column
        if properties.keys() - supported:
            state.warnings.add(
                "odt-table-column-format-unsupported",
                "Some ODT table-column properties are not represented by the model.",
            )
        absolute_text = _property(properties, _STYLE, "column-width")
        relative_text = _property(properties, _STYLE, "rel-column-width")
        absolute_width = _length(absolute_text)
        relative_width: float | None = None
        if relative_text is not None and relative_text.endswith("*"):
            match = _NUMBER_RE.match(relative_text[:-1])
            if match is not None and match.group(2) == "":
                relative_width = float(match.group(1))
        if absolute_text is not None and relative_text is not None:
            # ODF commonly emits both style:column-width and
            # style:rel-column-width on every column; prefer the valid absolute
            # width and fall back to the relative weight.
            if absolute_width is not None and math.isfinite(absolute_width) and absolute_width > 0:
                width_kind = "absolute"
                width = absolute_width
            elif (
                relative_width is not None
                and math.isfinite(relative_width)
                and relative_width > 0
            ):
                width_kind = "relative"
                width = relative_width
            else:
                state.warnings.add(
                    "odt-table-column-width-unsupported",
                    "A table-column width could not be represented.",
                )
                return None
        elif absolute_text is not None:
            if absolute_width is None or not math.isfinite(absolute_width):
                state.warnings.add(
                    "odt-table-column-width-unsupported",
                    "A table-column width could not be represented.",
                )
                return None
            width_kind = "absolute"
            width = absolute_width
        elif relative_text is not None:
            if (
                relative_width is None
                or not math.isfinite(relative_width)
                or relative_width <= 0
            ):
                state.warnings.add(
                    "odt-table-column-width-unsupported",
                    "A relative table-column width could not be represented.",
                )
                return None
            width_kind = "relative"
            width = relative_width
        else:
            state.warnings.add(
                "odt-table-column-width-unsupported",
                "Table columns without explicit widths use the application default.",
            )
            return None

        repeat_text = _attr(column_node, _TABLE, "number-columns-repeated", ns)
        try:
            repeat = min(_MAX_REPEAT, max(1, int(repeat_text or "1")))
        except ValueError:
            repeat = 1
        if repeat_text is not None and repeat == _MAX_REPEAT:
            state.warnings.add(
                "odt-repeat-limit",
                "An excessive repeated table-column count was capped.",
            )
        widths.extend((width_kind, width) for _ in range(repeat))

    if not widths:
        return None
    if len(widths) != grid_columns:
        state.warnings.add(
            "odt-table-column-width-unsupported",
            "Declared table-column widths do not match the table grid.",
        )
        return None
    kinds = {kind for kind, _ in widths}
    values = [width for _, width in widths]
    if len(kinds) != 1 or any(width <= 0 for width in values):
        state.warnings.add(
            "odt-table-column-width-unsupported",
            "Mixed or nonpositive table-column widths cannot be represented.",
        )
        return None
    total = sum(values)
    if not math.isfinite(total) or total <= 0:
        state.warnings.add(
            "odt-table-column-width-unsupported",
            "Table-column widths cannot be normalized.",
        )
        return None
    return tuple(width / total for width in values)


def _table_row_properties(
    props: dict[str, str],
    warnings: WarningSink,
) -> RowProps | None:
    supported = {
        f"{_STYLE}|min-row-height",
        f"{_STYLE}|row-height",
        f"{_FO}|keep-together",
        f"{_STYLE}|keep-together",
        f"{_STYLE}|use-optimal-row-height",
    }
    if props.keys() - supported:
        warnings.add(
            "odt-table-row-format-unsupported",
            "Some ODT table-row properties are not represented by the model.",
        )

    keep_raw = _property(props, _FO, "keep-together") or _property(
        props, _STYLE, "keep-together"
    )
    cant_split: bool | None = None
    if keep_raw is not None:
        keep_val = keep_raw.lower()
        if keep_val == "always":
            cant_split = True
        elif keep_val == "auto":
            cant_split = False
        else:
            warnings.add(
                "odt-table-row-format-unsupported",
                "A table-row keep-together value could not be represented.",
            )

    minimum_text = _property(props, _STYLE, "min-row-height")
    exact_text = _property(props, _STYLE, "row-height")
    if minimum_text is not None and exact_text is not None:
        warnings.add(
            "odt-table-row-format-unsupported",
            "Rows with both minimum and exact heights cannot be represented exactly.",
        )
    height_text = exact_text if exact_text is not None else minimum_text
    row_height: RowHeight | None = None
    if height_text is not None:
        height = _length(height_text)
        if height is None or not math.isfinite(height) or height < 0:
            warnings.add(
                "odt-table-row-format-unsupported",
                "A table-row height could not be represented.",
            )
        else:
            row_height = RowHeight(
                height,
                "exact" if exact_text is not None else "atLeast",
            )
    if row_height is None and cant_split is None:
        return None
    return RowProps(height=row_height, cant_split=cant_split)


def _table_properties(
    props: dict[str, str],
    warnings: WarningSink,
) -> tuple[
    TablePreferredWidth | None,
    Literal["left", "center", "right"] | None,
    float | None,
]:
    supported = {
        f"{_STYLE}|width",
        f"{_STYLE}|rel-width",
        f"{_TABLE}|align",
        f"{_TABLE}|border-model",
        f"{_FO}|margin-left",
        f"{_FO}|margin-right",
        f"{_FO}|margin-top",
        f"{_FO}|margin-bottom",
        f"{_FO}|keep-with-next",
        f"{_FO}|break-before",
        f"{_FO}|break-after",
        f"{_FO}|background-color",
        f"{_STYLE}|writing-mode",
        f"{_STYLE}|page-number",
        f"{_STYLE}|may-break-between-rows",
    }
    border_model = _property(props, _TABLE, "border-model")
    bg_color = _property(props, _FO, "background-color")
    if (
        props.keys() - supported
        or (border_model is not None and border_model.lower() != "collapsing")
        or (bg_color is not None and bg_color.lower() not in {"transparent", "none"})
    ):
        warnings.add(
            "odt-table-format-unsupported",
            "Some ODT table properties are not represented by the model.",
        )

    width: TablePreferredWidth | None = None
    width_text = _property(props, _STYLE, "width") or _property(props, _STYLE, "rel-width")
    if width_text is not None:
        if width_text.endswith("%"):
            match = _NUMBER_RE.match(width_text[:-1])
            try:
                percentage = (
                    None
                    if match is None or match.group(2) != ""
                    else float(match.group(1))
                )
            except ValueError:
                percentage = None
            if (
                percentage is not None
                and math.isfinite(percentage)
                and percentage > 0
            ):
                width = TablePreferredWidth("pct", percentage)
        else:
            absolute_width = _length(width_text)
            if (
                absolute_width is not None
                and math.isfinite(absolute_width)
                and absolute_width > 0
            ):
                width = TablePreferredWidth("px", absolute_width)
        if width is None:
            warnings.add(
                "odt-table-format-unsupported",
                "An ODT table width could not be represented.",
            )

    align: Literal["left", "center", "right"] | None = None
    align_text = _property(props, _TABLE, "align")
    if align_text is not None:
        if align_text in {"left", "center", "right"}:
            align = cast(Literal["left", "center", "right"], align_text)
        elif align_text not in {"automatic", "margins"}:
            warnings.add(
                "odt-table-format-unsupported",
                "An ODT table alignment could not be represented.",
            )

    indent: float | None = None
    indent_text = _property(props, _FO, "margin-left")
    if indent_text is not None:
        parsed_indent = _length(indent_text)
        if parsed_indent is not None and math.isfinite(parsed_indent):
            indent = parsed_indent
        else:
            warnings.add(
                "odt-table-format-unsupported",
                "An ODT table indent could not be represented.",
            )

    writing_mode = _property(props, _STYLE, "writing-mode")
    if writing_mode not in (None, "lr-tb"):
        warnings.add(
            "odt-table-format-unsupported",
            "A non-default ODT table writing mode is not represented by the model.",
        )
    return width, align, indent


def _table(node: XmlNode, ns: dict[str, str], state: _ImportState) -> TableBlock:
    rows: list[TableRow] = []
    for row_node, in_header_group in _row_nodes(node, ns):
        cell_nodes = tuple(
            cell_node
            for cell_node in _elements(row_node.children)
            if _is(cell_node, _TABLE, "table-cell", ns)
            or _is(cell_node, _TABLE, "covered-table-cell", ns)
        )
        if not cell_nodes:
            continue
        row_repeat_text = _attr(row_node, _TABLE, "number-rows-repeated", ns)
        try:
            row_repeat = min(_MAX_REPEAT, max(1, int(row_repeat_text or "1")))
        except ValueError:
            row_repeat = 1
        if row_repeat_text is not None and row_repeat == _MAX_REPEAT:
            state.warnings.add(
                "odt-repeat-limit", "An excessive repeated table-row count was capped."
            )
        row_style_name = _attr(row_node, _TABLE, "style-name", ns)
        row_style = _resolved_style(row_style_name, "table-row", state)
        row_props = _table_row_properties(row_style.row, state.warnings)
        if in_header_group:
            if any(not (r.props and r.props.repeat_header) for r in rows):
                state.warnings.add(
                    "odt-table-row-format-unsupported",
                    "Non-leading table header rows are not repeated by the layout engine.",
                )
            else:
                row_props = replace(row_props or RowProps(), repeat_header=True)
        for _ in range(row_repeat):
            cells: list[TableCell] = []
            for cell_node in cell_nodes:
                if _is(cell_node, _TABLE, "covered-table-cell", ns):
                    continue
                repeat_text = _attr(cell_node, _TABLE, "number-columns-repeated", ns)
                try:
                    column_repeat = min(_MAX_REPEAT, max(1, int(repeat_text or "1")))
                except ValueError:
                    column_repeat = 1
                if repeat_text is not None and column_repeat == _MAX_REPEAT:
                    state.warnings.add(
                        "odt-repeat-limit",
                        "An excessive repeated table-cell count was capped.",
                    )
                col_span = _positive_span(
                    _int_attr(cell_node, _TABLE, "number-columns-spanned", ns)
                )
                row_span = _positive_span(
                    _int_attr(cell_node, _TABLE, "number-rows-spanned", ns)
                )
                style_name = _attr(cell_node, _TABLE, "style-name", ns)
                resolved_cell = _resolved_style(style_name, "table-cell", state)
                cell_style = resolved_cell.cell
                (
                    shading,
                    shading_cleared,
                    borders,
                    margin,
                    v_align,
                    text_direction,
                ) = _table_cell_properties(cell_style, state.warnings)
                prev_cell_text = state.cell_text_props
                state.cell_text_props = resolved_cell.text or None
                try:
                    for _ in range(column_repeat):
                        cell_blocks = _parse_blocks(cell_node.children, ns, state)
                        if not cell_blocks:
                            cell_blocks = (
                                _paragraph(XmlNode("text:p", {}, ()), ns, state),
                            )
                        cells.append(
                            TableCell(
                                id=state.next_id("cell"),
                                blocks=cell_blocks,
                                col_span=col_span,
                                row_span=row_span,
                                shading=shading,
                                shading_cleared=shading_cleared,
                                borders=borders,
                                margin=margin,
                                v_align=v_align,
                                text_direction=text_direction,
                            )
                        )
                finally:
                    state.cell_text_props = prev_cell_text
            # A row covered entirely by earlier vertical merges still occupies
            # a row in the model, even though it has no owning cells.
            rows.append(TableRow(tuple(cells), props=row_props))
    if not rows:
        state.warnings.add("odt-empty-table", "An empty ODT table was omitted.")
    table = TableBlock(id=state.next_id("table"), revision=0, rows=tuple(rows))
    grid = build_table_grid(table)
    fractions = _table_column_fractions(node, ns, state, grid.cols)
    style_name = _attr(node, _TABLE, "style-name", ns)
    table_style = _resolved_style(style_name, "table", state)
    if table_style.master_page_name:
        state.block_master_pages[table.id] = table_style.master_page_name
    preferred_width, align, indent = _table_properties(
        table_style.table,
        state.warnings,
    )
    return replace(
        table,
        col_fractions=fractions,
        preferred_width=preferred_width,
        align=align,
        indent_px=indent,
    )


def _positive_span(value: int | None) -> int | None:
    """Return an explicit merge span only when it covers more than one slot."""
    return value if value is not None and value > 1 else None


def _table_cell_properties(
    props: dict[str, str],
    warnings: WarningSink,
) -> tuple[
    str | None,
    bool | None,
    CellBorders | None,
    CellMargin | None,
    Literal["top", "center", "bottom"] | None,
    Literal["lrTb", "tbRl"] | None,
]:
    supported_properties = {
        f"{_FO}|background-color",
        f"{_FO}|border",
        *(f"{_FO}|border-{edge}" for edge in ("top", "right", "bottom", "left")),
        f"{_FO}|padding",
        *(f"{_FO}|padding-{edge}" for edge in ("top", "right", "bottom", "left")),
        f"{_FO}|wrap-option",
        f"{_STYLE}|vertical-align",
        f"{_STYLE}|writing-mode",
    }
    if props.keys() - supported_properties:
        warnings.add(
            "odt-table-cell-format-unsupported",
            "Some ODT table-cell properties are not represented by the model.",
        )

    shading_value = _property(props, _FO, "background-color")
    shading = None
    shading_cleared = None
    if shading_value is not None:
        if shading_value.lower() in {"transparent", "none"}:
            shading_cleared = True
        else:
            shading = shading_value

    edges = ("top", "right", "bottom", "left")
    shorthand_border = _property(props, _FO, "border")
    edge_values = {
        edge: _property(props, _FO, f"border-{edge}") or shorthand_border
        for edge in edges
    }
    borders = None
    if shorthand_border is not None or any(
        _property(props, _FO, f"border-{edge}") is not None for edge in edges
    ):
        parsed = {
            edge: _parse_odf_border(value, warnings)
            for edge, value in edge_values.items()
        }
        borders = CellBorders(**parsed)

    padding_text = _property(props, _FO, "padding")
    padding = _length(padding_text)
    if padding_text is not None and padding is None:
        warnings.add(
            "odt-table-cell-format-unsupported",
            "A table-cell padding value could not be represented.",
        )
    side_padding_text = {
        edge: _property(props, _FO, f"padding-{edge}") for edge in edges
    }
    side_padding = {
        edge: _length(value) for edge, value in side_padding_text.items()
    }
    for edge, value in side_padding.items():
        if side_padding_text[edge] is not None and value is None:
            warnings.add(
                "odt-table-cell-format-unsupported",
                "A table-cell padding value could not be represented.",
            )
    if padding is not None:
        margins = {
            edge: padding if side_padding[edge] is None else side_padding[edge]
            for edge in edges
        }
        margin = CellMargin(**cast(dict[str, float], margins))
    elif all(value is not None for value in side_padding.values()):
        margin = CellMargin(**cast(dict[str, float], side_padding))
    else:
        if any(value is not None for value in side_padding_text.values()):
            margin = None
            warnings.add(
                "odt-table-cell-format-unsupported",
                "Partial table-cell padding cannot be represented without "
                "inventing values for the unspecified edges.",
            )
        else:
            # ODF table cells default to 0 padding when fo:padding is omitted,
            # unlike OOXML's 5.4 pt default horizontal cell margin.
            margin = CellMargin(0.0, 0.0, 0.0, 0.0)

    vertical = _property(props, _STYLE, "vertical-align")
    v_align = {
        "top": "top",
        "middle": "center",
        "bottom": "bottom",
    }.get(vertical or "")
    if vertical is not None and v_align is None:
        warnings.add(
            "odt-table-cell-format-unsupported",
            "A table-cell vertical alignment value is unsupported.",
        )

    writing_mode = _property(props, _STYLE, "writing-mode")
    text_direction: Literal["lrTb", "tbRl"] | None
    if writing_mode == "lr-tb":
        text_direction = "lrTb"
    elif writing_mode == "tb-rl":
        text_direction = "tbRl"
    else:
        text_direction = None
        if writing_mode is not None:
            warnings.add(
                "odt-table-cell-format-unsupported",
                "This ODT table-cell writing mode is not represented by the model.",
            )
    return (
        shading,
        shading_cleared,
        borders,
        margin,
        cast(Literal["top", "center", "bottom"] | None, v_align),
        text_direction,
    )
