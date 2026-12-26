# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Automatic style bookkeeping for OpenDocument Text export."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from math import gcd, isfinite
from typing import Literal
from xml.etree import ElementTree as ET

from solidwriting.formats.export_types import ImageBytes
from solidwriting.formats.odt._export_impl.common import (
    _TEXT_FRAME_BASE_STYLE,
    _character_properties,
    _odf_border,
    _points,
    _q,
)
from solidwriting.formats.odt._namespaces import (
    _DRAW,
    _FO,
    _OFFICE,
    _STYLE,
    _SVG,
    _TABLE,
    _TEXT,
)
from solidwriting.model.document import (
    CharStyle,
    CommentDef,
    Document,
    ImageAnchor,
    NoteBlock,
    ParaStyle,
    RowHeight,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    TableBlock,
    TableCell,
)
from solidwriting.model.lists import ListDefinition


class _StyleBook:
    def __init__(
        self,
        automatic_styles: ET.Element,
        list_definitions: dict[str, ListDefinition] | None,
    ) -> None:
        self.automatic_styles = automatic_styles
        self.list_definitions = {} if list_definitions is None else list_definitions
        self.paragraphs: dict[tuple[object, ...], str] = {}
        self.characters: dict[tuple[object, ...], str] = {}
        self.list_styles: dict[str, str] = {}
        self.cell_styles: dict[tuple[object, ...], str] = {}
        self.graphic_styles: dict[tuple[object, ...], str] = {}
        self.custom_shape_styles: dict[tuple[object, ...], str] = {}
        self.text_frame_styles: dict[
            tuple[
                bool,
                bool,
                ShapeFillNone | ShapeFillSolid,
                ShapeStrokeNone | ShapeStrokeSolid,
                tuple[float | None, float | None, float | None, float | None] | None,
            ],
            str,
        ] = {}
        self.character_image_styles: dict[tuple[bool, str], str] = {}
        self.table_column_styles: dict[int, str] = {}
        self.table_column_absolute_styles: dict[str, str] = {}
        self.table_row_styles: dict[tuple[float, str], str] = {}
        self.table_styles: dict[tuple[object, ...], str] = {}
        self.section_styles: dict[tuple[int, float], str] = {}
        self.font_families: set[str] = set()
        self._next_paragraph = 1
        self._next_character = 1
        self._next_list_style = 1
        self._next_cell_style = 1
        self._next_graphic_style = 1
        self._next_table_column_style = 1
        self._next_table_row_style = 1
        self._next_table_style = 1
        self._next_section_style = 1
        self._next_math_object = 1

    def section_style(self, column_count: int, column_gap_px: float) -> str:
        key = (column_count, round(column_gap_px, 2))
        found = self.section_styles.get(key)
        if found is not None:
            return found
        name = f"Sect{self._next_section_style}"
        self._next_section_style += 1
        self.section_styles[key] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {_q(_STYLE, "name"): name, _q(_STYLE, "family"): "section"},
        )
        props = ET.SubElement(definition, _q(_STYLE, "section-properties"))
        ET.SubElement(
            props,
            _q(_STYLE, "columns"),
            {
                _q(_FO, "column-count"): str(column_count),
                _q(_FO, "column-gap"): _points(max(0.0, column_gap_px)),
            },
        )
        return name

    def next_math_object_name(self) -> str:
        name = f"Object {self._next_math_object}"
        self._next_math_object += 1
        return name

    def font_face_declarations(self) -> ET.Element | None:
        families = sorted(family for family in self.font_families if family)
        if not families:
            return None
        declarations = ET.Element(_q(_OFFICE, "font-face-decls"))
        for family in families:
            ET.SubElement(
                declarations,
                _q(_STYLE, "font-face"),
                {
                    _q(_STYLE, "name"): family,
                    _q(_SVG, "font-family"): family,
                },
            )
        return declarations

    def table_style(
        self,
        table: TableBlock,
        *,
        master_page_name: str | None = None,
    ) -> str | None:
        mode = table.width_mode or "fixed"
        width = table.preferred_width if mode == "fixed" else None
        align = table.align if table.align in ("left", "center") else None
        indent = table.indent_px if table.indent_px not in (None, 0) else None
        if (
            width is None
            and align is None
            and indent is None
            and master_page_name is None
        ):
            return None
        key = (
            None if width is None else width.type,
            None if width is None else width.value,
            align,
            indent,
            master_page_name,
        )
        found = self.table_styles.get(key)
        if found is not None:
            return found
        name = f"T{self._next_table_style}"
        self._next_table_style += 1
        self.table_styles[key] = name
        definition_attrs = {
            _q(_STYLE, "name"): name,
            _q(_STYLE, "family"): "table",
        }
        if master_page_name is not None:
            definition_attrs[_q(_STYLE, "master-page-name")] = master_page_name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            definition_attrs,
        )
        properties: dict[str, str] = {}
        if width is not None and isfinite(width.value) and width.value > 0:
            if width.type == "px":
                properties[_q(_STYLE, "width")] = _points(width.value)
            elif width.type == "pct":
                properties[_q(_STYLE, "width")] = f"{width.value:.8f}%"
        if align is not None:
            properties[_q(_TABLE, "align")] = align
        if indent is not None and isfinite(indent):
            properties[_q(_FO, "margin-left")] = _points(indent)
        if properties:
            ET.SubElement(
                definition,
                _q(_STYLE, "table-properties"),
                properties,
            )
        return name

    def table_column_style(self, relative_width: int) -> str:
        found = self.table_column_styles.get(relative_width)
        if found is not None:
            return found
        name = f"TC{self._next_table_column_style}"
        self._next_table_column_style += 1
        self.table_column_styles[relative_width] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {_q(_STYLE, "name"): name, _q(_STYLE, "family"): "table-column"},
        )
        ET.SubElement(
            definition,
            _q(_STYLE, "table-column-properties"),
            {_q(_STYLE, "rel-column-width"): f"{relative_width}*"},
        )
        return name

    def table_column_absolute_style(self, width_px: float) -> str:
        width = _points(width_px)
        found = self.table_column_absolute_styles.get(width)
        if found is not None:
            return found
        name = f"TC{self._next_table_column_style}"
        self._next_table_column_style += 1
        self.table_column_absolute_styles[width] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {_q(_STYLE, "name"): name, _q(_STYLE, "family"): "table-column"},
        )
        ET.SubElement(
            definition,
            _q(_STYLE, "table-column-properties"),
            {_q(_STYLE, "column-width"): width},
        )
        return name

    def table_column_specs(
        self,
        fractions: tuple[float, ...] | None,
        column_count: int,
        *,
        table_width_px: float | None = None,
    ) -> tuple[tuple[str, int], ...]:
        if column_count <= 0:
            return ()
        valid_fractions = (
            fractions is not None
            and len(fractions) == column_count
            and not any(
                not isfinite(fraction) or fraction <= 0 for fraction in fractions
            )
        )
        if not valid_fractions:
            weights = (1,) * column_count
        else:
            assert fractions is not None
            scaled = tuple(
                max(1, round(fraction * 1_000_000)) for fraction in fractions
            )
            divisor = gcd(*scaled)
            weights = tuple(weight // divisor for weight in scaled)

        specs: list[tuple[str, int]] = []
        if (
            valid_fractions
            and fractions is not None
            and table_width_px is not None
            and isfinite(table_width_px)
            and table_width_px > 0
        ):
            fraction_total = sum(fractions)
            widths = [
                table_width_px * fraction / fraction_total for fraction in fractions
            ]
            widths[-1] = table_width_px - sum(widths[:-1])
            column_styles = (
                self.table_column_absolute_style(width) for width in widths
            )
        else:
            column_styles = (
                self.table_column_style(weight) for weight in weights
            )
        for name in column_styles:
            if specs and specs[-1][0] == name:
                previous_name, repeat = specs[-1]
                specs[-1] = (previous_name, repeat + 1)
            else:
                specs.append((name, 1))
        return tuple(specs)

    def table_row_style(self, height: RowHeight) -> str:
        key = (height.value, height.rule)
        found = self.table_row_styles.get(key)
        if found is not None:
            return found
        name = f"TR{self._next_table_row_style}"
        self._next_table_row_style += 1
        self.table_row_styles[key] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {_q(_STYLE, "name"): name, _q(_STYLE, "family"): "table-row"},
        )
        property_name = (
            "row-height" if height.rule == "exact" else "min-row-height"
        )
        ET.SubElement(
            definition,
            _q(_STYLE, "table-row-properties"),
            {_q(_STYLE, property_name): _points(height.value)},
        )
        return name

    def page_image_style(
        self, behind: bool, *, wrap_square: bool = False
    ) -> str:
        key: tuple[object, ...] = ("page", behind, wrap_square)
        found = self.graphic_styles.get(key)
        if found is not None:
            return found
        name = f"G{self._next_graphic_style}"
        self._next_graphic_style += 1
        self.graphic_styles[key] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {
                _q(_STYLE, "name"): name,
                _q(_STYLE, "family"): "graphic",
            },
        )
        ET.SubElement(
            definition,
            _q(_STYLE, "graphic-properties"),
            {
                _q(_STYLE, "horizontal-pos"): "from-left",
                _q(_STYLE, "horizontal-rel"): "page",
                _q(_STYLE, "vertical-pos"): "from-top",
                _q(_STYLE, "vertical-rel"): "page",
                _q(_STYLE, "wrap"): "parallel" if wrap_square else "run-through",
                _q(_STYLE, "run-through"): (
                    "background" if behind else "foreground"
                ),
            },
        )
        return name

    def paragraph_image_style(
        self, anchor: ImageAnchor, *, wrap_square: bool = False
    ) -> str:
        h_rel = "paragraph" if anchor.rel_from_h == "column" else "page"
        v_rel = anchor.rel_from_v
        key: tuple[object, ...] = ("para", anchor.behind, h_rel, v_rel, wrap_square)
        found = self.graphic_styles.get(key)
        if found is not None:
            return found
        name = f"G{self._next_graphic_style}"
        self._next_graphic_style += 1
        self.graphic_styles[key] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {
                _q(_STYLE, "name"): name,
                _q(_STYLE, "family"): "graphic",
            },
        )
        ET.SubElement(
            definition,
            _q(_STYLE, "graphic-properties"),
            {
                _q(_STYLE, "horizontal-pos"): "from-left",
                _q(_STYLE, "horizontal-rel"): h_rel,
                _q(_STYLE, "vertical-pos"): "from-top",
                _q(_STYLE, "vertical-rel"): v_rel,
                _q(_STYLE, "wrap"): "parallel" if wrap_square else "run-through",
                _q(_STYLE, "run-through"): (
                    "background" if anchor.behind else "foreground"
                ),
            },
        )
        return name

    def custom_shape_style(
        self,
        fill: ShapeFillNone | ShapeFillSolid,
        stroke: ShapeStrokeNone | ShapeStrokeSolid,
        insets: tuple[float | None, float | None, float | None, float | None] | None,
        vertical_anchor: Literal["t", "ctr", "b"],
        wrap_none: bool,
    ) -> str:
        key: tuple[object, ...] = (fill, stroke, insets, vertical_anchor, wrap_none)
        found = self.custom_shape_styles.get(key)
        if found is not None:
            return found
        name = f"GCS{len(self.custom_shape_styles) + 1}"
        self.custom_shape_styles[key] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {_q(_STYLE, "name"): name, _q(_STYLE, "family"): "graphic"},
        )
        valign_odf = {"t": "top", "ctr": "middle", "b": "bottom"}[vertical_anchor]
        props: dict[str, str] = {
            _q(_DRAW, "textarea-vertical-align"): valign_odf,
            _q(_FO, "wrap-option"): "no-wrap" if wrap_none else "wrap",
        }
        if isinstance(fill, ShapeFillSolid):
            props[_q(_DRAW, "fill")] = "solid"
            props[_q(_DRAW, "fill-color")] = fill.color
            props[_q(_DRAW, "opacity")] = "100%"
        else:
            props[_q(_DRAW, "fill")] = "none"
        if isinstance(stroke, ShapeStrokeSolid):
            props[_q(_DRAW, "stroke")] = "solid"
            props[_q(_SVG, "stroke-color")] = stroke.color
            props[_q(_SVG, "stroke-width")] = f"{stroke.width_pt:.8f}pt"
        else:
            props[_q(_DRAW, "stroke")] = "none"
        if insets is not None:
            for side, value in zip(
                ("left", "top", "right", "bottom"), insets, strict=True
            ):
                if value is not None:
                    props[_q(_FO, f"padding-{side}")] = _points(value)
        ET.SubElement(definition, _q(_STYLE, "graphic-properties"), props)
        return name

    def text_frame_style(
        self,
        behind: bool,
        wrap_square: bool,
        fill: ShapeFillNone | ShapeFillSolid,
        stroke: ShapeStrokeNone | ShapeStrokeSolid,
        insets: tuple[float | None, float | None, float | None, float | None] | None,
    ) -> str:
        key = (behind, wrap_square, fill, stroke, insets)
        found = self.text_frame_styles.get(key)
        if found is not None:
            return found
        name = f"GF{len(self.text_frame_styles) + 1}"
        self.text_frame_styles[key] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {
                _q(_STYLE, "name"): name,
                _q(_STYLE, "family"): "graphic",
                _q(_STYLE, "parent-style-name"): _TEXT_FRAME_BASE_STYLE,
            },
        )
        graphic_properties = {
            _q(_STYLE, "horizontal-pos"): "from-left",
            _q(_STYLE, "horizontal-rel"): "paragraph",
            _q(_STYLE, "vertical-pos"): "from-top",
            _q(_STYLE, "vertical-rel"): "paragraph",
            _q(_STYLE, "wrap"): (
                "parallel" if wrap_square else "run-through"
            ),
            _q(_STYLE, "run-through"): (
                "background" if behind else "foreground"
            ),
        }
        if isinstance(fill, ShapeFillSolid):
            graphic_properties[_q(_DRAW, "fill")] = "solid"
            graphic_properties[_q(_DRAW, "fill-color")] = fill.color
            graphic_properties[_q(_DRAW, "opacity")] = "100%"
            graphic_properties[_q(_FO, "background-color")] = fill.color
            graphic_properties[_q(_STYLE, "background-transparency")] = "0%"
        else:
            graphic_properties[_q(_DRAW, "fill")] = "none"
            graphic_properties[_q(_FO, "background-color")] = "transparent"
            graphic_properties[_q(_STYLE, "background-transparency")] = "100%"
        if isinstance(stroke, ShapeStrokeSolid):
            graphic_properties[_q(_FO, "border")] = (
                f"{stroke.width_pt:.8f}pt solid {stroke.color}"
            )
        else:
            graphic_properties[_q(_DRAW, "stroke")] = "none"
            graphic_properties[_q(_FO, "border")] = "none"
        if insets is not None:
            for side, value in zip(("left", "top", "right", "bottom"), insets, strict=True):
                if value is not None:
                    graphic_properties[_q(_FO, f"padding-{side}")] = _points(value)
        ET.SubElement(
            definition,
            _q(_STYLE, "graphic-properties"),
            graphic_properties,
        )
        return name

    def character_image_style(self, anchor: ImageAnchor) -> str:
        key = (anchor.behind, anchor.rel_from_v)
        found = self.character_image_styles.get(key)
        if found is not None:
            return found
        name = f"GI{len(self.character_image_styles) + 1}"
        self.character_image_styles[key] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {_q(_STYLE, "name"): name, _q(_STYLE, "family"): "graphic"},
        )
        ET.SubElement(
            definition,
            _q(_STYLE, "graphic-properties"),
            {
                _q(_STYLE, "horizontal-pos"): "from-left",
                _q(_STYLE, "horizontal-rel"): "paragraph",
                _q(_STYLE, "vertical-pos"): "from-top",
                _q(_STYLE, "vertical-rel"): anchor.rel_from_v,
                _q(_STYLE, "wrap"): "run-through",
                _q(_STYLE, "run-through"): (
                    "background" if anchor.behind else "foreground"
                ),
            },
        )
        return name

    def list_style(self, list_id: str, level: int) -> str | None:
        if level != 0:
            return None
        found = self.list_styles.get(list_id)
        if found is not None:
            return found
        definition = self.list_definitions.get(list_id)
        if definition is None or not definition.levels:
            return None
        list_level = definition.levels[0]
        style_name = f"L{self._next_list_style}"
        self._next_list_style += 1
        if list_level.format == "bullet":
            list_style = ET.SubElement(
                self.automatic_styles,
                _q(_TEXT, "list-style"),
                {_q(_STYLE, "name"): style_name},
            )
            level_style = ET.SubElement(
                list_style,
                _q(_TEXT, "list-level-style-bullet"),
                {
                    _q(_TEXT, "level"): "1",
                    _q(_TEXT, "bullet-char"): (
                        list_level.bullet_char or "•"
                    ),
                },
            )
        else:
            number_formats = {
                "decimal": "1",
                "lowerLetter": "a",
                "upperLetter": "A",
                "lowerRoman": "i",
                "upperRoman": "I",
            }
            number_format = number_formats.get(list_level.format)
            marker = list_level.text
            if (
                number_format is None
                or marker.count("%1") != 1
                or "%" in marker.replace("%1", "")
            ):
                return None
            prefix, suffix = marker.split("%1", 1)
            list_style = ET.SubElement(
                self.automatic_styles,
                _q(_TEXT, "list-style"),
                {_q(_STYLE, "name"): style_name},
            )
            attrs = {
                _q(_TEXT, "level"): "1",
                _q(_STYLE, "num-format"): number_format,
                _q(_STYLE, "num-prefix"): prefix,
                _q(_STYLE, "num-suffix"): suffix,
            }
            if list_level.start != 1:
                attrs[_q(_TEXT, "start-value")] = str(list_level.start)
            level_style = ET.SubElement(
                list_style,
                _q(_TEXT, "list-level-style-number"),
                attrs,
            )
        ET.SubElement(
            level_style,
            _q(_STYLE, "list-level-properties"),
            {
                _q(_TEXT, "space-before"): _points(list_level.indent_left_px),
                _q(_TEXT, "min-label-width"): _points(list_level.hanging_px),
            },
        )
        self.list_styles[list_id] = style_name
        return style_name

    def cell(self, cell: TableCell) -> str | None:
        key = (
            cell.shading,
            cell.shading_cleared,
            cell.borders,
            cell.margin,
            cell.v_align,
            cell.text_direction,
        )
        found = self.cell_styles.get(key)
        if found is not None:
            return found
        if not any(key):
            return None

        style_name = f"C{self._next_cell_style}"
        self._next_cell_style += 1
        self.cell_styles[key] = style_name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {_q(_STYLE, "name"): style_name, _q(_STYLE, "family"): "table-cell"},
        )
        attrs: dict[str, str] = {}
        if cell.shading is not None:
            attrs[_q(_FO, "background-color")] = cell.shading
        elif cell.shading_cleared:
            attrs[_q(_FO, "background-color")] = "transparent"
        if cell.margin is not None:
            attrs.update(
                {
                    _q(_FO, "padding-top"): _points(cell.margin.top),
                    _q(_FO, "padding-right"): _points(cell.margin.right),
                    _q(_FO, "padding-bottom"): _points(cell.margin.bottom),
                    _q(_FO, "padding-left"): _points(cell.margin.left),
                }
            )
        if cell.v_align is not None:
            attrs[_q(_STYLE, "vertical-align")] = {
                "top": "top",
                "center": "middle",
                "bottom": "bottom",
            }[cell.v_align]
        if cell.text_direction in ("lrTb", "tbRl"):
            attrs[_q(_STYLE, "writing-mode")] = {
                "lrTb": "lr-tb",
                "tbRl": "tb-rl",
            }[cell.text_direction]
        if cell.borders is not None:
            for edge in ("top", "right", "bottom", "left"):
                border = getattr(cell.borders, edge)
                attrs[_q(_FO, f"border-{edge}")] = (
                    "none" if border is None else _odf_border(border)
                )
        ET.SubElement(definition, _q(_STYLE, "table-cell-properties"), attrs)
        return style_name

    def paragraph(
        self,
        style: ParaStyle,
        *,
        character_style: CharStyle | None = None,
        master_page_name: str | None = None,
    ) -> str:
        if character_style is not None and character_style.font_family:
            self.font_families.add(character_style.font_family)
        key = (
            style.align,
            style.line_height,
            style.line_rule,
            style.line_height_px,
            style.space_before_px,
            style.space_after_px,
            style.indent_first_line_px,
            style.indent_left_px,
            style.indent_right_px,
            style.keep_with_next,
            style.keep_lines_together,
            style.page_break_before,
            style.column_break_before,
            style.shading,
            style.shading_cleared,
            style.borders,
            style.borders_cleared,
            style.tab_stops,
            character_style,
            master_page_name,
        )
        found = self.paragraphs.get(key)
        if found is not None:
            return found
        name = f"P{self._next_paragraph}"
        self._next_paragraph += 1
        self.paragraphs[key] = name
        definition_attrs = {
            _q(_STYLE, "name"): name,
            _q(_STYLE, "family"): "paragraph",
        }
        if master_page_name is not None:
            definition_attrs[_q(_STYLE, "master-page-name")] = master_page_name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            definition_attrs,
        )
        attrs = {
            _q(_FO, "text-align"): style.align,
            _q(_FO, "margin-top"): _points(style.space_before_px),
            _q(_FO, "margin-bottom"): _points(style.space_after_px),
            _q(_FO, "margin-left"): _points(style.indent_left_px),
            _q(_FO, "margin-right"): _points(style.indent_right_px or 0.0),
            _q(_FO, "text-indent"): _points(style.indent_first_line_px),
        }
        if style.line_rule is not None and style.line_height_px is not None:
            attrs[_q(_FO, "line-height")] = _points(style.line_height_px)
        else:
            attrs[_q(_FO, "line-height")] = f"{style.line_height * 100.0:.4g}%"
        if style.keep_with_next:
            attrs[_q(_FO, "keep-with-next")] = "always"
        if style.keep_lines_together is not None:
            attrs[_q(_FO, "keep-together")] = (
                "always" if style.keep_lines_together else "auto"
            )
        if style.page_break_before is True:
            attrs[_q(_FO, "break-before")] = "page"
        elif style.column_break_before is True:
            attrs[_q(_FO, "break-before")] = "column"
        elif (
            style.page_break_before is False
            or style.column_break_before is False
        ):
            attrs[_q(_FO, "break-before")] = "auto"
        if style.shading is not None:
            attrs[_q(_FO, "background-color")] = style.shading
        elif style.shading_cleared:
            attrs[_q(_FO, "background-color")] = "transparent"
        if style.borders is not None:
            for edge in ("top", "right", "bottom", "left"):
                border = getattr(style.borders, edge)
                attrs[_q(_FO, f"border-{edge}")] = (
                    "none" if border is None else _odf_border(border)
                )
        elif style.borders_cleared:
            attrs[_q(_FO, "border")] = "none"
        para_props = ET.SubElement(definition, _q(_STYLE, "paragraph-properties"), attrs)
        if style.tab_stops:
            active_stops = [
                t
                for t in style.tab_stops
                if not t.cleared and isfinite(t.pos_px) and t.pos_px >= 0
            ]
            if active_stops:
                stops_el = ET.SubElement(para_props, _q(_STYLE, "tab-stops"))
                type_map = {
                    "left": "left",
                    "center": "center",
                    "right": "right",
                    "decimal": "char",
                }
                leader_map = {
                    "dot": ("dotted", "."),
                    "dash": ("dash", "-"),
                    "underscore": ("solid", "_"),
                }
                for stop in active_stops:
                    ts_attrs = {
                        _q(_STYLE, "position"): _points(stop.pos_px),
                        _q(_STYLE, "type"): type_map.get(stop.align or "left", "left"),
                    }
                    if stop.leader and stop.leader in leader_map:
                        lstyle, ltext = leader_map[stop.leader]
                        ts_attrs[_q(_STYLE, "leader-style")] = lstyle
                        ts_attrs[_q(_STYLE, "leader-text")] = ltext
                    ET.SubElement(stops_el, _q(_STYLE, "tab-stop"), ts_attrs)
        if character_style is not None:
            ET.SubElement(
                definition,
                _q(_STYLE, "text-properties"),
                _character_properties(character_style),
            )
        return name

    def character(self, style: CharStyle) -> str:
        if style.font_family:
            self.font_families.add(style.font_family)
        key = (
            style.font_family,
            style.font_size_px,
            style.bold,
            style.italic,
            style.underline,
            style.underline_style,
            style.strikethrough,
            style.color,
            style.highlight_color,
        )
        found = self.characters.get(key)
        if found is not None:
            return found
        name = f"T{self._next_character}"
        self._next_character += 1
        self.characters[key] = name
        definition = ET.SubElement(
            self.automatic_styles,
            _q(_STYLE, "style"),
            {_q(_STYLE, "name"): name, _q(_STYLE, "family"): "text"},
        )
        ET.SubElement(
            definition,
            _q(_STYLE, "text-properties"),
            _character_properties(style),
        )
        return name

    def definitions(self) -> tuple[ET.Element, ...]:
        return tuple(copy.deepcopy(child) for child in self.automatic_styles)


@dataclass(slots=True)
class _NoteBook:
    footnotes: dict[str, tuple[NoteBlock, ...]]
    endnotes: dict[str, tuple[NoteBlock, ...]]
    comments: dict[str, CommentDef]
    images: ImageBytes
    media: dict[str, tuple[bytes, str]]
    used_footnotes: set[str]
    used_endnotes: set[str]
    used_xml_ids: set[str]
    footnote_serial: int = 0
    endnote_serial: int = 0
    annotation_serial: int = 0
    depth: int = 0

    @classmethod
    def for_document(
        cls,
        doc: Document,
        images: ImageBytes,
        media: dict[str, tuple[bytes, str]],
    ) -> _NoteBook:
        return cls(
            footnotes={} if doc.footnotes is None else doc.footnotes,
            endnotes={} if doc.endnotes is None else doc.endnotes,
            comments={} if doc.comments is None else doc.comments,
            images=images,
            media=media,
            used_footnotes=set(),
            used_endnotes=set(),
            used_xml_ids=set(),
        )

    def next_id(self, kind: str, reference: str) -> str:
        prefix = "fn" if kind == "footnote" else "en"
        candidate = reference[len(prefix) :] if reference.startswith(prefix) else ""
        if (
            candidate
            and (candidate[0].isalpha() or candidate[0] == "_")
            and all(char.isalnum() or char in "_.-" for char in candidate)
            and candidate not in self.used_xml_ids
        ):
            self.used_xml_ids.add(candidate)
            return candidate
        if kind == "footnote":
            self.footnote_serial += 1
            candidate = f"ftn{self.footnote_serial}"
            while candidate in self.used_xml_ids:
                self.footnote_serial += 1
                candidate = f"ftn{self.footnote_serial}"
        else:
            self.endnote_serial += 1
            candidate = f"en{self.endnote_serial}"
            while candidate in self.used_xml_ids:
                self.endnote_serial += 1
                candidate = f"en{self.endnote_serial}"
        self.used_xml_ids.add(candidate)
        return candidate
