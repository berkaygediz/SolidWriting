# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read ODT/OTT and flat FODT packages into the document model."""

from __future__ import annotations

import base64
import binascii
import io
import re
import zipfile
from collections.abc import Callable
from dataclasses import replace

from unified_libs.math.math_ast import MathEquation, is_empty_math_row
from unified_libs.math.mathml.parse import parse_mathml
from unified_libs.ooxml.charts import ChartSpec
from unified_libs.xml.emitter import stringify_verbatim
from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx.types import (
    ImportError,
    ImportPhase,
    ImportResult,
    MediaCollector,
    WarningSink,
)
from solidwriting.formats.odt._import_impl.blocks import _parse_blocks
from solidwriting.formats.odt._import_impl.charts import (
    is_odf_chart_xml,
    parse_odf_chart_xml,
)
from solidwriting.formats.odt._import_impl.images import (
    _max_base64_length,
    _picture_mime,
    _safe_picture_path,
)
from solidwriting.formats.odt._import_impl.section import (
    _odt_additive_paragraph_spacing,
    _parse_page_section,
)
from solidwriting.formats.odt._import_impl.state import (
    _MAX_MATH_OBJECT_PART_BYTES,
    _MAX_MATH_OBJECT_PARTS,
    _MAX_MATH_OBJECT_TOTAL_BYTES,
    _MAX_PICTURE_PART_BYTES,
    _MAX_PICTURE_PARTS,
    _MAX_PICTURE_TOTAL_BYTES,
    _ImportState,
    _safe_math_object_path,
    _Style,
)
from solidwriting.formats.odt._import_impl.styles import (
    _collect_font_faces,
    _collect_list_styles,
    _collect_styles,
)
from solidwriting.formats.odt._import_impl.xml_helpers import (
    _attr,
    _descendants,
    _elements,
    _find_child,
    _find_descendant,
    _first_node,
    _in_namespace,
    _is,
    _local,
    _namespaces,
    _parse_xml,
)
from solidwriting.formats.odt._namespaces import (
    _DRAW,
    _FLAT_ODT_MIMETYPES,
    _ODT_MIMETYPES,
    _OFFICE,
    _STYLE,
    _XLINK,
)
from solidwriting.model.document import (
    Block,
    Document,
    ImageBlock,
    Paragraph,
    SectionBreak,
    SectionPatch,
    ShapeBlock,
    TableBlock,
)
from solidwriting.model.lists import ListDefinition

_FLAT_DOCUMENT_TAG_RE = re.compile(rb"<(?:(?:[A-Za-z_][\w.-]*):)?document(?=[\s/>])")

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


def _read_math_object_parts(
    archive: zipfile.ZipFile,
    content_root: XmlNode,
    ns: dict[str, str],
    warnings: WarningSink,
    chart_objects: dict[str, ChartSpec] | None = None,
) -> dict[str, MathEquation]:
    """Read bounded MathML and ODF chart parts referenced by draw:object elements."""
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
        if is_odf_chart_xml(xml):
            if chart_objects is not None:
                spec = parse_odf_chart_xml(xml)
                if spec is not None:
                    chart_objects[path] = spec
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
    chart_objects: dict[str, ChartSpec] = {}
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
        from unified_libs.ooxml_crypto import EncryptedDocumentError, is_encrypted_odt

        if is_encrypted_odt(data):
            raise ImportError(
                "ENCRYPTED", "This document is password-protected."
            ) from EncryptedDocumentError(
                "Password required to open encrypted ODT document."
            )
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
                    archive, content_root, namespaces, warnings, chart_objects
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
        chart_objects=chart_objects,
        flat_math_objects=flat_math_objects,
        list_styles=list_styles,
        font_faces=font_faces,
    )
    blocks_list = list(_parse_blocks(office_text.children, namespaces, state))
    layout_root = content_root if is_flat else styles_root

    def _is_floating_block(blk: Block) -> bool:
        if isinstance(blk, ShapeBlock) and blk.anchor is not None:
            return True
        return isinstance(blk, ImageBlock) and blk.anchor is not None

    first_flow_idx = next(
        (i for i, blk in enumerate(blocks_list) if not _is_floating_block(blk)),
        None,
    )
    initial_master_name: str | None = None
    if first_flow_idx is not None:
        first_blk = blocks_list[first_flow_idx]
        initial_master_name = state.block_master_pages.get(first_blk.id)
        if (
            isinstance(first_blk, Paragraph)
            and first_blk.style.page_break_before is True
            and first_flow_idx > 0
        ):
            blocks_list[first_flow_idx] = replace(
                first_blk,
                style=replace(first_blk.style, page_break_before=None),
            )

    section = _parse_page_section(layout_root, master_page_name=initial_master_name)

    if layout_root is not None and state.block_master_pages:
        active_master = initial_master_name
        active_sec = section
        last_para_idx: int | None = None
        for idx, blk in enumerate(blocks_list):
            if _is_floating_block(blk):
                continue
            mp_name = state.block_master_pages.get(blk.id)
            if (
                first_flow_idx is not None
                and idx > first_flow_idx
                and mp_name
                and mp_name != active_master
                and last_para_idx is not None
            ):
                next_sec = _parse_page_section(layout_root, master_page_name=mp_name)
                if (
                    next_sec.page_width_px,
                    next_sec.page_height_px,
                    next_sec.margin_px,
                ) != (
                    active_sec.page_width_px,
                    active_sec.page_height_px,
                    active_sec.margin_px,
                ):
                    # SectionBreak.props describes the section being terminated.
                    prev_patch = SectionPatch(
                        page_width_px=active_sec.page_width_px,
                        page_height_px=active_sec.page_height_px,
                        margin_px=active_sec.margin_px,
                    )
                    prev_para = blocks_list[last_para_idx]
                    assert isinstance(prev_para, Paragraph)
                    if prev_para.style.section_break is None:
                        blocks_list[last_para_idx] = replace(
                            prev_para,
                            style=replace(
                                prev_para.style,
                                section_break=SectionBreak(
                                    type="nextPage", props=prev_patch
                                ),
                            ),
                        )
                        if (
                            isinstance(blk, Paragraph)
                            and blk.style.page_break_before is True
                        ):
                            blocks_list[idx] = replace(
                                blk,
                                style=replace(blk.style, page_break_before=None),
                            )
                        active_master = mp_name
                        active_sec = next_sec
                        section = next_sec
            if isinstance(blk, Paragraph):
                last_para_idx = idx
            elif isinstance(blk, TableBlock):
                last_para_idx = None

    if state.has_continuous_section and section.break_type is None:
        section = replace(section, break_type="continuous")
    blocks = tuple(blocks_list)

    if layout_root is not None:
        style_ns = _namespaces(layout_root)
        master_pages = list(_descendants(layout_root, _STYLE, "master-page", style_ns))
        master = (
            next(
                (
                    mp
                    for mp in master_pages
                    if _attr(mp, _STYLE, "name", style_ns) == initial_master_name
                ),
                None,
            )
            if initial_master_name
            else None
        )
        if master is None:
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
                title_pg=True if next_master is not None else section.title_pg,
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
            # ODF paragraph margins are additive unless ODF's
            # settings.xml sets AddParaTableSpacing=false (OOXML-collapsed).
            compat_do_not_use_html_paragraph_auto_spacing=additive_para_spacing,
        ),
        warnings=tuple(warnings.list),
        media_urls=(),
        media=(),
    )
