# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared helpers for OpenDocument Text export."""

from __future__ import annotations

import base64
import binascii
import hashlib
from math import isfinite
from urllib.parse import unquote_to_bytes
from xml.etree import ElementTree as ET

from unified_libs.math.mathml.serialize import MATHML_NS

from solidwriting.formats.export_types import ImageBytes
from solidwriting.formats.export_warnings import WarningSink
from solidwriting.formats.odt._namespaces import (
    _DC,
    _DRAW,
    _FO,
    _MANIFEST,
    _OFFICE,
    _STYLE,
    _SVG,
    _TABLE,
    _TEXT,
    _XLINK,
)
from solidwriting.model.document import (
    SOFT_LINE_BREAK,
    CellBorder,
    CharStyle,
    ImageBlock,
    ParaStyle,
    SectionProps,
    TableCell,
)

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


def _is_hex_color(value: str) -> bool:
    return (
        len(value) == 7
        and value.startswith("#")
        and all(character in "0123456789abcdefABCDEF" for character in value[1:])
    )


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
