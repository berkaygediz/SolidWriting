# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Export the supported document subset as a native OpenDocument Text package."""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import io
import zipfile
from dataclasses import dataclass
from math import gcd, isfinite
from typing import Literal
from urllib.parse import unquote_to_bytes
from xml.etree import ElementTree as ET

from unified_libs.math.mathml.serialize import MATHML_NS, serialize_mathml
from unified_libs.unicode_text.utf16 import u16_len, u16_slice

from solidwriting.formats.export_types import ExportResult, ImageBytes
from solidwriting.formats.export_warnings import WarningSink
from solidwriting.formats.odt.import_odt import ODT_MIMETYPE, ODT_TEMPLATE_MIMETYPE
from solidwriting.model.document import (
    SOFT_LINE_BREAK,
    Block,
    CellBorder,
    CharStyle,
    CommentDef,
    Document,
    EquationBlock,
    ImageAnchor,
    ImageBlock,
    NoteBlock,
    Paragraph,
    ParaStyle,
    RowHeight,
    SectionProps,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    TableBlock,
    TableCell,
)
from solidwriting.model.lists import ListDefinition
from solidwriting.model.table_grid import build_table_grid

__all__ = ["write_fodt", "write_odt", "write_ott"]

_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
_XLINK = "http://www.w3.org/1999/xlink"
_MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
_SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
_DC = "http://purl.org/dc/elements/1.1/"
for _prefix, _namespace in (
    ("office", _OFFICE),
    ("style", _STYLE),
    ("text", _TEXT),
    ("fo", _FO),
    ("table", _TABLE),
    ("draw", _DRAW),
    ("xlink", _XLINK),
    ("manifest", _MANIFEST),
    ("svg", _SVG),
    ("math", MATHML_NS),
    ("dc", _DC),
):
    ET.register_namespace(_prefix, _namespace)
_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
_TEXT_FRAME_BASE_STYLE = "SolidWritingTextFrameBase"
_IMAGE_TYPES = (
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"GIF87a", "image/gif", "gif"),
    (b"GIF89a", "image/gif", "gif"),
    (b"BM", "image/bmp", "bmp"),
    (b"II*\x00", "image/tiff", "tiff"),
    (b"MM\x00*", "image/tiff", "tiff"),
)


def _image_mime(data: bytes) -> tuple[str, str] | None:
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image/webp", "webp")
    for signature, mime, extension in _IMAGE_TYPES:
        if data.startswith(signature):
            return (mime, extension)
    return None


def _image_data(image: ImageBlock, images: ImageBytes) -> bytes | None:
    candidates = (
        image.src,
        image.media_id,
        None if image.media_id is None else f"sw-image:{image.media_id}",
    )
    for key in candidates:
        if key is not None and key in images:
            return images[key]
    if not image.src.startswith("data:"):
        return None
    header, separator, payload = image.src.partition(",")
    if not separator:
        return None
    try:
        if ";base64" in header.lower():
            return base64.b64decode(payload, validate=True)
        return unquote_to_bytes(payload)
    except (binascii.Error, ValueError):
        return None


def _package_image(
    image: ImageBlock,
    images: ImageBytes,
    media: dict[str, tuple[bytes, str]],
    warnings: WarningSink,
) -> str | None:
    data = _image_data(image, images)
    if not data:
        warnings.warn(
            "odt-image-bytes-missing",
            "An image has no locally available bytes and was not exported.",
        )
        return None
    image_type = _image_mime(data)
    if image_type is None:
        warnings.warn(
            "odt-image-format-unsupported",
            "An image format is unsupported by the ODT image subset.",
        )
        return None
    mime, extension = image_type
    digest = hashlib.sha256(data).hexdigest()
    path = f"Pictures/{digest}.{extension}"
    media[path] = (data, mime)
    supported_anchor = (
        _supports_page_image_anchor(image)
        or _supports_character_image_anchor(image)
        or _supports_paragraph_image_anchor(image)
    )
    if any(
        (
            image.crop is not None,
            image.rotation not in (None, 0),
            image.wrap not in (None, "block")
            and not (image.wrap == "square" and supported_anchor),
            image.anchor is not None and not supported_anchor,
        )
    ):
        warnings.warn(
            "odt-image-properties-flattened",
            "Image crop, rotation, wrapping, or anchoring is not represented by the ODT subset.",
        )
    return path


def _supports_page_image_anchor(image: ImageBlock) -> bool:
    anchor = image.anchor
    return (
        anchor is not None
        and anchor.rel_from_h == "page"
        and anchor.rel_from_v == "page"
        and anchor.align is None
        and anchor.valign is None
        and anchor.decorative is None
        and image.wrap in (None, "square")
        and image.crop is None
        and image.rotation in (None, 0)
        and image.width_px > 0.0
        and image.height_px > 0.0
    )


def _supports_paragraph_image_anchor(image: ImageBlock) -> bool:
    anchor = image.anchor
    return (
        anchor is not None
        and anchor.rel_from_h in ("column", "page")
        and anchor.rel_from_v in ("paragraph", "page")
        and anchor.align is None
        and anchor.valign is None
        and anchor.decorative is None
        and image.wrap in (None, "square")
        and image.crop is None
        and image.rotation in (None, 0)
        and image.width_px > 0.0
        and image.height_px > 0.0
    )


def _supports_character_image_anchor(image: ImageBlock) -> bool:
    anchor = image.anchor
    return (
        anchor is not None
        and anchor.rel_from_h == "character"
        and anchor.rel_from_v in ("paragraph", "page")
        and anchor.align is None
        and anchor.valign is None
        and anchor.decorative is None
        and image.wrap is None
        and image.crop is None
        and image.rotation in (None, 0)
        and image.width_px > 0.0
        and image.height_px > 0.0
        and isfinite(image.width_px)
        and isfinite(image.height_px)
        and isfinite(anchor.offset_x_px)
        and isfinite(anchor.offset_y_px)
    )


def _q(namespace: str, local: str) -> str:
    return f"{{{namespace}}}{local}"


def _points(px: float) -> str:
    return f"{px * 0.75:.8f}pt"


def _centimeters(px: float) -> str:
    return f"{px * 2.54 / 96.0:.8f}cm"


def _character_properties(style: CharStyle) -> dict[str, str]:
    return {
        _q(_STYLE, "font-name"): style.font_family,
        _q(_FO, "font-size"): _points(style.font_size_px),
        _q(_FO, "font-weight"): "bold" if style.bold else "normal",
        _q(_FO, "font-style"): "italic" if style.italic else "normal",
        _q(_FO, "color"): style.color,
        _q(_FO, "background-color"): style.highlight_color or "transparent",
        _q(_STYLE, "text-underline-style"): (
            "none" if not style.underline else _odf_underline(style.underline_style)
        ),
        _q(_STYLE, "text-line-through-style"): (
            "solid" if style.strikethrough else "none"
        ),
    }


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
        self.font_families: set[str] = set()
        self._next_paragraph = 1
        self._next_character = 1
        self._next_list_style = 1
        self._next_cell_style = 1
        self._next_graphic_style = 1
        self._next_table_column_style = 1
        self._next_table_row_style = 1
        self._next_table_style = 1
        self._next_math_object = 1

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
        ET.SubElement(definition, _q(_STYLE, "paragraph-properties"), attrs)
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


def _odf_underline(style: str | None) -> str:
    return {
        "wave": "wave",
        "dotted": "dotted",
        "dash": "dash",
        "double": "double",
        "thick": "solid",
        "dotDash": "dot-dash",
        "dotDotDash": "dot-dot-dash",
        "single": "solid",
        None: "solid",
    }.get(style, "solid")


def _odf_border(border: CellBorder) -> str:
    line_style = {
        "single": "solid",
        "double": "double",
        "dashed": "dashed",
        "dotted": "dotted",
        None: "solid",
    }[border.style]
    return f"{_points(border.width_px)} {line_style} {border.color}"


def _append_data(parent: ET.Element, text: str) -> None:
    if not text:
        return
    if len(parent):
        previous = parent[-1]
        previous.tail = (previous.tail or "") + text
    else:
        parent.text = (parent.text or "") + text


def _append_text(parent: ET.Element, text: str) -> None:
    index = 0
    while index < len(text):
        char = text[index]
        if char == " ":
            end = index + 1
            while end < len(text) and text[end] == " ":
                end += 1
            count = end - index
            attrs = {} if count == 1 else {_q(_TEXT, "c"): str(count)}
            ET.SubElement(parent, _q(_TEXT, "s"), attrs)
            index = end
        elif char == "\t":
            ET.SubElement(parent, _q(_TEXT, "tab"))
            index += 1
        elif char == "\n":
            ET.SubElement(parent, _q(_TEXT, "line-break"))
            index += 1
        elif char == SOFT_LINE_BREAK:
            ET.SubElement(parent, _q(_TEXT, "line-break"))
            index += 1
        else:
            end = index + 1
            while end < len(text) and text[end] not in f" \t\n{SOFT_LINE_BREAK}":
                end += 1
            _append_data(parent, text[index:end])
            index = end


def _warn_char_style(
    style: CharStyle, warnings: WarningSink, *, note_supported: bool = False
) -> None:
    if any(
        value is not None
        for value in (
            style.font_family_complex_script,
            style.font_family_east_asia,
            style.lang,
            style.underline_color,
            style.letter_spacing_px,
            (
                style.vertical_align
                if not note_supported or style.vertical_align != "super"
                else None
            ),
            style.footnote_ref if not note_supported else None,
            style.endnote_ref if not note_supported else None,
            style.rtl,
            style.double_strikethrough,
            style.position_px,
            style.width_scale_pct,
            style.emphasis_mark,
            style.run_border,
            style.fit_text_px,
            style.caps,
            style.small_caps,
            style.symbol,
        )
    ):
        warnings.warn(
            "odt-character-format-flattened",
            "Some character formatting is not represented by the ODT subset.",
        )


def _write_run(
    parent: ET.Element,
    text: str,
    style: CharStyle,
    styles: _StyleBook,
    warnings: WarningSink,
    notes: _NoteBook,
    *,
    flat: bool = False,
) -> None:
    if style.equation is not None:
        _warn_char_style(style, warnings)
        warnings.warn(
            "odt-equation-skipped",
            "Math equations are not yet exported as OpenDocument Math.",
        )
        text = text.replace("\uFFFC", "[Equation]")
    elif style.footnote_ref is not None or style.endnote_ref is not None:
        if style.footnote_ref is not None and style.endnote_ref is not None:
            warnings.warn(
                "odt-note-reference-ambiguous",
                "A run marked as both a footnote and endnote was written as plain text.",
            )
        elif notes.depth:
            warnings.warn(
                "odt-nested-notes-flattened",
                "Notes nested inside note bodies were written as plain text.",
            )
        else:
            kind = "footnote" if style.footnote_ref is not None else "endnote"
            reference = (
                style.footnote_ref
                if style.footnote_ref is not None
                else style.endnote_ref
            )
            note_map = notes.footnotes if kind == "footnote" else notes.endnotes
            body = note_map.get(reference or "")
            if body is None:
                warnings.warn(
                    "odt-note-body-missing",
                    "A note reference has no body and was written as plain text.",
                )
            else:
                _warn_char_style(style, warnings, note_supported=True)
                note = ET.SubElement(
                    parent,
                    _q(_TEXT, "note"),
                    {
                        _q(_TEXT, "id"): notes.next_id(kind, reference or ""),
                        _q(_TEXT, "note-class"): kind,
                    },
                )
                citation = ET.SubElement(note, _q(_TEXT, "note-citation"))
                _append_text(citation, text)
                body_node = ET.SubElement(note, _q(_TEXT, "note-body"))
                if kind == "footnote":
                    notes.used_footnotes.add(reference or "")
                else:
                    notes.used_endnotes.add(reference or "")
                notes.depth += 1
                try:
                    if body:
                        _write_blocks(
                            body_node,
                            body,
                            styles,
                            warnings,
                            notes.images,
                            notes.media,
                            notes,
                            flat=flat,
                        )
                    else:
                        ET.SubElement(body_node, _q(_TEXT, "p"))
                finally:
                    notes.depth -= 1
                return
        _warn_char_style(style, warnings)
    elif style.inline_image is not None:
        _warn_char_style(style, warnings)
        payload = style.inline_image
        if (
            payload.external_src is not None
            or payload.svg_src is not None
            or payload.svg_media_id is not None
        ):
            warnings.warn(
                "odt-inline-image-companion-flattened",
                "An inline image's external or vector companion was not exported.",
            )
        image = ImageBlock(
            id="inline-image",
            revision=0,
            src=payload.src,
            width_px=payload.width_px,
            height_px=payload.height_px,
            align="left",
            media_id=payload.media_id,
            external_src=payload.external_src,
            crop=payload.crop,
            rotation=payload.rotation,
            drawing_id=payload.drawing_id,
            svg_src=payload.svg_src,
            svg_media_id=payload.svg_media_id,
        )
        image_parent = parent
        if style.link:
            image_parent = ET.SubElement(
                parent,
                _q(_TEXT, "a"),
                {_q(_XLINK, "href"): style.link},
            )
        if not _write_image_frame(
            image_parent,
            image,
            styles,
            notes.images,
            notes.media,
            warnings,
            flat=flat,
        ) and image_parent is not parent:
            parent.remove(image_parent)
        return
    else:
        _warn_char_style(style, warnings)
    if not text:
        return
    span = ET.Element(
        _q(_TEXT, "span"),
        {_q(_TEXT, "style-name"): styles.character(style)},
    )
    _append_text(span, text)
    if style.link:
        link = ET.SubElement(
            parent,
            _q(_TEXT, "a"),
            {_q(_XLINK, "href"): style.link},
        )
        link.append(span)
    else:
        parent.append(span)


def _warn_para_style(
    style: ParaStyle,
    warnings: WarningSink,
    *,
    list_supported: bool = False,
) -> None:
    if (style.list is not None and not list_supported) or style.list_cleared:
        warnings.warn(
            "odt-lists-flattened", "List numbering and bullets are not exported."
        )
    if style.section_break is not None:
        warnings.warn(
            "odt-section-break-skipped",
            "Internal section breaks are not yet exported to ODT.",
        )
    if style.page_break_before is True and style.column_break_before is True:
        warnings.warn(
            "odt-paragraph-break-conflict",
            "Page and column breaks are both set; the ODT export keeps the page break.",
        )
    if any(
        value
        for value in (
            style.tab_stops,
            style.direction,
            style.contextual_spacing,
            style.mirror_indents,
            style.suppress_line_numbers,
        )
    ):
        warnings.warn(
            "odt-paragraph-format-flattened",
            "Some paragraph formatting is not represented by the ODT subset.",
        )
    if style.borders is not None and (
        style.borders.between is not None
        or any(
            border is not None and border.space_px != 0
            for border in (
                style.borders.top,
                style.borders.right,
                style.borders.bottom,
                style.borders.left,
            )
        )
    ):
        warnings.warn(
            "odt-paragraph-border-format-flattened",
            "Between borders and border spacing are not represented by the ODT subset.",
        )
    if style.named_style is not None and style.outline_level is None:
        warnings.warn(
            "odt-named-style-flattened",
            "Custom named paragraph styles are not yet exported to ODT.",
        )


def _write_annotation(
    parent: ET.Element, comment: CommentDef, notes: _NoteBook
) -> None:
    notes.annotation_serial += 1
    annotation = ET.SubElement(
        parent,
        _q(_OFFICE, "annotation"),
        {_q(_OFFICE, "name"): f"comment-{notes.annotation_serial}"},
    )
    if comment.author:
        creator = ET.SubElement(annotation, _q(_DC, "creator"))
        creator.text = comment.author
    if comment.date:
        date = ET.SubElement(annotation, _q(_DC, "date"))
        date.text = comment.date
    lines = comment.body.split("\n") if comment.body else [""]
    for line in lines:
        body = ET.SubElement(annotation, _q(_TEXT, "p"))
        body.text = line


def _write_paragraph_runs(
    element: ET.Element,
    paragraph: Paragraph,
    styles: _StyleBook,
    warnings: WarningSink,
    notes: _NoteBook,
    *,
    flat: bool,
) -> None:
    annotations: list[tuple[int, CommentDef]] = []
    for comment in notes.comments.values():
        start = comment.start
        if start is None or start.block_id != paragraph.id:
            continue
        annotations.append((max(0, start.offset), comment))
    if not annotations:
        for run in paragraph.runs:
            _write_run(element, run.text, run.style, styles, warnings, notes, flat=flat)
        return
    annotations.sort(key=lambda item: (item[0], item[1].author, item[1].body))
    index = 0

    def emit_annotations(upto: int) -> None:
        nonlocal index
        while index < len(annotations) and annotations[index][0] <= upto:
            _write_annotation(element, annotations[index][1], notes)
            index += 1

    cursor = 0
    for run in paragraph.runs:
        run_length = u16_len(run.text)
        run_end = cursor + run_length
        pos = cursor
        emit_annotations(pos)
        while index < len(annotations) and annotations[index][0] < run_end:
            at = annotations[index][0]
            if at > pos:
                _write_run(
                    element,
                    u16_slice(run.text, pos - cursor, at - cursor),
                    run.style,
                    styles,
                    warnings,
                    notes,
                    flat=flat,
                )
            emit_annotations(at)
            pos = max(pos, at)
        if pos < run_end or not run.text:
            global_start = pos - cursor
            global_end = run_end - cursor
            _write_run(
                element,
                u16_slice(run.text, global_start, global_end),
                run.style,
                styles,
                warnings,
                notes,
                flat=flat,
            )
        cursor = run_end
    while index < len(annotations):
        _write_annotation(element, annotations[index][1], notes)
        index += 1


def _write_paragraph(
    parent: ET.Element,
    paragraph: Paragraph,
    styles: _StyleBook,
    warnings: WarningSink,
    notes: _NoteBook,
    *,
    list_supported: bool = False,
    master_page_name: str | None = None,
    flat: bool = False,
) -> ET.Element:
    style = paragraph.style
    _warn_para_style(style, warnings, list_supported=list_supported)
    level = style.outline_level
    is_heading = level is not None and 0 <= level <= 8
    attrs = {
        _q(_TEXT, "style-name"): styles.paragraph(
            style,
            character_style=(
                paragraph.runs[0].style
                if paragraph.runs and not any(run.text for run in paragraph.runs)
                else None
            ),
            master_page_name=master_page_name,
        )
    }
    if level is not None and 0 <= level <= 8:
        attrs[_q(_TEXT, "outline-level")] = str(level + 1)
    element = ET.SubElement(
        parent,
        _q(_TEXT, "h" if is_heading else "p"),
        attrs,
    )
    _write_paragraph_runs(element, paragraph, styles, warnings, notes, flat=flat)
    return element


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


def _is_hex_color(value: str) -> bool:
    return (
        len(value) == 7
        and value.startswith("#")
        and all(character in "0123456789abcdefABCDEF" for character in value[1:])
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


def _warn_table_cell(cell: TableCell, warnings: WarningSink) -> None:
    unsupported_border_space = cell.borders is not None and any(
        border is not None and border.space_px not in (None, 0)
        for border in (
            cell.borders.top,
            cell.borders.right,
            cell.borders.bottom,
            cell.borders.left,
        )
    )
    if any(
        (
            cell.preferred_width is not None,
            cell.text_direction not in (None, "lrTb", "tbRl"),
            cell.no_wrap,
            cell.fit_text,
            cell.hide_mark,
            cell.cell_change_xml is not None,
            unsupported_border_space,
        )
    ):
        warnings.warn(
            "odt-table-cell-format-flattened",
            "Some table-cell formatting is not represented by the ODT subset.",
        )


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
) -> None:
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


def _warn_section(section: SectionProps, warnings: WarningSink) -> None:
    if any(
        (
            section.columns is not None,
            section.page_number_start is not None,
            section.page_number_format is not None,
            section.page_number_set,
            section.page_color_hex is not None,
            section.page_borders is not None,
            section.gutter_px != 0,
            section.form_prot is not None,
            section.text_direction is not None,
            section.valign is not None,
            section.sect_change_xml is not None,
            section.line_numbering is not None,
        )
    ):
        warnings.warn(
            "odt-section-properties-flattened",
            "Some section properties are not exported to ODT.",
        )


def _styles_xml(
    doc: Document,
    styles: _StyleBook,
    warnings: WarningSink,
    images: ImageBytes,
    media: dict[str, tuple[bytes, str]],
    notes: _NoteBook,
    *,
    flat: bool = False,
) -> ET.Element:
    section = doc.section
    _warn_section(section, warnings)
    root = ET.Element(
        _q(_OFFICE, "document-styles"),
        {_q(_OFFICE, "version"): "1.3"},
    )
    office_styles = ET.SubElement(root, _q(_OFFICE, "styles"))
    if styles.text_frame_styles:
        ET.SubElement(
            office_styles,
            _q(_STYLE, "style"),
            {
                _q(_STYLE, "name"): _TEXT_FRAME_BASE_STYLE,
                _q(_STYLE, "family"): "graphic",
            },
        )
    ET.SubElement(
        office_styles,
        _q(_STYLE, "default-style"),
        {_q(_STYLE, "family"): "paragraph"},
    )
    automatic = ET.SubElement(root, _q(_OFFICE, "automatic-styles"))
    page_layout = ET.SubElement(
        automatic,
        _q(_STYLE, "page-layout"),
        {_q(_STYLE, "name"): "PM1"},
    )
    margins = section.margin_px
    header_page_margin = margins.top
    header_min_height: float | None = None
    if section.header_distance_px is not None:
        header_page_margin = min(max(section.header_distance_px, 0.0), margins.top)
        header_min_height = max(0.0, margins.top - header_page_margin)
    footer_page_margin = margins.bottom
    footer_min_height: float | None = None
    if section.footer_distance_px is not None:
        footer_page_margin = min(max(section.footer_distance_px, 0.0), margins.bottom)
        footer_min_height = max(0.0, margins.bottom - footer_page_margin)
    page_attrs = {
        _q(_FO, "page-width"): _centimeters(section.page_width_px),
        _q(_FO, "page-height"): _centimeters(section.page_height_px),
        _q(_FO, "margin-top"): _centimeters(header_page_margin),
        _q(_FO, "margin-right"): _centimeters(margins.right),
        _q(_FO, "margin-bottom"): _centimeters(footer_page_margin),
        _q(_FO, "margin-left"): _centimeters(margins.left),
    }
    ET.SubElement(page_layout, _q(_STYLE, "page-layout-properties"), page_attrs)
    if section.header_distance_px is not None:
        header_style = ET.SubElement(page_layout, _q(_STYLE, "header-style"))
        ET.SubElement(
            header_style,
            _q(_STYLE, "header-footer-properties"),
            {
                _q(_FO, "min-height"): _centimeters(header_min_height or 0.0),
                _q(_FO, "margin-bottom"): _points(section.header_distance_px),
                _q(_STYLE, "dynamic-spacing"): "true",
            },
        )
    if section.footer_distance_px is not None:
        footer_style = ET.SubElement(page_layout, _q(_STYLE, "footer-style"))
        ET.SubElement(
            footer_style,
            _q(_STYLE, "header-footer-properties"),
            {
                _q(_FO, "min-height"): _centimeters(footer_min_height or 0.0),
                _q(_FO, "margin-top"): _points(section.footer_distance_px),
                _q(_STYLE, "dynamic-spacing"): "true",
            },
        )
    master_styles = ET.SubElement(root, _q(_OFFICE, "master-styles"))
    master = ET.SubElement(
        master_styles,
        _q(_STYLE, "master-page"),
        {
            _q(_STYLE, "name"): "Default",
            _q(_STYLE, "page-layout-name"): "PM1",
        },
    )
    if section.header is not None:
        header = ET.SubElement(master, _q(_STYLE, "header"))
        _write_blocks(
            header, section.header, styles, warnings, images, media, notes, flat=flat
        )
    if section.header_even is not None:
        header_left = ET.SubElement(master, _q(_STYLE, "header-left"))
        _write_blocks(
            header_left,
            section.header_even,
            styles,
            warnings,
            images,
            media,
            notes,
            flat=flat,
        )
    if section.header_first is not None:
        header_first = ET.SubElement(master, _q(_STYLE, "header-first"))
        _write_blocks(
            header_first,
            section.header_first,
            styles,
            warnings,
            images,
            media,
            notes,
            flat=flat,
        )
    if section.footer is not None:
        footer = ET.SubElement(master, _q(_STYLE, "footer"))
        _write_blocks(
            footer, section.footer, styles, warnings, images, media, notes, flat=flat
        )
    if section.footer_even is not None:
        footer_left = ET.SubElement(master, _q(_STYLE, "footer-left"))
        _write_blocks(
            footer_left,
            section.footer_even,
            styles,
            warnings,
            images,
            media,
            notes,
            flat=flat,
        )
    if section.footer_first is not None:
        footer_first = ET.SubElement(master, _q(_STYLE, "footer-first"))
        _write_blocks(
            footer_first,
            section.footer_first,
            styles,
            warnings,
            images,
            media,
            notes,
            flat=flat,
        )
    for definition in styles.definitions():
        automatic.append(definition)
    return root


def _manifest_xml(
    media: dict[str, tuple[bytes, str]],
    *,
    mimetype: str = ODT_MIMETYPE,
) -> ET.Element:
    root = ET.Element(
        _q(_MANIFEST, "manifest"),
        {_q(_MANIFEST, "version"): "1.3"},
    )
    ET.SubElement(
        root,
        _q(_MANIFEST, "file-entry"),
        {
            _q(_MANIFEST, "full-path"): "/",
            _q(_MANIFEST, "media-type"): mimetype,
        },
    )
    for name in ("content.xml", "styles.xml"):
        ET.SubElement(
            root,
            _q(_MANIFEST, "file-entry"),
            {
                _q(_MANIFEST, "full-path"): name,
                _q(_MANIFEST, "media-type"): "text/xml",
            },
        )
    formula_dirs: set[str] = set()
    for path, (_, mime) in sorted(media.items()):
        if path.startswith("Object ") and path.endswith("/content.xml"):
            folder = path.split("/", 1)[0] + "/"
            if folder not in formula_dirs:
                formula_dirs.add(folder)
                ET.SubElement(
                    root,
                    _q(_MANIFEST, "file-entry"),
                    {
                        _q(_MANIFEST, "full-path"): folder,
                        _q(_MANIFEST, "media-type"): (
                            "application/vnd.oasis.opendocument.formula"
                        ),
                    },
                )
        ET.SubElement(
            root,
            _q(_MANIFEST, "file-entry"),
            {
                _q(_MANIFEST, "full-path"): path,
                _q(_MANIFEST, "media-type"): mime,
            },
        )
    return root


def _xml_bytes(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _zip_info(name: str, compression: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, _ZIP_EPOCH)
    info.compress_type = compression
    info.create_system = 0
    return info


def _build_odt_parts(
    doc: Document,
    images: ImageBytes,
    *,
    flat: bool,
) -> tuple[ET.Element, ET.Element, WarningSink, dict[str, tuple[bytes, str]]]:
    warnings = WarningSink()
    media: dict[str, tuple[bytes, str]] = {}
    note_book = _NoteBook.for_document(doc, images, media)
    if doc.comments:
        warnings.warn(
            "odt-comments-flattened",
            "Comments are exported as ODF annotations; thread replies and "
            "resolved state are flattened.",
        )
    if doc.revisions:
        warnings.warn(
            "odt-tracked-changes-dropped",
            "Tracked changes are not represented in the ODT subset; live text "
            "was exported as-is.",
        )
    content_root = ET.Element(
        _q(_OFFICE, "document-content"),
        {_q(_OFFICE, "version"): "1.3"},
    )
    automatic = ET.SubElement(content_root, _q(_OFFICE, "automatic-styles"))
    style_book = _StyleBook(automatic, doc.lists)
    body = ET.SubElement(content_root, _q(_OFFICE, "body"))
    office_text = ET.SubElement(body, _q(_OFFICE, "text"))
    _write_blocks(
        office_text,
        doc.blocks,
        style_book,
        warnings,
        images,
        media,
        note_book,
        main_flow=True,
        flat=flat,
    )

    styles_root = _styles_xml(
        doc, style_book, warnings, images, media, note_book, flat=flat
    )
    font_faces = style_book.font_face_declarations()
    if font_faces is not None:
        content_root.insert(0, font_faces)
        styles_root.insert(0, copy.deepcopy(font_faces))
    orphan_footnotes = set(note_book.footnotes) - note_book.used_footnotes
    orphan_endnotes = set(note_book.endnotes) - note_book.used_endnotes
    if orphan_footnotes or orphan_endnotes:
        warnings.warn(
            "odt-orphan-notes-skipped",
            "Unreferenced note bodies are not represented in the ODT package.",
        )
    return content_root, styles_root, warnings, media


def _flat_document_root(
    content_root: ET.Element,
    styles_root: ET.Element,
) -> ET.Element:
    root = ET.Element(
        _q(_OFFICE, "document"),
        {
            _q(_OFFICE, "version"): "1.3",
            _q(_OFFICE, "mimetype"): ODT_MIMETYPE,
        },
    )
    font_faces = content_root.find(_q(_OFFICE, "font-face-decls"))
    if font_faces is not None:
        root.append(copy.deepcopy(font_faces))
    for name in ("styles", "automatic-styles", "master-styles", "body"):
        source = (
            styles_root
            if name in {"styles", "automatic-styles", "master-styles"}
            else content_root
        )
        child = source.find(_q(_OFFICE, name))
        if child is not None:
            root.append(copy.deepcopy(child))
    return root


def _write_odt_package(
    doc: Document,
    images: ImageBytes | None,
    mimetype: str,
) -> ExportResult:
    image_bytes = {} if images is None else images
    content_root, styles_root, warnings, media = _build_odt_parts(
        doc, image_bytes, flat=False
    )

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(_zip_info("mimetype", zipfile.ZIP_STORED), mimetype)
        archive.writestr(
            _zip_info("content.xml", zipfile.ZIP_DEFLATED), _xml_bytes(content_root)
        )
        archive.writestr(
            _zip_info("styles.xml", zipfile.ZIP_DEFLATED), _xml_bytes(styles_root)
        )
        archive.writestr(
            _zip_info("META-INF/manifest.xml", zipfile.ZIP_DEFLATED),
            _xml_bytes(_manifest_xml(media, mimetype=mimetype)),
        )
        for path, (data, _) in sorted(media.items()):
            archive.writestr(_zip_info(path, zipfile.ZIP_DEFLATED), data)
    return ExportResult(bytes=output.getvalue(), warnings=warnings.list())


def write_odt(doc: Document, images: ImageBytes | None = None) -> ExportResult:
    """Write a deterministic ODT package for the supported document subset."""
    return _write_odt_package(doc, images, ODT_MIMETYPE)


def write_ott(doc: Document, images: ImageBytes | None = None) -> ExportResult:
    """Write a deterministic OTT text-template package for the supported subset."""
    return _write_odt_package(doc, images, ODT_TEMPLATE_MIMETYPE)


def write_fodt(doc: Document, images: ImageBytes | None = None) -> ExportResult:
    """Write a deterministic flat FODT XML document for the supported subset."""
    image_bytes = {} if images is None else images
    content_root, styles_root, warnings, _ = _build_odt_parts(
        doc, image_bytes, flat=True
    )
    flat_root = _flat_document_root(content_root, styles_root)
    return ExportResult(bytes=_xml_bytes(flat_root), warnings=warnings.list())
