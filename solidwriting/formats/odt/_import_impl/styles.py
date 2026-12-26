# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Parse ODF styles and transform them into document model styling."""

from __future__ import annotations

import math
import re
from dataclasses import replace
from typing import Literal, cast

from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx.types import WarningSink
from solidwriting.formats.odt._import_impl.state import (
    _NUMBER_RE,
    _ImportState,
    _Style,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _attr,
    _descendants,
    _elements,
    _find_child,
    _is,
)
from solidwriting.formats.odt._namespaces import _FO, _OFFICE, _STYLE, _SVG, _TEXT
from solidwriting.model.document import (
    CellBorder,
    CharStyle,
    ParaBorders,
    ParaStyle,
    TabAlign,
    TabLeader,
    TabStop,
)
from solidwriting.model.lists import ListDefinition, ListLevel, ListNumberFormat


def _parse_tab_stops(
    para_node: XmlNode | None, ns: dict[str, str]
) -> tuple[TabStop, ...] | None:
    """Parse ``<style:tab-stops>/<style:tab-stop>`` children of paragraph-properties."""
    if para_node is None:
        return None
    tab_stops_node = _find_child(para_node, _STYLE, "tab-stops", ns)
    if tab_stops_node is None:
        return None
    align_map: dict[str, TabAlign] = {
        "left": "left",
        "center": "center",
        "right": "right",
        "char": "decimal",
    }
    leader_map: dict[str, TabLeader] = {
        "dotted": "dot",
        "dash": "dash",
        "solid": "underscore",
        "dot-dash": "dot",
        "dot-dot-dash": "dot",
        "long-dash": "dash",
    }
    out: list[TabStop] = []
    for child in _elements(tab_stops_node.children):
        if not _is(child, _STYLE, "tab-stop", ns):
            continue
        pos = _length(_attr(child, _STYLE, "position", ns))
        if pos is None or not math.isfinite(pos) or pos < 0:
            continue
        raw_type = (_attr(child, _STYLE, "type", ns) or "left").lower()
        tab_align = align_map.get(raw_type)
        raw_leader_style = (_attr(child, _STYLE, "leader-style", ns) or "").lower()
        raw_leader_text = _attr(child, _STYLE, "leader-text", ns) or ""
        leader: TabLeader | None = leader_map.get(raw_leader_style)
        if leader is None and raw_leader_text:
            if "." in raw_leader_text:
                leader = "dot"
            elif "_" in raw_leader_text:
                leader = "underscore"
            elif "-" in raw_leader_text:
                leader = "dash"
        out.append(TabStop(pos_px=pos, align=tab_align, leader=leader))
    return tuple(out) if out else None


def _collect_styles(
    root: XmlNode,
    ns: dict[str, str],
    styles: dict[tuple[str, str], _Style],
    defaults: dict[str, _Style],
) -> None:
    for node in _descendants(root, _STYLE, "style", ns):
        family = _attr(node, _STYLE, "family", ns)
        name = _attr(node, _STYLE, "name", ns)
        if family is None or name is None:
            continue
        text_node = _find_child(node, _STYLE, "text-properties", ns)
        para_node = _find_child(node, _STYLE, "paragraph-properties", ns)
        cell_node = _find_child(node, _STYLE, "table-cell-properties", ns)
        graphic_node = _find_child(node, _STYLE, "graphic-properties", ns)
        row_node = _find_child(node, _STYLE, "table-row-properties", ns)
        column_node = _find_child(node, _STYLE, "table-column-properties", ns)
        table_node = _find_child(node, _STYLE, "table-properties", ns)
        section_node = _find_child(node, _STYLE, "section-properties", ns)
        sec_cols: tuple[int, float] | None = None
        if section_node is not None:
            cols_node = _find_child(section_node, _STYLE, "columns", ns)
            if cols_node is not None:
                raw_count = _attr(cols_node, _FO, "column-count", ns)
                try:
                    col_count = int(raw_count) if raw_count else 0
                except ValueError:
                    col_count = 0
                if col_count >= 1:
                    raw_gap = _length(_attr(cols_node, _FO, "column-gap", ns))
                    sec_cols = (col_count, 36.0 if raw_gap is None else max(0.0, raw_gap))
        styles[(family, name)] = _Style(
            family=family,
            parent=_attr(node, _STYLE, "parent-style-name", ns),
            text={} if text_node is None else _normalise_properties(text_node, ns),
            paragraph=(
                {} if para_node is None else _normalise_properties(para_node, ns)
            ),
            cell={} if cell_node is None else _normalise_properties(cell_node, ns),
            graphic=(
                {} if graphic_node is None else _normalise_properties(graphic_node, ns)
            ),
            row={} if row_node is None else _normalise_properties(row_node, ns),
            column=(
                {}
                if column_node is None
                else _normalise_properties(column_node, ns)
            ),
            table={} if table_node is None else _normalise_properties(table_node, ns),
            master_page_name=_attr(node, _STYLE, "master-page-name", ns) or None,
            section_columns=sec_cols,
            tab_stops=_parse_tab_stops(para_node, ns),
        )
    for node in _descendants(root, _STYLE, "default-style", ns):
        family = _attr(node, _STYLE, "family", ns)
        if family is None:
            continue
        text_node = _find_child(node, _STYLE, "text-properties", ns)
        para_node = _find_child(node, _STYLE, "paragraph-properties", ns)
        cell_node = _find_child(node, _STYLE, "table-cell-properties", ns)
        graphic_node = _find_child(node, _STYLE, "graphic-properties", ns)
        row_node = _find_child(node, _STYLE, "table-row-properties", ns)
        column_node = _find_child(node, _STYLE, "table-column-properties", ns)
        table_node = _find_child(node, _STYLE, "table-properties", ns)
        defaults[family] = _Style(
            family=family,
            parent=None,
            text={} if text_node is None else _normalise_properties(text_node, ns),
            paragraph=(
                {} if para_node is None else _normalise_properties(para_node, ns)
            ),
            cell={} if cell_node is None else _normalise_properties(cell_node, ns),
            graphic=(
                {} if graphic_node is None else _normalise_properties(graphic_node, ns)
            ),
            row={} if row_node is None else _normalise_properties(row_node, ns),
            column=(
                {}
                if column_node is None
                else _normalise_properties(column_node, ns)
            ),
            table={} if table_node is None else _normalise_properties(table_node, ns),
            master_page_name=_attr(node, _STYLE, "master-page-name", ns) or None,
            tab_stops=_parse_tab_stops(para_node, ns),
        )


def _collect_list_styles(
    root: XmlNode,
    ns: dict[str, str],
    list_styles: dict[str, ListDefinition | None],
) -> None:
    """Collect multi-level ODF list-style definitions by their part-local name."""
    number_formats: dict[str, ListNumberFormat] = {
        "1": "decimal",
        "a": "lowerLetter",
        "A": "upperLetter",
        "i": "lowerRoman",
        "I": "upperRoman",
    }
    for node in _descendants(root, _TEXT, "list-style", ns):
        name = _attr(node, _STYLE, "name", ns)
        if name is None:
            continue
        by_level: dict[int, ListLevel] = {}
        for child in _elements(node.children):
            is_bullet = _is(child, _TEXT, "list-level-style-bullet", ns)
            is_number = _is(child, _TEXT, "list-level-style-number", ns)
            is_image = _is(child, _TEXT, "list-level-style-image", ns)
            if not (is_bullet or is_number or is_image):
                continue
            raw_lvl = _attr(child, _TEXT, "level", ns)
            try:
                lvl = int(raw_lvl or "1")
            except ValueError:
                continue
            if not 1 <= lvl <= 9:
                continue
            if is_bullet or is_image:
                list_format: ListNumberFormat = "bullet"
                bullet_char: str | None = (
                    (_attr(child, _TEXT, "bullet-char", ns) or "•") if is_bullet else "•"
                )
                text = ""
                start = 1
            else:
                format_value = _attr(child, _STYLE, "num-format", ns)
                if format_value in (None, ""):
                    list_format = "bullet"
                    bullet_char = ""
                    text = ""
                    start = 1
                elif format_value in number_formats:
                    list_format = number_formats[format_value]
                    bullet_char = None
                    prefix = _attr(child, _STYLE, "num-prefix", ns) or ""
                    suffix = _attr(child, _STYLE, "num-suffix", ns) or ""
                    text = f"{prefix}%{lvl}{suffix}"
                    try:
                        start = max(
                            1, int(_attr(child, _TEXT, "start-value", ns) or "1")
                        )
                    except ValueError:
                        start = 1
                else:
                    list_format = "decimal"
                    bullet_char = None
                    text = f"%{lvl}."
                    start = 1

            properties = _find_child(child, _STYLE, "list-level-properties", ns)
            space_before = (
                None
                if properties is None
                else _length(_attr(properties, _TEXT, "space-before", ns))
            )
            min_label_width = (
                None
                if properties is None
                else _length(_attr(properties, _TEXT, "min-label-width", ns))
            )
            # ODF 1.2/1.3 label-alignment mode stores hanging indent & tab stop
            # inside <style:list-level-label-alignment>.
            label_align = (
                None
                if properties is None
                else _find_child(properties, _STYLE, "list-level-label-alignment", ns)
            )
            default_indent = 24.0 * lvl
            default_hanging = 18.0 if list_format == "bullet" else 22.0
            if label_align is not None:
                la_margin = _length(_attr(label_align, _FO, "margin-left", ns))
                la_indent = _length(_attr(label_align, _FO, "text-indent", ns))
                la_tab = _length(_attr(label_align, _TEXT, "list-tab-stop-position", ns))
                if la_margin is not None and math.isfinite(la_margin):
                    indent_left = max(0.0, la_margin)
                elif la_tab is not None and math.isfinite(la_tab):
                    indent_left = max(0.0, la_tab)
                else:
                    indent_left = default_indent
                if la_indent is not None and math.isfinite(la_indent) and la_indent < 0:
                    hanging = -la_indent
                else:
                    hanging = default_hanging if min_label_width is None else min_label_width
            else:
                indent_left = default_indent if space_before is None else space_before
                hanging = default_hanging if min_label_width is None else min_label_width
            by_level[lvl] = ListLevel(
                format=list_format,
                text=text,
                indent_left_px=indent_left,
                hanging_px=hanging,
                start=start,
                bullet_char=bullet_char,
            )

        if not by_level:
            list_styles[name] = None
            continue
        max_lvl = max(by_level)
        fallback = by_level.get(1) or next(iter(by_level.values()))
        levels_tuple = tuple(
            by_level.get(i, replace(fallback, indent_left_px=24.0 * i))
            for i in range(1, max_lvl + 1)
        )
        list_styles[name] = ListDefinition(id=name, levels=levels_tuple)


def _normalise_properties(node: XmlNode, ns: dict[str, str]) -> dict[str, str]:
    properties: dict[str, str] = {}
    for name, value in node.attributes.items():
        prefix, sep, local = name.partition(":")
        namespace = ns.get(prefix if sep else "")
        if namespace is not None:
            properties[f"{namespace}|{local if sep else prefix}"] = value
    return properties


def _property(
    attrs: dict[str, str], namespace: str, local: str
) -> str | None:
    return attrs.get(f"{namespace}|{local}")


_FONT_NAME_KEY = f"{_STYLE}|font-name"
_FONT_FAMILY_KEY = f"{_FO}|font-family"


def _resolved_style(
    name: str | None,
    family: str,
    state: _ImportState,
) -> _Style:
    base = state.defaults.get(family, _Style(family, None, {}, {}))
    if name is None:
        return base
    style = state.styles.get((family, name))
    if style is None:
        return base
    parent = _resolved_style(style.parent, family, state) if style.parent else base
    merged_text = {**parent.text, **style.text}
    child_has_font_name = _FONT_NAME_KEY in style.text
    child_has_font_family = _FONT_FAMILY_KEY in style.text
    if child_has_font_name and not child_has_font_family:
        merged_text.pop(_FONT_FAMILY_KEY, None)
    elif child_has_font_family and not child_has_font_name:
        merged_text.pop(_FONT_NAME_KEY, None)
    return _Style(
        family,
        style.parent,
        merged_text,
        {**parent.paragraph, **style.paragraph},
        {**parent.cell, **style.cell},
        {**parent.graphic, **style.graphic},
        {**parent.row, **style.row},
        {**parent.column, **style.column},
        {**parent.table, **style.table},
        style.master_page_name or parent.master_page_name,
        style.section_columns or parent.section_columns,
        style.tab_stops if style.tab_stops is not None else parent.tab_stops,
    )


def _length(value: str | None) -> float | None:
    if value is None:
        return None
    match = _NUMBER_RE.match(value)
    if match is None:
        return None
    amount = float(match.group(1))
    unit = match.group(2).lower()
    scale = {
        "": 1.0,
        "px": 1.0,
        "pt": 96.0 / 72.0,
        "pc": 16.0,
        "in": 96.0,
        "cm": 96.0 / 2.54,
        "mm": 96.0 / 25.4,
    }.get(unit)
    if scale is None:
        return None
    return amount * scale


def _font_size(value: str | None, fallback: float) -> float:
    if value is None:
        return fallback
    if value.endswith("%"):
        try:
            return fallback * float(value[:-1]) / 100.0
        except ValueError:
            return fallback
    parsed = _length(value)
    return fallback if parsed is None else parsed


def _collect_font_faces(
    root: XmlNode,
    ns: dict[str, str],
    font_faces: dict[str, str],
) -> None:
    """Collect office:font-face-decls style:name to svg:font-family mappings."""
    for decls in _descendants(root, _OFFICE, "font-face-decls", ns):
        for face in _elements(decls.children):
            if not _is(face, _STYLE, "font-face", ns):
                continue
            name = _attr(face, _STYLE, "name", ns)
            family = _clean_font_family(_attr(face, _SVG, "font-family", ns))
            if name and family:
                font_faces[name] = family


def _clean_font_family(value: str | None) -> str | None:
    """Normalize an ODF font-name or fo:font-family attribute value."""
    if value is None:
        return None
    parts = [part.strip().strip("'\"") for part in value.split(",")]
    cleaned = ", ".join(part for part in parts if part)
    return cleaned or None


def _char_style(
    base: CharStyle,
    props: dict[str, str],
    *,
    font_faces: dict[str, str] | None = None,
    link: str | None = None,
) -> CharStyle:
    raw_font_name = _property(props, _STYLE, "font-name")
    if raw_font_name:
        resolved_name = (
            font_faces.get(raw_font_name, raw_font_name)
            if font_faces is not None
            else raw_font_name
        )
        family = _clean_font_family(resolved_name)
    else:
        family = _clean_font_family(_property(props, _FO, "font-family"))
    size = _property(props, _FO, "font-size")
    weight = _property(props, _FO, "font-weight")
    italic = _property(props, _FO, "font-style")
    color = _property(props, _FO, "color")
    underline = _property(props, _STYLE, "text-underline-style")
    underline_color = _property(props, _STYLE, "text-underline-color")
    strike = _property(props, _STYLE, "text-line-through-style")
    highlight = _property(props, _FO, "background-color")
    return replace(
        base,
        font_family=base.font_family if family is None else family,
        font_size_px=_font_size(size, base.font_size_px),
        bold=base.bold if weight is None else weight.lower() in {"bold", "700", "800", "900"},
        italic=base.italic if italic is None else italic.lower() == "italic",
        underline=base.underline if underline is None else underline.lower() != "none",
        underline_color=(
            base.underline_color
            if underline_color is None or underline_color == "font-color"
            else underline_color
        ),
        strikethrough=base.strikethrough if strike is None else strike.lower() != "none",
        color=base.color if color is None else color,
        highlight_color=(
            base.highlight_color
            if highlight is None or highlight == "transparent"
            else highlight
        ),
        link=link if link is not None else base.link,
    )


def _para_style(
    props: dict[str, str],
    outline_level: int | None,
    warnings: WarningSink,
    *,
    tab_stops: tuple[TabStop, ...] | None = None,
) -> ParaStyle:
    alignment = _property(props, _FO, "text-align")
    align_value = {
        "start": "left",
        "end": "right",
    }.get(alignment or "", alignment or "left")
    if align_value in {"left", "center", "right", "justify"}:
        align = cast(Literal["left", "center", "right", "justify"], align_value)
    else:
        align = "left"
    line = _property(props, _FO, "line-height")
    line_height = 1.0
    line_height_px = None
    line_rule: Literal["exact", "atLeast"] | None = None
    if line is not None:
        if line.endswith("%"):
            try:
                line_height = float(line[:-1]) / 100.0
            except ValueError:
                pass
        else:
            line_height_px = _length(line)
            line_rule = "exact" if line_height_px is not None else None
    def measure(local: str) -> float:
        value = _length(_property(props, _FO, local))
        return 0.0 if value is None else value

    break_before = _property(props, _FO, "break-before")
    page_break_before = None
    column_break_before = None
    if break_before is not None:
        break_value = break_before.lower()
        if break_value == "page":
            page_break_before = True
        elif break_value == "column":
            column_break_before = True
        elif break_value == "auto":
            page_break_before = False
            column_break_before = False
        else:
            warnings.add(
                "odt-paragraph-break-unsupported",
                "This ODT break-before value is not represented by the model.",
            )

    keep_together = _property(props, _FO, "keep-together")
    keep_lines_together = None
    if keep_together is not None:
        keep_value = keep_together.lower()
        if keep_value == "always":
            keep_lines_together = True
        elif keep_value == "auto":
            keep_lines_together = False
        else:
            warnings.add(
                "odt-paragraph-keep-unsupported",
                "This ODT keep-together value is not represented by the model.",
            )

    shading_value = _property(props, _FO, "background-color")
    shading = None
    shading_cleared = None
    if shading_value is not None:
        if shading_value.lower() in {"transparent", "none"}:
            shading_cleared = True
        else:
            shading = shading_value

    shorthand_border = _property(props, _FO, "border")
    border_properties = {
        edge: _property(props, _FO, f"border-{edge}")
        for edge in ("top", "right", "bottom", "left")
    }
    borders = None
    borders_cleared = None
    if shorthand_border is not None or any(
        value is not None for value in border_properties.values()
    ):
        if (
            shorthand_border is not None
            and shorthand_border.lower() in {"none", "hidden"}
            and not any(value is not None for value in border_properties.values())
        ):
            borders_cleared = True
        else:
            parsed_borders = {
                edge: _parse_odf_border(
                    shorthand_border if value is None else value,
                    warnings,
                    warning_code="odt-paragraph-border-unsupported",
                )
                for edge, value in border_properties.items()
            }
            borders = ParaBorders(**parsed_borders)

    return ParaStyle(
        align=align,
        line_height=line_height,
        space_before_px=measure("margin-top"),
        space_after_px=measure("margin-bottom"),
        indent_first_line_px=measure("text-indent"),
        indent_left_px=measure("margin-left"),
        indent_right_px=measure("margin-right"),
        line_rule=line_rule,
        line_height_px=line_height_px,
        outline_level=outline_level,
        page_break_before=page_break_before,
        column_break_before=column_break_before,
        keep_lines_together=keep_lines_together,
        shading=shading,
        shading_cleared=shading_cleared,
        borders=borders,
        borders_cleared=borders_cleared,
        keep_with_next=(
            _property(props, _FO, "keep-with-next") == "always"
            if _property(props, _FO, "keep-with-next") is not None
            else None
        ),
        tab_stops=tab_stops,
        # In ODF/ODF, proportional fo:line-height (>100%) adds
        # extra leading below the glyphs rather than splitting it above/below.
        text_alignment=("top" if line_rule is None and line_height > 1.0 else None),
    )


def _parse_odf_border(
    value: str | None,
    warnings: WarningSink,
    *,
    warning_code: str = "odt-table-cell-format-unsupported",
) -> CellBorder | None:
    if value is None or value.lower() in {"none", "hidden"}:
        return None
    styles = {
        "solid": "single",
        "double": "double",
        "dashed": "dashed",
        "dotted": "dotted",
    }
    tokens = value.split()
    width_token = next(
        (token for token in tokens if _length(token) is not None), None
    )
    color = next(
        (
            token
            for token in tokens
            if re.fullmatch(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?", token)
        ),
        None,
    )
    style_tokens = [
        token for token in tokens if token != width_token and token != color
    ]
    if (
        color is None
        or width_token is None
        or len(style_tokens) > 1
        or (style_tokens and style_tokens[0].lower() not in styles)
    ):
        warnings.add(
            warning_code,
            "A table-cell border value could not be represented.",
        )
        return None
    width = _length(width_token)
    assert width is not None
    style = styles[style_tokens[0].lower()] if style_tokens else "single"
    return CellBorder(
        color=color,
        width_px=width,
        style=cast(Literal["single", "double", "dashed", "dotted"], style),
    )


def _text_frame_insets(
    graphic: dict[str, str],
) -> tuple[tuple[float | None, float | None, float | None, float | None] | None, bool]:
    """Resolve padding in left, top, right, bottom order."""
    shorthand = graphic.get(f"{_FO}|padding")
    values: list[float | None] = [None, None, None, None]
    invalid = False

    def parse(value: str) -> float | None:
        length = _length(value)
        return length if length is not None and math.isfinite(length) and length >= 0 else None

    if shorthand is not None:
        parts = shorthand.split()
        parsed = [parse(part) for part in parts]
        if not 1 <= len(parsed) <= 4 or any(value is None for value in parsed):
            invalid = True
        else:
            if len(parsed) == 1:
                top = right = bottom = left = parsed[0]
            elif len(parsed) == 2:
                top = bottom = parsed[0]
                right = left = parsed[1]
            elif len(parsed) == 3:
                top, right, bottom = parsed
                left = right
            else:
                top, right, bottom, left = parsed
            values = [left, top, right, bottom]
    for index, side in enumerate(("left", "top", "right", "bottom")):
        value = graphic.get(f"{_FO}|padding-{side}")
        if value is not None:
            parsed_side = parse(value)
            if parsed_side is None:
                invalid = True
            else:
                values[index] = parsed_side
    if all(value is None for value in values):
        return None, invalid
    return (values[0], values[1], values[2], values[3]), invalid


def _text_frame_graphic(
    name: str | None, state: _ImportState,
) -> tuple[dict[str, str], bool]:
    """Resolve inherited text-frame padding without changing other graphic styles."""
    graphic = dict(_resolved_style(name, "graphic", state).graphic)
    sides = ("left", "top", "right", "bottom")
    for key in ("padding", *(f"padding-{side}" for side in sides)):
        graphic.pop(f"{_FO}|{key}", None)

    def layers(style_name: str | None) -> list[dict[str, str]]:
        if style_name is None:
            return [state.defaults.get("graphic", _Style("graphic", None, {}, {})).graphic]
        style = state.styles.get(("graphic", style_name))
        if style is None:
            return layers(None)
        return [*layers(style.parent), style.graphic]

    values: list[float | None] = [None, None, None, None]
    invalid = False
    for layer in layers(name):
        insets, layer_invalid = _text_frame_insets(layer)
        invalid |= layer_invalid
        if insets is not None:
            for index, value in enumerate(insets):
                if value is not None:
                    values[index] = value
    for side, value in zip(sides, values, strict=True):
        if value is not None:
            decimal = f"{value:.340f}".rstrip("0").rstrip(".")
            graphic[f"{_FO}|padding-{side}"] = f"{decimal or '0'}px"
    return graphic, invalid


def _symmetric_text_frame_padding(
    graphic: dict[str, str],
) -> tuple[float, float] | None:
    insets, invalid = _text_frame_insets(graphic)
    if insets is None or invalid:
        return None
    left, _, right, _ = insets
    if (
        left is None
        or right is None
        or not math.isfinite(left)
        or not math.isfinite(right)
        or left <= 0
        or right <= 0
        or not math.isclose(left, right, abs_tol=0.01)
    ):
        return None
    return left, right
