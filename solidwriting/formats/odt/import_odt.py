# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Import the supported ODT/OTT package or flat FODT XML document without an external converter."""

from __future__ import annotations

import base64
import binascii
import io
import math
import re
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
from typing import Final, Literal, cast
from urllib.parse import unquote, urlsplit

from unified_libs.math.math_ast import MathEquation, is_empty_math_row
from unified_libs.math.mathml.parse import parse_mathml
from unified_libs.xml.emitter import stringify_verbatim
from unified_libs.xml.model import XmlNode
from unified_libs.xml.reader import XmlError, parse_strict

from solidwriting.formats.docx.types import (
    ImportError,
    ImportPhase,
    ImportResult,
    MediaCollector,
    WarningSink,
)
from solidwriting.layout.metrics import char_style_to_font
from solidwriting.model.document import (
    SOFT_LINE_BREAK,
    Block,
    CellBorder,
    CellBorders,
    CellMargin,
    CharStyle,
    Document,
    EquationBlock,
    ImageAnchor,
    ImageBlock,
    InlineImage,
    NoteBlock,
    PageMargins,
    ParaBorders,
    Paragraph,
    ParaListRef,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TablePreferredWidth,
    TableRow,
)
from solidwriting.model.lists import ListDefinition, ListLevel, ListNumberFormat
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.model.table_grid import build_table_grid

__all__ = ["is_odt_package", "run_odt_import"]

ODT_MIMETYPE: Final = "application/vnd.oasis.opendocument.text"
ODT_TEMPLATE_MIMETYPE: Final = "application/vnd.oasis.opendocument.text-template"
_ODT_MIMETYPES: Final = frozenset((ODT_MIMETYPE, ODT_TEMPLATE_MIMETYPE))
_FLAT_ODT_MIMETYPES: Final = frozenset(
    (
        ODT_MIMETYPE,
        ODT_TEMPLATE_MIMETYPE,
        "application/vnd.oasis.opendocument.text-flat-xml",
        "application/vnd.oasis.opendocument.text-template-flat-xml",
    )
)
_FLAT_DOCUMENT_TAG_RE = re.compile(rb"<(?:(?:[A-Za-z_][\w.-]*):)?document(?=[\s/>])")
_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
_FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
_XLINK = "http://www.w3.org/1999/xlink"
_SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
_NUMBER_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([a-zA-Z%]*)\s*$")
_MAX_REPEAT = 1024
_MAX_PICTURE_PART_BYTES = 32 * 1024 * 1024
_MAX_PICTURE_TOTAL_BYTES = 128 * 1024 * 1024
_MAX_PICTURE_PARTS = 2048
_MAX_MATH_OBJECT_PART_BYTES = 4 * 1024 * 1024
_MAX_MATH_OBJECT_TOTAL_BYTES = 16 * 1024 * 1024
_MAX_MATH_OBJECT_PARTS = 128
_MATH_OBJECT_NAME_RE = re.compile(r"^Object [1-9][0-9]*$")
_PAGE_IMAGE_FRAME_PROPERTIES = frozenset(
    (
        f"{_DRAW}|name",
        f"{_DRAW}|style-name",
        f"{_DRAW}|z-index",
        f"{_TEXT}|anchor-type",
        f"{_TEXT}|anchor-page-number",
        f"{_SVG}|x",
        f"{_SVG}|y",
        f"{_SVG}|width",
        f"{_SVG}|height",
    )
)
_PAGE_IMAGE_PROPERTIES = frozenset(
    (
        f"{_XLINK}|href",
        f"{_XLINK}|type",
        f"{_XLINK}|show",
        f"{_XLINK}|actuate",
        f"{_DRAW}|mime-type",
    )
)
_PAGE_IMAGE_GRAPHIC_PROPERTIES = {
    f"{_STYLE}|horizontal-pos": "from-left",
    f"{_STYLE}|horizontal-rel": "page",
    f"{_STYLE}|vertical-pos": "from-top",
    f"{_STYLE}|vertical-rel": "page",
    f"{_STYLE}|wrap": "run-through",
}
_CHARACTER_IMAGE_GRAPHIC_PROPERTIES = {
    f"{_STYLE}|horizontal-pos": "from-left",
    f"{_STYLE}|horizontal-rel": "paragraph",
    f"{_STYLE}|vertical-pos": "from-top",
    f"{_STYLE}|vertical-rel": "paragraph",
    f"{_STYLE}|wrap": "run-through",
}
_CHARACTER_PAGE_IMAGE_GRAPHIC_PROPERTIES = {
    **_CHARACTER_IMAGE_GRAPHIC_PROPERTIES,
    f"{_STYLE}|vertical-rel": "page",
}
_CHARACTER_IMAGE_IGNORED_PROPERTIES = frozenset(
    f"{namespace}|{local}"
    for namespace, locals_ in (
        (
            _STYLE,
            (
                "run-through",
                "number-wrapped-paragraphs",
                "mirror",
                "flow-with-text",
                "wrap-contour",
                "background-transparency",
            ),
        ),
        (
            _FO,
            (
                "margin-left",
                "margin-right",
                "margin-top",
                "margin-bottom",
                "padding",
                "border",
                "clip",
                "background-color",
                "background-transparency",
                "wrap-option",
            ),
        ),
        (
            _DRAW,
            (
                "shadow-offset-x",
                "shadow-offset-y",
                "start-line-spacing-horizontal",
                "start-line-spacing-vertical",
                "end-line-spacing-horizontal",
                "end-line-spacing-vertical",
                "fill-color",
                "luminance",
                "contrast",
                "red",
                "green",
                "blue",
                "gamma",
                "color-inversion",
                "image-opacity",
                "color-mode",
            ),
        ),
        (
            _SVG,
            (
                "x",
                "y",
                "stroke-color",
            ),
        ),
        (_TEXT, ("anchor-type",)),
    )
    for local in locals_
)


@dataclass(frozen=True, slots=True)
class _Style:
    family: str
    parent: str | None
    text: dict[str, str]
    paragraph: dict[str, str]
    cell: dict[str, str] = field(default_factory=dict)
    graphic: dict[str, str] = field(default_factory=dict)
    row: dict[str, str] = field(default_factory=dict)
    column: dict[str, str] = field(default_factory=dict)
    table: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class _ImportState:
    styles: dict[tuple[str, str], _Style]
    defaults: dict[str, _Style]
    warnings: WarningSink
    media_collector: MediaCollector | None = None
    serial: int = 0
    pictures: dict[str, tuple[bytes, str]] = field(default_factory=dict)
    flat_pictures: dict[int, tuple[bytes, str]] = field(default_factory=dict)
    math_objects: dict[str, MathEquation] = field(default_factory=dict)
    flat_math_objects: dict[int, MathEquation] = field(default_factory=dict)
    list_styles: dict[str, ListDefinition | None] = field(default_factory=dict)
    font_faces: dict[str, str] = field(default_factory=dict)
    lists: dict[str, ListDefinition] = field(default_factory=dict)
    last_list_by_style: dict[str, str] = field(default_factory=dict)
    lists_by_xml_id: dict[str, str] = field(default_factory=dict)
    footnotes: dict[str, tuple[NoteBlock, ...]] = field(default_factory=dict)
    endnotes: dict[str, tuple[NoteBlock, ...]] = field(default_factory=dict)
    note_depth: int = 0
    cell_text_props: dict[str, str] | None = None

    def next_id(self, prefix: str) -> str:
        self.serial += 1
        return f"odt-{prefix}-{self.serial}"


def _strip_xml_prefix(data: bytes) -> bytes:
    return data.lstrip(b"\xef\xbb\xbf \t\r\n")


def is_odt_package(data: bytes) -> bool:
    """Return whether the bytes are an ODT/OTT ZIP package or a flat FODT XML document."""
    head = _strip_xml_prefix(data[:8192])
    if head.startswith(b"<"):
        if _FLAT_DOCUMENT_TAG_RE.search(head) is None:
            return False
        if b"mimetype=" in head:
            return b"opendocument.text" in head
        return (
            b"opendocument:xmlns:office:1.0" in head
            or b"urn:oasis:names:tc:opendocument:xmlns:office:1.0" in head
        )
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            mime = archive.read("mimetype").decode("ascii").strip()
            return mime in _ODT_MIMETYPES
    except (OSError, KeyError, RuntimeError, UnicodeDecodeError, zipfile.BadZipFile):
        return False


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


def _read_picture_parts(
    archive: zipfile.ZipFile, warnings: WarningSink
) -> dict[str, tuple[bytes, str]]:
    """Read bounded, recognized image files stored under Pictures/."""
    pictures: dict[str, tuple[bytes, str]] = {}
    total_bytes = 0
    count = 0
    for info in archive.infolist():
        path = _safe_picture_path(info.filename)
        if path is None or info.is_dir() or path in pictures:
            continue
        count += 1
        if count > _MAX_PICTURE_PARTS:
            warnings.add(
                "odt-image-limit",
                "Too many embedded images; remaining images were skipped.",
            )
            break
        if info.file_size <= 0 or info.file_size > _MAX_PICTURE_PART_BYTES:
            warnings.add(
                "odt-image-limit",
                f"Embedded image {path!r} exceeded the per-image size limit.",
            )
            continue
        if total_bytes + info.file_size > _MAX_PICTURE_TOTAL_BYTES:
            warnings.add(
                "odt-image-limit",
                "Embedded images exceeded the total size limit.",
            )
            continue
        try:
            data = archive.read(info)
        except (OSError, RuntimeError, zipfile.BadZipFile):
            warnings.add(
                "odt-image-read-failed",
                f"Could not read embedded image {path!r}.",
            )
            continue
        mime = _picture_mime(data)
        if mime is None:
            continue
        pictures[path] = (data, mime)
        total_bytes += len(data)
    return pictures


def _safe_math_object_path(href: str) -> str | None:
    """Return the content part for a safe, package-local ODF object reference."""
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return None
    decoded = unquote(parsed.path)
    if not decoded or decoded.startswith("/") or "\\" in decoded or "\x00" in decoded:
        return None
    parts = decoded.split("/")
    if any(part == ".." for part in parts):
        return None
    normalized = tuple(part for part in parts if part not in ("", "."))
    if len(normalized) == 1 and _MATH_OBJECT_NAME_RE.fullmatch(normalized[0]):
        return f"{normalized[0]}/content.xml"
    if (
        len(normalized) == 2
        and _MATH_OBJECT_NAME_RE.fullmatch(normalized[0])
        and normalized[1] == "content.xml"
    ):
        return f"{normalized[0]}/content.xml"
    return None


def _read_math_object_parts(
    archive: zipfile.ZipFile,
    content_root: XmlNode,
    ns: dict[str, str],
    warnings: WarningSink,
) -> dict[str, MathEquation]:
    """Read bounded MathML parts referenced by draw:object elements."""
    references: list[str] = []
    too_many_references = False
    for node in _descendants(content_root, _DRAW, "object", ns):
        href = _attr(node, _XLINK, "href", ns)
        if href is not None:
            if len(references) < _MAX_MATH_OBJECT_PARTS:
                references.append(href)
            else:
                too_many_references = True

    if too_many_references:
        warnings.add(
            "odt-math-object-limit",
            "Too many embedded math objects; remaining objects were skipped.",
        )

    infos_by_name: dict[str, list[zipfile.ZipInfo]] = {}
    for info in archive.infolist():
        infos_by_name.setdefault(info.filename, []).append(info)
    math_objects: dict[str, MathEquation] = {}
    seen_paths: set[str] = set()
    total_bytes = 0
    for href in references:
        path = _safe_math_object_path(href)
        if path is None:
            warnings.add(
                "odt-math-object-skipped",
                "An embedded math object did not use a safe package-local path.",
            )
            continue
        if path in seen_paths:
            continue
        seen_paths.add(path)
        infos = infos_by_name.get(path, [])
        if len(infos) != 1:
            warnings.add(
                "odt-math-object-skipped",
                "An embedded math object part was missing or ambiguous.",
            )
            continue
        info = infos[0]
        if (
            info.is_dir()
            or info.file_size <= 0
            or info.file_size > _MAX_MATH_OBJECT_PART_BYTES
        ):
            warnings.add(
                "odt-math-object-limit",
                "An embedded math object exceeded the per-part size limit.",
            )
            continue
        if total_bytes + info.file_size > _MAX_MATH_OBJECT_TOTAL_BYTES:
            warnings.add(
                "odt-math-object-limit",
                "Embedded math objects exceeded the total size limit.",
            )
            continue
        try:
            with archive.open(info) as stream:
                object_bytes = stream.read(_MAX_MATH_OBJECT_PART_BYTES + 1)
        except (OSError, RuntimeError, zipfile.BadZipFile):
            warnings.add(
                "odt-math-object-skipped",
                "An embedded math object could not be read.",
            )
            continue
        if len(object_bytes) != info.file_size:
            warnings.add(
                "odt-math-object-limit",
                "An embedded math object did not match its declared part size.",
            )
            continue
        total_bytes += len(object_bytes)
        try:
            xml = object_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            warnings.add(
                "odt-math-object-skipped",
                "An embedded math object was not valid UTF-8.",
            )
            continue
        equation = parse_mathml(xml)
        if is_empty_math_row(equation.root):
            warnings.add(
                "odt-math-object-skipped",
                "An embedded math object contained no supported equation content.",
            )
            continue
        math_objects[path] = equation
    return math_objects


def _max_base64_length(byte_limit: int) -> int:
    return ((byte_limit + 2) // 3) * 4 + 4


def _read_flat_picture_nodes(
    root: XmlNode,
    ns: dict[str, str],
    warnings: WarningSink,
) -> dict[int, tuple[bytes, str]]:
    """Read bounded base64 pictures embedded in flat FODT draw:image elements."""
    pictures: dict[int, tuple[bytes, str]] = {}
    total_bytes = 0
    count = 0
    for image in _descendants(root, _DRAW, "image", ns):
        binary_nodes = [
            child
            for child in _elements(image.children)
            if _is(child, _OFFICE, "binary-data", ns)
        ]
        if not binary_nodes:
            continue
        if len(binary_nodes) != 1 or any(
            isinstance(child, XmlNode) for child in binary_nodes[0].children
        ):
            warnings.add(
                "odt-image-read-failed",
                "An embedded flat ODT image could not be decoded.",
            )
            continue
        count += 1
        if count > _MAX_PICTURE_PARTS:
            warnings.add(
                "odt-image-limit",
                "Too many embedded images; remaining images were skipped.",
            )
            break
        encoded = "".join(
            child for child in binary_nodes[0].children if isinstance(child, str)
        )
        compact = "".join(encoded.split())
        if not compact or len(compact) > _max_base64_length(_MAX_PICTURE_PART_BYTES):
            warnings.add(
                "odt-image-limit",
                "An embedded image exceeded the per-image size limit.",
            )
            continue
        try:
            data = base64.b64decode(compact, validate=True)
        except (binascii.Error, ValueError):
            warnings.add(
                "odt-image-read-failed",
                "An embedded flat ODT image could not be decoded.",
            )
            continue
        if not data or len(data) > _MAX_PICTURE_PART_BYTES:
            warnings.add(
                "odt-image-limit",
                "An embedded image exceeded the per-image size limit.",
            )
            continue
        if total_bytes + len(data) > _MAX_PICTURE_TOTAL_BYTES:
            warnings.add(
                "odt-image-limit",
                "Embedded images exceeded the total size limit.",
            )
            continue
        mime = _picture_mime(data)
        if mime is None:
            continue
        pictures[id(image)] = (data, mime)
        total_bytes += len(data)
    return pictures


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


def _read_flat_math_objects(
    root: XmlNode,
    ns: dict[str, str],
    warnings: WarningSink,
) -> dict[int, MathEquation]:
    """Read bounded inline MathML from draw:object elements in flat FODT XML."""
    equations: dict[int, MathEquation] = {}
    total_bytes = 0
    count = 0
    for obj in _descendants(root, _DRAW, "object", ns):
        math_node = next(
            (
                child
                for child in _elements(obj.children)
                if _local(child.tagName) == "math"
            ),
            None,
        )
        if math_node is None:
            continue
        count += 1
        if count > _MAX_MATH_OBJECT_PARTS:
            warnings.add(
                "odt-math-object-limit",
                "Too many embedded math objects; remaining objects were skipped.",
            )
            break
        xml = stringify_verbatim(math_node)
        size = len(xml.encode("utf-8"))
        if size > _MAX_MATH_OBJECT_PART_BYTES:
            warnings.add(
                "odt-math-object-limit",
                "An embedded math object exceeded the per-part size limit.",
            )
            continue
        if total_bytes + size > _MAX_MATH_OBJECT_TOTAL_BYTES:
            warnings.add(
                "odt-math-object-limit",
                "Embedded math objects exceeded the total size limit.",
            )
            continue
        total_bytes += size
        equation = parse_mathml(xml)
        if is_empty_math_row(equation.root):
            warnings.add(
                "odt-math-object-skipped",
                "An embedded math object contained no supported equation content.",
            )
            continue
        equations[id(obj)] = equation
    return equations


def run_odt_import(
    data: bytes,
    on_progress: Callable[[ImportPhase, float], None] | None = None,
    media_collector: MediaCollector | None = None,
) -> ImportResult:
    """Map an ODT/OTT package or flat FODT XML's text, styles, tables and layout."""
    warnings = WarningSink()

    def progress(phase: ImportPhase, value: float) -> None:
        if on_progress is not None:
            on_progress(phase, value)

    progress("unzip", 0)
    is_flat = _strip_xml_prefix(data[:4096]).startswith(b"<")
    content_root: XmlNode | None
    styles_root: XmlNode | None = None
    styles_bytes: bytes | None = None
    settings_bytes: bytes | None = None
    namespaces: dict[str, str]
    pictures: dict[str, tuple[bytes, str]] = {}
    flat_pictures: dict[int, tuple[bytes, str]] = {}
    math_objects: dict[str, MathEquation] = {}
    flat_math_objects: dict[int, MathEquation] = {}
    if is_flat:
        try:
            flat_xml = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ImportError(
                "MALFORMED_XML", f"Flat ODT XML is not valid UTF-8: {exc}"
            ) from None
        flat_roots = _parse_xml(flat_xml, "flat ODT document", warnings)
        content_root = _first_node(flat_roots)
        if content_root is None or _local(content_root.tagName) != "document":
            raise ImportError(
                "NO_DOCUMENT_PART", "Flat ODT XML has no office:document root."
            )
        namespaces = _namespaces(content_root)
        if not _in_namespace(content_root, _OFFICE, namespaces):
            raise ImportError(
                "NO_DOCUMENT_PART", "Flat ODT XML has no office:document root."
            )
        mimetype = _attr(content_root, _OFFICE, "mimetype", namespaces)
        if mimetype is not None and mimetype not in _FLAT_ODT_MIMETYPES:
            raise ImportError(
                "NOT_ZIP", "The package is not an OpenDocument Text file."
            )
        flat_pictures = _read_flat_picture_nodes(content_root, namespaces, warnings)
        flat_math_objects = _read_flat_math_objects(content_root, namespaces, warnings)
    else:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if (
                    archive.read("mimetype").decode("ascii").strip()
                    not in _ODT_MIMETYPES
                ):
                    raise ImportError(
                        "NOT_ZIP", "The package is not an OpenDocument Text file."
                    )
                content_xml = archive.read("content.xml").decode("utf-8")
                content_roots = _parse_xml(content_xml, "content.xml", warnings)
                content_root = _first_node(content_roots)
                if (
                    content_root is None
                    or _local(content_root.tagName) != "document-content"
                ):
                    raise ImportError(
                        "NO_DOCUMENT_PART",
                        "ODT content.xml has no document-content root.",
                    )
                namespaces = _namespaces(content_root)
                math_objects = _read_math_object_parts(
                    archive, content_root, namespaces, warnings
                )
                try:
                    styles_bytes = archive.read("styles.xml")
                except KeyError:
                    styles_bytes = None
                try:
                    settings_bytes = archive.read("settings.xml")
                except KeyError:
                    settings_bytes = None
                pictures = _read_picture_parts(archive, warnings)
        except ImportError:
            raise
        except (
            OSError,
            KeyError,
            RuntimeError,
            UnicodeDecodeError,
            zipfile.BadZipFile,
        ) as exc:
            raise ImportError(
                "NO_DOCUMENT_PART", f"ODT package is incomplete: {exc}"
            ) from None
    if content_root is None:
        raise ImportError("NO_DOCUMENT_PART", "ODT document has no root element.")
    progress("unzip", 1)

    if styles_bytes is not None:
        try:
            styles_xml = styles_bytes.decode("utf-8")
        except UnicodeDecodeError:
            warnings.add("odt-invalid-styles", "The styles.xml part is not valid UTF-8.")
        else:
            style_roots = _parse_xml(styles_xml, "styles.xml", warnings)
            styles_root = _first_node(style_roots)

    progress("styles", 0)
    style_defs: dict[tuple[str, str], _Style] = {}
    defaults: dict[str, _Style] = {}
    list_styles: dict[str, ListDefinition | None] = {}
    font_faces: dict[str, str] = {}
    if styles_root is not None:
        style_ns = _namespaces(styles_root)
        _collect_font_faces(styles_root, style_ns, font_faces)
        _collect_styles(styles_root, style_ns, style_defs, defaults)
        _collect_list_styles(styles_root, style_ns, list_styles)
    _collect_font_faces(content_root, namespaces, font_faces)
    _collect_styles(content_root, namespaces, style_defs, defaults)
    _collect_list_styles(content_root, namespaces, list_styles)
    progress("styles", 1)

    progress("parse", 0)
    body = _find_descendant(content_root, _OFFICE, "body", namespaces)
    office_text = (
        None if body is None else _find_child(body, _OFFICE, "text", namespaces)
    )
    if office_text is None:
        raise ImportError("NO_DOCUMENT_PART", "ODT content.xml has no office:text body.")

    state = _ImportState(
        style_defs,
        defaults,
        warnings,
        media_collector=media_collector,
        pictures=pictures,
        flat_pictures=flat_pictures,
        math_objects=math_objects,
        flat_math_objects=flat_math_objects,
        list_styles=list_styles,
        font_faces=font_faces,
    )
    blocks = _parse_blocks(office_text.children, namespaces, state)
    layout_root = content_root if is_flat else styles_root
    section = _parse_page_section(layout_root)

    if layout_root is not None:
        style_ns = _namespaces(layout_root)
        master_pages = list(_descendants(layout_root, _STYLE, "master-page", style_ns))
        master = master_pages[0] if master_pages else None
        if master is not None:
            def _band(
                mp: XmlNode, local: str
            ) -> tuple[Block, ...] | None:
                el = _find_child(mp, _STYLE, local, style_ns)
                if el is None or _attr(el, _STYLE, "display", style_ns) == "false":
                    return None
                return _parse_blocks(el.children, style_ns, state)

            next_name = _attr(master, _STYLE, "next-style-name", style_ns)
            next_master = (
                next(
                    (
                        mp
                        for mp in master_pages
                        if mp is not master
                        and _attr(mp, _STYLE, "name", style_ns) == next_name
                    ),
                    None,
                )
                if next_name
                else None
            )
            if next_master is not None:
                header_first = _band(master, "header")
                footer_first = _band(master, "footer")
                header = _band(next_master, "header")
                footer = _band(next_master, "footer")
                header_even = _band(next_master, "header-left")
                footer_even = _band(next_master, "footer-left")
            else:
                header = _band(master, "header")
                footer = _band(master, "footer")
                header_first = _band(master, "header-first")
                footer_first = _band(master, "footer-first")
                header_even = _band(master, "header-left")
                footer_even = _band(master, "footer-left")
            section = replace(
                section,
                header=header if header is not None else section.header,
                footer=footer if footer is not None else section.footer,
                header_first=(
                    header_first if header_first is not None else section.header_first
                ),
                footer_first=(
                    footer_first if footer_first is not None else section.footer_first
                ),
                header_even=(
                    header_even if header_even is not None else section.header_even
                ),
                footer_even=(
                    footer_even if footer_even is not None else section.footer_even
                ),
            )
    additive_para_spacing = _odt_additive_paragraph_spacing(settings_bytes)
    progress("parse", 1)
    progress("map", 1)
    return ImportResult(
        doc=Document(
            section=section,
            blocks=blocks,
            lists=state.lists or None,
            footnotes=state.footnotes or None,
            endnotes=state.endnotes or None,
            # ODF paragraph margins are additive unless LibreOffice's
            # settings.xml sets AddParaTableSpacing=false (Word-collapsed).
            compat_do_not_use_html_paragraph_auto_spacing=additive_para_spacing,
        ),
        warnings=tuple(warnings.list),
        media_urls=(),
        media=(),
    )


def _odt_additive_paragraph_spacing(settings_bytes: bytes | None) -> bool:
    """Return False when ODT settings.xml sets AddParaTableSpacing=false."""
    if not settings_bytes:
        return True
    try:
        text = settings_bytes.decode("utf-8", errors="ignore")
    except Exception:
        return True
    match = re.search(
        r'<[^>\s]*config-item\b[^>]*name="AddParaTableSpacing"[^>]*>([^<]+)<',
        text,
    )
    if match is not None and match.group(1).strip().lower() == "false":
        return False
    return True


def _parse_xml(
    text: str, part: str, warnings: WarningSink | None = None
) -> list[XmlNode | str]:
    try:
        return parse_strict(text)
    except XmlError as exc:
        message = f"Malformed {part}: {exc}"
        if warnings is not None:
            warnings.add(f"odt-malformed-{part}", message)
        raise ImportError("MALFORMED_XML", message) from None


def _first_node(nodes: Iterable[XmlNode | str]) -> XmlNode | None:
    return next(
        (
            node
            for node in nodes
            if isinstance(node, XmlNode) and not node.tagName.startswith("?")
        ),
        None,
    )


def _local(name: str) -> str:
    return name.rsplit(":", 1)[-1]


def _namespaces(root: XmlNode) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in root.attributes.items():
        if name == "xmlns":
            out[""] = value
        elif name.startswith("xmlns:"):
            out[name.split(":", 1)[1]] = value
    return out


def _is(node: XmlNode | str, namespace: str, local: str, ns: dict[str, str]) -> bool:
    if not isinstance(node, XmlNode):
        return False
    prefix, sep, name = node.tagName.partition(":")
    return (ns.get(prefix if sep else "") == namespace) and (
        name if sep else prefix
    ) == local


def _in_namespace(node: XmlNode | str, namespace: str, ns: dict[str, str]) -> bool:
    if not isinstance(node, XmlNode):
        return False
    prefix, sep, _ = node.tagName.partition(":")
    return ns.get(prefix if sep else "") == namespace


def _attr(
    node: XmlNode,
    namespace: str,
    local: str,
    ns: dict[str, str],
) -> str | None:
    for name, value in node.attributes.items():
        prefix, sep, attr_name = name.partition(":")
        if (ns.get(prefix if sep else "") == namespace) and (
            attr_name if sep else prefix
        ) == local:
            return value
    return None


def _elements(nodes: Iterable[XmlNode | str]) -> Iterator[XmlNode]:
    return (node for node in nodes if isinstance(node, XmlNode))


def _find_child(
    node: XmlNode, namespace: str, local: str, ns: dict[str, str]
) -> XmlNode | None:
    return next(
        (
            child
            for child in _elements(node.children)
            if _is(child, namespace, local, ns)
        ),
        None,
    )


def _find_descendant(
    node: XmlNode, namespace: str, local: str, ns: dict[str, str]
) -> XmlNode | None:
    for child in _elements(node.children):
        if _is(child, namespace, local, ns):
            return child
        found = _find_descendant(child, namespace, local, ns)
        if found is not None:
            return found
    return None


def _descendants(
    node: XmlNode, namespace: str, local: str, ns: dict[str, str]
) -> Iterator[XmlNode]:
    for child in _elements(node.children):
        if _is(child, namespace, local, ns):
            yield child
        yield from _descendants(child, namespace, local, ns)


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
        )


def _collect_list_styles(
    root: XmlNode,
    ns: dict[str, str],
    list_styles: dict[str, ListDefinition | None],
) -> None:
    """Collect the single-level ODF list-style subset by its part-local name."""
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
        levels = tuple(
            child
            for child in _elements(node.children)
            if _is(child, _TEXT, "list-level-style-bullet", ns)
            or _is(child, _TEXT, "list-level-style-number", ns)
        )
        level_one = tuple(
            child
            for child in levels
            if _attr(child, _TEXT, "level", ns) == "1"
        )
        if len(level_one) != 1:
            list_styles[name] = None
            continue

        node_level = level_one[0]
        bullet = _is(node_level, _TEXT, "list-level-style-bullet", ns)
        if bullet:
            list_format: ListNumberFormat = "bullet"
            bullet_char = _attr(node_level, _TEXT, "bullet-char", ns) or "•"
            text = ""
            start = 1
        else:
            format_value = _attr(node_level, _STYLE, "num-format", ns)
            list_format = number_formats.get(format_value or "", "decimal")
            if format_value not in number_formats:
                list_styles[name] = None
                continue
            bullet_char = None
            prefix = _attr(node_level, _STYLE, "num-prefix", ns) or ""
            suffix = _attr(node_level, _STYLE, "num-suffix", ns) or ""
            text = f"{prefix}%1{suffix}"
            try:
                start = max(
                    1, int(_attr(node_level, _TEXT, "start-value", ns) or "1")
                )
            except ValueError:
                start = 1

        properties = _find_child(node_level, _STYLE, "list-level-properties", ns)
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
        list_styles[name] = ListDefinition(
            id=name,
            levels=(
                ListLevel(
                    format=list_format,
                    text=text,
                    indent_left_px=24.0 if space_before is None else space_before,
                    hanging_px=(
                        (18.0 if bullet else 22.0)
                        if min_label_width is None
                        else min_label_width
                    ),
                    start=start,
                    bullet_char=bullet_char,
                ),
            ),
        )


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
        # In ODF/LibreOffice Writer, proportional fo:line-height (>100%) adds
        # extra leading below the glyphs rather than splitting it above/below.
        text_alignment=("top" if line_rule is None and line_height > 1.0 else None),
    )


def _paragraph(
    node: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
    *,
    ignore_drawings: bool = False,
    allow_inline_images: bool = True,
) -> Paragraph:
    is_heading = _is(node, _TEXT, "h", ns)
    style_name = _attr(node, _TEXT, "style-name", ns)
    resolved = _resolved_style(style_name, "paragraph", state)
    level_text = _attr(node, _TEXT, "outline-level", ns) if is_heading else None
    try:
        outline = None if level_text is None else max(0, int(level_text) - 1)
    except ValueError:
        outline = None
    para_style = _para_style(resolved.paragraph, outline, state.warnings)
    base_char = CharStyle(
        font_family="Times New Roman, serif",
        font_size_px=16.0,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    if state.cell_text_props:
        default_para = state.defaults.get("paragraph", _Style("paragraph", None, {}, {}))
        own_para_text = (
            {
                k: v
                for k, v in resolved.text.items()
                if default_para.text.get(k) != v
            }
            if style_name is not None
            else {}
        )
        effective_text = {**default_para.text, **state.cell_text_props, **own_para_text}
        base_char = _char_style(
            base_char, effective_text, font_faces=state.font_faces
        )
    else:
        base_char = _char_style(
            base_char, resolved.text, font_faces=state.font_faces
        )
    runs: list[tuple[str, CharStyle]] = []

    def append_text(value: str, style: CharStyle) -> None:
        if not value:
            return
        if runs and runs[-1][1] == style:
            previous, _ = runs[-1]
            runs[-1] = (previous + value, style)
        else:
            runs.append((value, style))

    def visit(child: XmlNode | str, current: CharStyle) -> None:
        if isinstance(child, str):
            if child.strip() or not child.isspace():
                append_text(child, current)
            return
        if _is(child, _TEXT, "s", ns):
            count_value = _attr(child, _TEXT, "c", ns)
            try:
                count = min(_MAX_REPEAT, max(1, int(count_value or "1")))
            except ValueError:
                count = 1
            append_text(" " * count, current)
            if count == _MAX_REPEAT and count_value not in (None, str(_MAX_REPEAT)):
                state.warnings.add(
                    "odt-repeat-limit",
                    "An excessive repeated text-space count was capped.",
                )
            return
        if _is(child, _TEXT, "tab", ns):
            append_text("\t", current)
            return
        if _is(child, _TEXT, "line-break", ns):
            append_text(SOFT_LINE_BREAK, current)
            return
        if allow_inline_images and _is_simple_as_char_image_frame(child, ns):
            parsed_image = _image_frame_block(child, ns, state)
            if parsed_image is None:
                state.warnings.add(
                    "odt-drawing-skipped",
                    "Embedded ODT images or objects are not yet imported.",
                )
            else:
                image, unsupported_formatting = parsed_image
                if unsupported_formatting:
                    state.warnings.add(
                        "odt-image-format-flattened",
                        "Some ODT image filters, margins, padding, or frame formatting "
                        "were not represented.",
                    )
                inline_image = InlineImage(
                    src=image.src,
                    width_px=image.width_px,
                    height_px=image.height_px,
                    media_id=image.media_id,
                    external_src=image.external_src,
                    svg_src=image.svg_src,
                    svg_media_id=image.svg_media_id,
                    crop=image.crop,
                    rotation=image.rotation,
                    drawing_id=image.drawing_id,
                )
                append_text(
                    "\uFFFC",
                    replace(current, inline_image=inline_image),
                )
            return
        if _in_namespace(child, _DRAW, ns):
            if not ignore_drawings:
                state.warnings.add(
                    "odt-drawing-skipped",
                    "Embedded ODT images or objects are not yet imported.",
                )
            return
        if _is(child, _TEXT, "note", ns):
            if state.note_depth:
                state.warnings.add(
                    "odt-nested-notes-flattened",
                    "Notes nested inside note bodies were imported as plain text.",
                )
                citation = _find_child(child, _TEXT, "note-citation", ns)
                append_text("" if citation is None else _node_text(citation, ns), current)
                return
            marker = _note_marker(child, current, ns, state)
            if marker is None:
                citation = _find_child(child, _TEXT, "note-citation", ns)
                append_text("" if citation is None else _node_text(citation, ns), current)
            else:
                marker_text, marker_style = marker
                if marker_text:
                    runs.append((marker_text, marker_style))
            return
        next_style = current
        if _is(child, _TEXT, "span", ns):
            span_name = _attr(child, _TEXT, "style-name", ns)
            span_props = _resolved_style(span_name, "text", state).text
            next_style = _char_style(current, span_props, font_faces=state.font_faces)
        elif _is(child, _TEXT, "a", ns):
            href = _attr(child, _XLINK, "href", ns)
            next_style = replace(current, link=href)
        for nested in child.children:
            visit(nested, next_style)

    for child in node.children:
        visit(child, base_char)
    if not runs:
        runs.append(("", base_char))
        if para_style.line_rule is None and base_char.font_size_px != 16.0:
            para_style = replace(
                para_style,
                line_rule="exact",
                line_height_px=round(
                    base_char.font_size_px * 1.15 * para_style.line_height, 4
                ),
            )
    return Paragraph(
        id=state.next_id("p"),
        revision=0,
        runs=tuple(Run(text, style) for text, style in runs),
        style=para_style,
    )


def _node_text(node: XmlNode, ns: dict[str, str]) -> str:
    """Return visible text from a small inline ODF node such as note citation."""
    out: list[str] = []

    def visit(child: XmlNode | str) -> None:
        if isinstance(child, str):
            out.append(child)
            return
        if _is(child, _TEXT, "s", ns):
            count_value = _attr(child, _TEXT, "c", ns)
            try:
                count = min(_MAX_REPEAT, max(1, int(count_value or "1")))
            except ValueError:
                count = 1
            out.append(" " * count)
        elif _is(child, _TEXT, "tab", ns):
            out.append("\t")
        elif _is(child, _TEXT, "line-break", ns):
            out.append("\n")
        else:
            for nested in child.children:
                visit(nested)

    for child in node.children:
        visit(child)
    return "".join(out)


def _note_marker(
    node: XmlNode,
    current: CharStyle,
    ns: dict[str, str],
    state: _ImportState,
) -> tuple[str, CharStyle] | None:
    note_class = _attr(node, _TEXT, "note-class", ns)
    note_id = _attr(node, _TEXT, "id", ns)
    if note_class not in ("footnote", "endnote") or not note_id:
        state.warnings.add(
            "odt-notes-skipped",
            "An ODT note without a supported class and ID was not imported.",
        )
        return None

    prefix = "fn" if note_class == "footnote" else "en"
    reference_id = f"{prefix}{note_id}"
    notes = state.footnotes if note_class == "footnote" else state.endnotes
    if reference_id not in notes:
        body = _find_child(node, _TEXT, "note-body", ns)
        if body is None:
            state.warnings.add(
                "odt-note-body-missing",
                "An ODT note reference has no note body.",
            )
            return None
        state.note_depth += 1
        try:
            note_blocks = _parse_blocks(body.children, ns, state)
        finally:
            state.note_depth -= 1
        paragraphs = tuple(
            block for block in note_blocks if isinstance(block, Paragraph)
        )
        if len(paragraphs) < len(note_blocks):
            state.warnings.add(
                "odt-note-content-flattened",
                "Non-paragraph content in an ODT note body was omitted.",
            )
        notes[reference_id] = paragraphs

    citation = _find_child(node, _TEXT, "note-citation", ns)
    marker_text = "" if citation is None else _node_text(citation, ns)
    if not marker_text:
        marker_text = str(len(notes))
    marker_style = replace(
        current,
        footnote_ref=reference_id if note_class == "footnote" else None,
        endnote_ref=reference_id if note_class == "endnote" else None,
        vertical_align="super",
    )
    return marker_text, marker_style


def _only_known_attributes(
    node: XmlNode, ns: dict[str, str], allowed: frozenset[str]
) -> bool:
    for name in node.attributes:
        prefix, sep, local = name.partition(":")
        namespace = ns.get(prefix if sep else "")
        key = f"{namespace}|{local if sep else prefix}"
        if namespace is None or key not in allowed:
            return False
    return True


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
    allowed_keys = {*required_pos, wrap_key, run_through_key}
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
    width = _length(_attr(frame, _SVG, "width", ns))
    height = _length(_attr(frame, _SVG, "height", ns))
    if x is None or y is None or width is None or height is None:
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
) -> tuple[ImageAnchor, bool] | None:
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
    if all(
        graphic.get(key) == value
        for key, value in _CHARACTER_IMAGE_GRAPHIC_PROPERTIES.items()
    ):
        vertical_rel: Literal["paragraph", "page"] = "paragraph"
    elif all(
        graphic.get(key) == value
        for key, value in _CHARACTER_PAGE_IMAGE_GRAPHIC_PROPERTIES.items()
    ):
        vertical_rel = "page"
    else:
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
    return (
        ImageAnchor(
            behind=run_through == "background",
            offset_x_px=x,
            offset_y_px=y,
            rel_from_h="character",
            rel_from_v=vertical_rel,
            z=z,
        ),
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
            anchor, unsupported_formatting = mapped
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


def _image_only_paragraph(
    node: XmlNode, ns: dict[str, str], state: _ImportState
) -> ImageBlock | Paragraph | None:
    """Map a paragraph containing only one safe image frame."""
    frames = [
        child
        for child in node.children
        if isinstance(child, XmlNode) and _is(child, _DRAW, "frame", ns)
    ]
    if len(frames) != 1:
        return None
    frame = frames[0]
    for child in node.children:
        if child is frame:
            continue
        if isinstance(child, str) and not child.strip():
            continue
        return None

    if _is_simple_as_char_image_frame(frame, ns):
        paragraph = _paragraph(node, ns, state)
        if (
            len(paragraph.runs) != 1
            or paragraph.runs[0].text != "\uFFFC"
            or paragraph.runs[0].style.inline_image is None
        ):
            return None

        graphic_name = _attr(frame, _DRAW, "style-name", ns)
        graphic = _resolved_style(graphic_name, "graphic", state).graphic
        vertical_position = _property(graphic, _STYLE, "vertical-pos")
        vertical_relative = _property(graphic, _STYLE, "vertical-rel")
        text_alignment: Literal["top", "center", "bottom", "baseline"] | None
        # An as-character image sits on the text baseline. With no explicit
        # vertical position, LibreOffice keeps the image at the top of its
        # line; proportional line spacing adds the extra leading below it.
        # Mapping the default to "bottom" instead pushed the image down by
        # that leading. Explicit top/middle/bottom positions map to the same
        # line alignment so the approximation stays as close as the model can.
        alignment_by_position: dict[
            str | None, Literal["top", "center", "bottom", "baseline"]
        ] = {
            None: "top",
            "top": "top",
            "middle": "center",
            "bottom": "bottom",
            "baseline": "baseline",
        }
        text_alignment = alignment_by_position.get(vertical_position)
        if vertical_relative == "paragraph" and vertical_position not in (
            None,
            "bottom",
        ):
            state.warnings.add(
                "odt-as-char-image-alignment-normalized",
                "Paragraph-relative vertical positioning on an as-char "
                "image was approximated by the image line's vertical alignment.",
            )
        if vertical_position not in (
            None,
            "top",
            "middle",
            "bottom",
            "baseline",
        ):
            state.warnings.add(
                "odt-image-vertical-alignment-unsupported",
                "This ODT inline-image vertical position was not represented.",
            )
        return replace(
            paragraph,
            style=replace(paragraph.style, text_alignment=text_alignment),
        )

    parsed = _image_frame_block(frame, ns, state)
    if parsed is None:
        return None
    image, unsupported_formatting = parsed
    paragraph = _paragraph(
        node,
        ns,
        state,
        ignore_drawings=True,
        allow_inline_images=False,
    )
    align = cast(Literal["left", "center", "right"], paragraph.style.align)
    if align not in ("left", "center", "right"):
        align = "left"
    image = replace(image, align=align)
    if unsupported_formatting:
        state.warnings.add(
            "odt-image-format-flattened",
            "Some ODT image filters, margins, padding, or frame formatting "
            "were not represented.",
        )
    return image


def _word_fitted_text_frame_width(
    body: tuple[Paragraph, ...],
    graphic: dict[str, str],
    width: float,
) -> float | None:
    """Match Word's fitted width for the narrow transparent-label frame subset.

    Word 2024 fits centered, one-line parallel frames with a fully transparent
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


def _word_fitted_empty_text_frame_width(
    body: tuple[Paragraph, ...],
    graphic: dict[str, str],
    width: float,
    fill: ShapeFillNone | ShapeFillSolid,
    stroke: ShapeStrokeNone | ShapeStrokeSolid,
    wrap: str,
) -> float | None:
    """Match Word's observed minimum width for empty white bordered frames."""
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

    # Word 16.0 renders these otherwise wide empty frames at 20.5pt.
    minimum_width = 20.5 * 96 / 72
    if minimum_width >= width:
        return None
    return minimum_width


def _text_frame_shape(
    frame: XmlNode,
    ns: dict[str, str],
    state: _ImportState,
) -> tuple[ShapeBlock, bool] | None:
    """Import a positioned paragraph-relative frame in the supported subset."""
    anchor_type = _attr(frame, _TEXT, "anchor-type", ns)
    if anchor_type not in ("char", "paragraph"):
        return None
    style_name = _attr(frame, _DRAW, "style-name", ns)
    graphic, invalid_inherited_padding = _text_frame_graphic(style_name, state)
    expected = {
        f"{_STYLE}|horizontal-pos": "from-left",
        f"{_STYLE}|horizontal-rel": "paragraph",
        f"{_STYLE}|vertical-pos": "from-top",
        f"{_STYLE}|vertical-rel": "paragraph",
    }
    if any(graphic.get(key) != value for key, value in expected.items()):
        return None
    wrap = graphic.get(f"{_STYLE}|wrap")
    if wrap not in ("run-through", "parallel"):
        return None
    run_through = graphic.get(f"{_STYLE}|run-through", "foreground")
    if run_through not in ("background", "foreground"):
        return None

    frame_children = [
        child
        for child in frame.children
        if not (isinstance(child, str) and not child.strip())
    ]
    if (
        len(frame_children) != 1
        or not isinstance(frame_children[0], XmlNode)
        or not _is(frame_children[0], _DRAW, "text-box", ns)
    ):
        return None
    text_box = frame_children[0]
    text_nodes = [
        child
        for child in text_box.children
        if not (isinstance(child, str) and not child.strip())
    ]
    if not text_nodes or any(
        not isinstance(child, XmlNode)
        or not (_is(child, _TEXT, "p", ns) or _is(child, _TEXT, "h", ns))
        for child in text_nodes
    ):
        return None
    paragraph_nodes = [
        child for child in text_nodes if isinstance(child, XmlNode)
    ]

    x = _length(_attr(frame, _SVG, "x", ns))
    y = _length(_attr(frame, _SVG, "y", ns))
    width = _length(_attr(frame, _SVG, "width", ns))
    height = _length(_attr(frame, _SVG, "height", ns))
    if (
        x is None
        or y is None
        or width is None
        or height is None
        or width <= 0
        or height <= 0
    ):
        return None
    z_value = _attr(frame, _DRAW, "z-index", ns)
    try:
        z = None if z_value is None else int(z_value)
    except ValueError:
        return None

    body = tuple(_paragraph(child, ns, state) for child in paragraph_nodes)
    fill: ShapeFillNone | ShapeFillSolid = ShapeFillNone()
    background = graphic.get(f"{_FO}|background-color")
    transparency = graphic.get(f"{_STYLE}|background-transparency")
    draw_fill = graphic.get(f"{_DRAW}|fill")
    draw_fill_color = graphic.get(f"{_DRAW}|fill-color")
    draw_opacity = graphic.get(f"{_DRAW}|opacity")
    insets, invalid_padding = _text_frame_insets(graphic)
    unsupported_formatting = invalid_padding or invalid_inherited_padding
    if draw_fill == "solid":
        valid_draw_fill = (
            draw_fill_color is not None
            and re.fullmatch(r"#[0-9a-fA-F]{6}", draw_fill_color) is not None
            and draw_opacity in (None, "100%")
        )
        matching_background = (
            background is None
            or background.lower() == "transparent"
            or (
                draw_fill_color is not None
                and transparency == "0%"
                and background.lower() == draw_fill_color.lower()
            )
        )
        if valid_draw_fill and matching_background:
            assert draw_fill_color is not None
            fill = ShapeFillSolid(color=draw_fill_color)
        else:
            unsupported_formatting = True
    elif draw_fill == "none":
        if draw_fill_color is not None or draw_opacity is not None:
            unsupported_formatting = True
        if background is not None and background.lower() != "transparent":
            if transparency != "100%":
                unsupported_formatting = True
    elif draw_fill is not None:
        unsupported_formatting = True
    elif draw_fill_color is not None or draw_opacity is not None:
        unsupported_formatting = True
    if draw_fill is None and background is not None:
        if background.lower() != "transparent":
            if transparency == "100%":
                pass
            elif (
                transparency == "0%"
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
                "Word's text-fitting behavior; its declared ODF width changed.",
            )
            state.warnings.add(
                "odt-word-text-frame-fill-normalized",
                "A white text frame marked fully transparent was made opaque "
                "to match Word's rendering; the ODF transparency was changed.",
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
            "An empty white bordered text frame was narrowed to Word's "
            "observed minimum width; its declared ODF width changed.",
        )

    supported_graphic_properties = {
        *expected,
        f"{_STYLE}|wrap",
        f"{_STYLE}|run-through",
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
        f"{_STYLE}|number-wrapped-paragraphs",
        f"{_DRAW}|fill",
        f"{_DRAW}|fill-color",
        f"{_DRAW}|opacity",
        f"{_DRAW}|stroke",
    }
    unsupported_formatting |= bool(
        graphic.keys() - supported_graphic_properties
    )
    if any(
        graphic.get(f"{_FO}|{property_name}") is not None
        and _length(graphic[f"{_FO}|{property_name}"]) != 0.0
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
        f"{_DRAW}|z-index",
        f"{_TEXT}|anchor-type",
        f"{_SVG}|x",
        f"{_SVG}|y",
        f"{_SVG}|width",
        f"{_SVG}|height",
    }
    if not _only_known_attributes(frame, ns, frozenset(frame_properties)):
        unsupported_formatting = True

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
                rel_from_h="column" if anchor_type == "paragraph" else "character",
                rel_from_v="paragraph",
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
        "bookmark-start",
        "bookmark-end",
        "reference-mark",
        "reference-mark-start",
        "reference-mark-end",
        "change-start",
        "change-end",
        "soft-page-break",
    }

    def inspect_inline(child: XmlNode | str) -> bool:
        if isinstance(child, str):
            return True
        if _is(child, _DRAW, "frame", ns) or _is(
            child, _DRAW, "custom-shape", ns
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
    mapped_images: list[tuple[ImageBlock, bool]] = []
    unmapped_drawings = 0
    for frame in drawings:
        if _is(frame, _DRAW, "custom-shape", ns):
            parsed_custom_shape = _in_flow_custom_shape(frame, ns, state)
            if parsed_custom_shape is not None:
                mapped_custom_shapes.append(parsed_custom_shape)
                mapped_objects.append(parsed_custom_shape[0])
                continue
            unmapped_drawings += 1
            continue
        parsed_math = _math_object_block(frame, ns, state)
        if parsed_math is not None:
            mapped_objects.append(parsed_math)
            continue
        parsed_shape = _text_frame_shape(frame, ns, state)
        if parsed_shape is not None:
            mapped_text_frames.append(parsed_shape)
            mapped_objects.append(parsed_shape[0])
            continue
        parsed_image = _image_frame_block(frame, ns, state)
        if parsed_image is not None:
            mapped_images.append(parsed_image)
            mapped_objects.append(parsed_image[0])
            continue
        unmapped_drawings += 1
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
    leading_anchored = [
        block
        for block in mapped_objects
        if isinstance(block, (ImageBlock, ShapeBlock))
        and block.anchor is not None
        and block.anchor.rel_from_h != "character"
        and block.anchor.rel_from_v == "paragraph"
    ]
    trailing_objects = [
        block for block in mapped_objects if block not in leading_anchored
    ]
    return (*leading_anchored, anchor_paragraph, *trailing_objects)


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
        elif _is(node, _TEXT, "section", ns) or _is(node, _TEXT, "list-item", ns):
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
            parsed_frame = _text_frame_shape(node, ns, state)
            if parsed_frame is None:
                state.warnings.add(
                    "odt-drawing-skipped",
                    "Embedded ODT images or objects are not yet imported.",
                )
            else:
                shape, unsupported_formatting = parsed_frame
                out.append(shape)
                if unsupported_formatting:
                    state.warnings.add(
                        "odt-text-frame-format-flattened",
                        "Some ODT text-frame margins, padding, or graphic "
                        "formatting were not represented.",
                    )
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
) -> tuple[Block, ...]:
    style_name = _attr(node, _TEXT, "style-name", ns)
    definition = None if style_name is None else state.list_styles.get(style_name)
    if definition is None:
        state.warnings.add(
            "odt-list-style-unsupported",
            "An ODT list without a supported single-level list style was flattened.",
        )
        return _parse_blocks(node.children, ns, state, allow_lists=False)

    continue_num = _attr(node, _TEXT, "continue-numbering", ns)
    continue_id = _attr(node, _TEXT, "continue-list", ns)
    xml_id = node.attributes.get("xml:id")
    list_id: str | None = None
    if continue_id and continue_id in state.lists_by_xml_id:
        list_id = state.lists_by_xml_id[continue_id]
    elif continue_num == "true" and style_name and style_name in state.last_list_by_style:
        list_id = state.last_list_by_style[style_name]
    elif continue_num is not None or continue_id is not None:
        state.warnings.add(
            "odt-list-continuation-flattened",
            "ODT list continuation target was not found and started a new list.",
        )

    if list_id is None:
        list_id = state.next_id("list")
        state.lists[list_id] = replace(definition, id=list_id)
    if style_name:
        state.last_list_by_style[style_name] = list_id
    if xml_id:
        state.lists_by_xml_id[xml_id] = list_id
    reference = ParaListRef(list_id=list_id, level=0)
    out: list[Block] = []
    for item in _elements(node.children):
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
            state.warnings.add(
                "odt-table-column-width-unsupported",
                "A table column declares both absolute and relative widths.",
            )
            return None
        if absolute_text is not None:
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
    }
    if props.keys() - supported:
        warnings.add(
            "odt-table-row-format-unsupported",
            "Some ODT table-row properties are not represented by the model.",
        )

    keep_raw = _property(props, _FO, "keep-together")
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
        f"{_TABLE}|align",
        f"{_TABLE}|border-model",
        f"{_FO}|margin-left",
        f"{_STYLE}|writing-mode",
    }
    border_model = _property(props, _TABLE, "border-model")
    if props.keys() - supported or (
        border_model is not None and border_model.lower() != "collapsing"
    ):
        warnings.add(
            "odt-table-format-unsupported",
            "Some ODT table properties are not represented by the model.",
        )

    width: TablePreferredWidth | None = None
    width_text = _property(props, _STYLE, "width")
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


def _int_attr(node: XmlNode, namespace: str, name: str, ns: dict[str, str]) -> int | None:
    value = _attr(node, namespace, name, ns)
    try:
        return None if value is None else int(value)
    except ValueError:
        return None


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
            # unlike Word's 5.4 pt default horizontal cell margin.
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


def _parse_page_section(
    root: XmlNode | None,
) -> SectionProps:
    width, height = 816.0, 1056.0
    margins = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)
    header_distance = footer_distance = None
    if root is None:
        return SectionProps(width, height, margins)
    ns = _namespaces(root)
    layouts = {
        _attr(node, _STYLE, "name", ns): node
        for node in _descendants(root, _STYLE, "page-layout", ns)
        if _attr(node, _STYLE, "name", ns) is not None
    }
    master = _find_descendant(root, _STYLE, "master-page", ns)
    layout_name = None if master is None else _attr(master, _STYLE, "page-layout-name", ns)
    layout = layouts.get(layout_name) or next(iter(layouts.values()), None)

    def band_properties(name: str) -> tuple[XmlNode | None, XmlNode | None]:
        layout_style = (
            None if layout is None else _find_child(layout, _STYLE, f"{name}-style", ns)
        )
        layout_props = (
            None
            if layout_style is None
            else _find_child(layout_style, _STYLE, "header-footer-properties", ns)
        )
        master_style = (
            None if master is None else _find_child(master, _STYLE, f"{name}-style", ns)
        )
        master_props = (
            None
            if master_style is None
            else _find_child(master_style, _STYLE, "header-footer-properties", ns)
        )
        return layout_props, layout_props if layout_props is not None else master_props

    header_layout_props, header_props = band_properties("header")
    footer_layout_props, footer_props = band_properties("footer")
    if header_props is not None:
        header_distance = _length(_attr(header_props, _FO, "margin-bottom", ns))
    if footer_props is not None:
        footer_distance = _length(_attr(footer_props, _FO, "margin-top", ns))
    if layout is not None:
        props = _find_child(layout, _STYLE, "page-layout-properties", ns)
        if props is not None:
            page_width = _length(_attr(props, _FO, "page-width", ns))
            page_height = _length(_attr(props, _FO, "page-height", ns))
            if page_width is not None:
                width = page_width
            if page_height is not None:
                height = page_height
            top = _length(_attr(props, _FO, "margin-top", ns))
            right = _length(_attr(props, _FO, "margin-right", ns))
            bottom = _length(_attr(props, _FO, "margin-bottom", ns))
            left = _length(_attr(props, _FO, "margin-left", ns))
            header_min_height = (
                None
                if header_layout_props is None
                else _length(_attr(header_layout_props, _FO, "min-height", ns))
            )
            footer_min_height = (
                None
                if footer_layout_props is None
                else _length(_attr(footer_layout_props, _FO, "min-height", ns))
            )
            margins = PageMargins(
                top=(
                    margins.top
                    if top is None
                    else top + (header_min_height or 0.0)
                ),
                right=margins.right if right is None else right,
                bottom=(
                    margins.bottom
                    if bottom is None
                    else bottom + (footer_min_height or 0.0)
                ),
                left=margins.left if left is None else left,
            )
            # Keep accepting early packages emitted by the initial subset
            # writer, which placed these properties below page-layout-properties.
            legacy_band_props = _find_descendant(
                layout, _STYLE, "header-footer-properties", ns
            )
            if legacy_band_props is not None:
                if header_distance is None:
                    header_distance = _length(
                        _attr(legacy_band_props, _FO, "margin-bottom", ns)
                    )
                if footer_distance is None:
                    footer_distance = _length(
                        _attr(legacy_band_props, _FO, "margin-top", ns)
                    )
    return SectionProps(
        page_width_px=width,
        page_height_px=height,
        margin_px=margins,
        header_distance_px=header_distance,
        footer_distance_px=footer_distance,
    )
