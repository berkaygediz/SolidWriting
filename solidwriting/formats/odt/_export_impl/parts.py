# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Styles, manifest, and package part builders for OpenDocument Text export."""

from __future__ import annotations

import copy
import zipfile
from xml.etree import ElementTree as ET

from solidwriting.formats.export_types import ImageBytes
from solidwriting.formats.export_warnings import WarningSink
from solidwriting.formats.odt._export_impl.blocks import _write_blocks
from solidwriting.formats.odt._export_impl.common import (
    _TEXT_FRAME_BASE_STYLE,
    _centimeters,
    _points,
    _q,
    _warn_section,
)
from solidwriting.formats.odt._export_impl.styles import _NoteBook, _StyleBook
from solidwriting.formats.odt._namespaces import (
    _FO,
    _MANIFEST,
    _OFFICE,
    _STYLE,
    ODT_MIMETYPE,
)
from solidwriting.model.document import Document

_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)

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
