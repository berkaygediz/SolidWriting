# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Parse and resolve embedded images, anchors, and picture paths."""

from __future__ import annotations

import base64
import binascii
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import unquote, urlsplit

from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx.types import WarningSink
from solidwriting.formats.odt._import_impl.state import (
    _CHARACTER_IMAGE_GRAPHIC_PROPERTIES,
    _CHARACTER_IMAGE_IGNORED_PROPERTIES,
    _MAX_PICTURE_PART_BYTES,
    _PAGE_IMAGE_FRAME_PROPERTIES,
    _PAGE_IMAGE_GRAPHIC_PROPERTIES,
    _PAGE_IMAGE_PROPERTIES,
    _ImportState,
)
from solidwriting.formats.odt._import_impl.styles import _length, _resolved_style
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _attr,
    _is,
    _only_known_attributes,
)
from solidwriting.formats.odt._namespaces import (
    _DRAW,
    _STYLE,
    _SVG,
    _TEXT,
    _XLINK,
)
from solidwriting.model.document import ImageAnchor, ImageBlock
from solidwriting.model.persist_media import media_id_for_bytes


def _safe_picture_path(href: str) -> str | None:
    """Return a normalized package-local Pictures path, rejecting URI escapes."""
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return None
    decoded = unquote(parsed.path)
    if not decoded or "\\" in decoded or "\x00" in decoded:
        return None
    path = PurePosixPath(decoded)
    if (
        path.is_absolute()
        or len(path.parts) < 2
        or path.parts[0] != "Pictures"
        or ".." in path.parts
    ):
        return None
    return path.as_posix()


def _picture_mime(data: bytes) -> str | None:
    """Recognize common embedded raster formats without decoding image pixels."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "image/tiff"
    return None


def _max_base64_length(byte_limit: int) -> int:
    return ((byte_limit + 2) // 3) * 4 + 4


def _flat_data_uri_picture(
    href: str,
    warnings: WarningSink,
) -> tuple[bytes, str] | None:
    header, separator, payload = href.partition(",")
    if not separator or ";base64" not in header.lower():
        return None
    compact = "".join(payload.split())
    if not compact or len(compact) > _max_base64_length(_MAX_PICTURE_PART_BYTES):
        warnings.add(
            "odt-image-limit",
            "An embedded image exceeded the per-image size limit.",
        )
        return None
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        warnings.add(
            "odt-image-read-failed",
            "An embedded flat ODT image could not be decoded.",
        )
        return None
    if not data or len(data) > _MAX_PICTURE_PART_BYTES:
        warnings.add(
            "odt-image-limit",
            "An embedded image exceeded the per-image size limit.",
        )
        return None
    mime = _picture_mime(data)
    if mime is None:
        return None
    return data, mime


def _page_image_anchor(
    frame: XmlNode, image: XmlNode, ns: dict[str, str], state: _ImportState
) -> tuple[ImageAnchor, Literal["square"] | None] | None:
    if (
        _attr(frame, _TEXT, "anchor-type", ns) != "page"
        or not _only_known_attributes(frame, ns, _PAGE_IMAGE_FRAME_PROPERTIES)
        or not _only_known_attributes(image, ns, _PAGE_IMAGE_PROPERTIES)
    ):
        return None
    page_num = _attr(frame, _TEXT, "anchor-page-number", ns)
    if page_num not in (None, "1"):
        return None

    style_name = _attr(frame, _DRAW, "style-name", ns)
    if style_name is None:
        return None
    graphic = _resolved_style(style_name, "graphic", state).graphic
    run_through_key = f"{_STYLE}|run-through"
    wrap_key = f"{_STYLE}|wrap"
    required_pos = {
        k: v for k, v in _PAGE_IMAGE_GRAPHIC_PROPERTIES.items() if k != wrap_key
    }
    allowed_keys = {*required_pos, wrap_key, run_through_key, *_CHARACTER_IMAGE_IGNORED_PROPERTIES}
    if not set(graphic) <= allowed_keys or any(
        graphic.get(key) != value for key, value in required_pos.items()
    ):
        return None
    wrap_raw = graphic.get(wrap_key)
    if wrap_raw not in ("run-through", "parallel"):
        return None
    run_through = graphic.get(run_through_key, "foreground")
    if run_through not in ("background", "foreground"):
        return None

    x = _length(_attr(frame, _SVG, "x", ns))
    y = _length(_attr(frame, _SVG, "y", ns))
    if x is None:
        x = 0.0
    if y is None:
        y = 0.0
    width = _length(_attr(frame, _SVG, "width", ns))
    height = _length(_attr(frame, _SVG, "height", ns))
    if width is None or height is None:
        return None
    if width <= 0.0 or height <= 0.0:
        return None

    z_value = _attr(frame, _DRAW, "z-index", ns)
    try:
        z = None if z_value is None else int(z_value)
    except ValueError:
        return None
    wrap: Literal["square"] | None = "square" if wrap_raw == "parallel" else None
    return (
        ImageAnchor(
            behind=run_through == "background",
            offset_x_px=x,
            offset_y_px=y,
            rel_from_h="page",
            rel_from_v="page",
            z=z,
        ),
        wrap,
    )


def _paragraph_image_anchor(
    frame: XmlNode, image: XmlNode, ns: dict[str, str], state: _ImportState
) -> tuple[ImageAnchor, Literal["square"] | None, bool] | None:
    if (
        _attr(frame, _TEXT, "anchor-type", ns) != "paragraph"
        or _attr(frame, _TEXT, "anchor-page-number", ns) is not None
        or not _only_known_attributes(frame, ns, _PAGE_IMAGE_FRAME_PROPERTIES)
        or not _only_known_attributes(image, ns, _PAGE_IMAGE_PROPERTIES)
    ):
        return None

    style_name = _attr(frame, _DRAW, "style-name", ns)
    if style_name is None:
        return None
    graphic = _resolved_style(style_name, "graphic", state).graphic
    if (
        graphic.get(f"{_STYLE}|horizontal-pos") != "from-left"
        or graphic.get(f"{_STYLE}|vertical-pos") != "from-top"
    ):
        return None
    horizontal_rel_raw = graphic.get(f"{_STYLE}|horizontal-rel")
    vertical_rel_raw = graphic.get(f"{_STYLE}|vertical-rel")
    if horizontal_rel_raw not in ("paragraph", "page") or vertical_rel_raw not in (
        "paragraph",
        "page",
    ):
        return None
    wrap_raw = graphic.get(f"{_STYLE}|wrap")
    if wrap_raw not in ("run-through", "parallel"):
        return None
    run_through = graphic.get(f"{_STYLE}|run-through", "foreground")
    if run_through not in ("background", "foreground"):
        return None
    represented_properties = {
        f"{_STYLE}|horizontal-pos",
        f"{_STYLE}|horizontal-rel",
        f"{_STYLE}|vertical-pos",
        f"{_STYLE}|vertical-rel",
        f"{_STYLE}|wrap",
        f"{_STYLE}|run-through",
    }
    extra_properties = set(graphic) - represented_properties
    if not extra_properties <= _CHARACTER_IMAGE_IGNORED_PROPERTIES:
        return None

    x = _length(_attr(frame, _SVG, "x", ns))
    y = _length(_attr(frame, _SVG, "y", ns))
    width = _length(_attr(frame, _SVG, "width", ns))
    height = _length(_attr(frame, _SVG, "height", ns))
    if (
        x is None
        or y is None
        or width is None
        or height is None
        or width <= 0.0
        or height <= 0.0
    ):
        return None

    z_value = _attr(frame, _DRAW, "z-index", ns)
    try:
        z = None if z_value is None else int(z_value)
    except ValueError:
        return None
    rel_from_h: Literal["column", "page"] = (
        "column" if horizontal_rel_raw == "paragraph" else "page"
    )
    rel_from_v: Literal["paragraph", "page"] = (
        "paragraph" if vertical_rel_raw == "paragraph" else "page"
    )
    wrap: Literal["square"] | None = "square" if wrap_raw == "parallel" else None
    return (
        ImageAnchor(
            behind=run_through == "background",
            offset_x_px=x,
            offset_y_px=y,
            rel_from_h=rel_from_h,
            rel_from_v=rel_from_v,
            z=z,
        ),
        wrap,
        bool(extra_properties),
    )


def _character_image_anchor(
    frame: XmlNode, image: XmlNode, ns: dict[str, str], state: _ImportState
) -> tuple[ImageAnchor, Literal["square"] | None, bool] | None:
    if (
        _attr(frame, _TEXT, "anchor-type", ns) != "char"
        or not _only_known_attributes(frame, ns, _PAGE_IMAGE_FRAME_PROPERTIES)
        or not _only_known_attributes(image, ns, _PAGE_IMAGE_PROPERTIES)
    ):
        return None

    style_name = _attr(frame, _DRAW, "style-name", ns)
    if style_name is None:
        return None
    graphic = _resolved_style(style_name, "graphic", state).graphic
    if (
        graphic.get(f"{_STYLE}|horizontal-pos") != "from-left"
        or graphic.get(f"{_STYLE}|vertical-pos") != "from-top"
        or graphic.get(f"{_STYLE}|horizontal-rel") not in ("paragraph", "page", "char")
    ):
        return None
    v_rel_raw = graphic.get(f"{_STYLE}|vertical-rel")
    if v_rel_raw not in ("paragraph", "page"):
        return None
    vertical_rel: Literal["paragraph", "page"] = (
        "page" if v_rel_raw == "page" else "paragraph"
    )
    wrap_raw = graphic.get(f"{_STYLE}|wrap")
    if wrap_raw not in ("run-through", "parallel", "none", "dynamic"):
        return None
    run_through = graphic.get(f"{_STYLE}|run-through", "foreground")
    if run_through not in ("background", "foreground"):
        return None
    represented_properties = {
        *_CHARACTER_IMAGE_GRAPHIC_PROPERTIES,
        f"{_STYLE}|run-through",
    }
    extra_properties = set(graphic) - represented_properties
    if not extra_properties <= _CHARACTER_IMAGE_IGNORED_PROPERTIES:
        return None

    x = _length(_attr(frame, _SVG, "x", ns))
    y = _length(_attr(frame, _SVG, "y", ns))
    width = _length(_attr(frame, _SVG, "width", ns))
    height = _length(_attr(frame, _SVG, "height", ns))
    if (
        x is None
        or y is None
        or width is None
        or height is None
        or width <= 0.0
        or height <= 0.0
    ):
        return None

    z_value = _attr(frame, _DRAW, "z-index", ns)
    try:
        z = None if z_value is None else int(z_value)
    except ValueError:
        return None
    wrap: Literal["square"] | None = (
        "square" if wrap_raw in ("parallel", "dynamic") else None
    )
    return (
        ImageAnchor(
            behind=run_through == "background",
            offset_x_px=x,
            offset_y_px=y,
            rel_from_h="character",
            rel_from_v=vertical_rel,
            z=z,
        ),
        wrap,
        bool(extra_properties),
    )


def _image_frame_image_node(
    frame: XmlNode | str,
    ns: dict[str, str],
) -> XmlNode | None:
    if isinstance(frame, str) or not _is(frame, _DRAW, "frame", ns):
        return None
    frame_children = [
        child
        for child in frame.children
        if not (isinstance(child, str) and not child.strip())
    ]
    image_nodes = [
        child
        for child in frame_children
        if isinstance(child, XmlNode) and _is(child, _DRAW, "image", ns)
    ]
    description_nodes = [
        child
        for child in frame_children
        if isinstance(child, XmlNode) and _is(child, _SVG, "desc", ns)
    ]
    if (
        not image_nodes
        or len(description_nodes) > 1
        or len(image_nodes) + len(description_nodes) != len(frame_children)
    ):
        return None
    if len(image_nodes) == 1:
        return image_nodes[0]
    # LibreOffice stores a vector original plus a raster fallback as sibling
    # draw:image nodes; render the raster one since SVG is not painted.
    for node in image_nodes:
        href = (_attr(node, _XLINK, "href", ns) or "").lower()
        if not href.endswith((".svg", ".svgz", ".emf", ".wmf")):
            return node
    return None


def _image_frame_block(
    frame: XmlNode, ns: dict[str, str], state: _ImportState
) -> tuple[ImageBlock, bool] | None:
    image = _image_frame_image_node(frame, ns)
    if image is None:
        return None
    picture = state.flat_pictures.get(id(image))
    if picture is None:
        href = _attr(image, _XLINK, "href", ns)
        if href is not None and href.startswith("data:"):
            picture = _flat_data_uri_picture(href, state.warnings)
        else:
            picture_path = _safe_picture_path(href or "")
            if picture_path is None:
                return None
            picture = state.pictures.get(picture_path)
    if picture is None:
        return None

    data, mime = picture
    declared_mime = _attr(image, _DRAW, "mime-type", ns)
    if declared_mime and declared_mime != mime:
        state.warnings.add(
            "odt-image-mime-mismatch",
            "The embedded image MIME type did not match its file data.",
        )
    width = _length(_attr(frame, _SVG, "width", ns))
    height = _length(_attr(frame, _SVG, "height", ns))
    width_px = max(1.0, width if width is not None else 96.0)
    height_px = max(1.0, height if height is not None else 96.0)
    anchor_type = _attr(frame, _TEXT, "anchor-type", ns)
    anchor: ImageAnchor | None = None
    wrap: Literal["square"] | None = None
    unsupported_formatting = False
    if anchor_type == "page":
        mapped_page = _page_image_anchor(frame, image, ns, state)
        if mapped_page is None:
            state.warnings.add(
                "odt-image-anchor-flattened",
                "Floating image placement was imported as an inline image.",
            )
        else:
            anchor, wrap = mapped_page
    elif anchor_type == "paragraph":
        mapped_para = _paragraph_image_anchor(frame, image, ns, state)
        if mapped_para is None:
            state.warnings.add(
                "odt-image-anchor-flattened",
                "Floating image placement was imported as an inline image.",
            )
        else:
            anchor, wrap, unsupported_formatting = mapped_para
    elif anchor_type == "char":
        mapped = _character_image_anchor(frame, image, ns, state)
        if mapped is None:
            state.warnings.add(
                "odt-image-anchor-flattened",
                "Floating image placement was imported as an inline image.",
            )
        else:
            anchor, wrap, unsupported_formatting = mapped
    elif anchor_type not in (None, "as-char"):
        state.warnings.add(
            "odt-image-anchor-flattened",
            "Floating image placement was imported as an inline image.",
        )

    source = (
        state.media_collector.add(data, mime)
        if state.media_collector is not None
        else f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
    )
    return (
        ImageBlock(
            id=state.next_id("image"),
            revision=0,
            src=source,
            width_px=width_px,
            height_px=height_px,
            align="left",
            media_id=media_id_for_bytes(data),
            wrap=wrap,
            anchor=anchor,
        ),
        unsupported_formatting,
    )


def _is_simple_as_char_image_frame(frame: XmlNode | str, ns: dict[str, str]) -> bool:
    if (
        isinstance(frame, str)
        or not _is(frame, _DRAW, "frame", ns)
        or _attr(frame, _TEXT, "anchor-type", ns) != "as-char"
    ):
        return False
    return _image_frame_image_node(frame, ns) is not None
