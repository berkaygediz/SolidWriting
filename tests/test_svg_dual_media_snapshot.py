# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Portable identity and loss reporting for images with SVG companions."""

import io
import zipfile
from xml.etree import ElementTree

from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, ImageBlock, PageMargins, SectionProps
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.model.persist_serialize import (
    collect_media_ids,
    deserialize_document,
    from_json,
    serialize_document,
    to_json,
)

_PNG = b"\x89PNG\r\n\x1a\nfallback"
_SVG = b'<svg xmlns="http://www.w3.org/2000/svg"/>'


def _image(name: str) -> ImageBlock:
    return ImageBlock(
        id=name,
        revision=0,
        src="sw-media:png",
        media_id=media_id_for_bytes(_PNG),
        svg_src="sw-media:svg",
        svg_media_id=media_id_for_bytes(_SVG),
        width_px=20,
        height_px=10,
        align="left",
    )


def _doc() -> Document:
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        header=(_image("header"),),
    )
    return Document(section=section, blocks=(_image("body"),))


def test_svg_dual_media_snapshot_body_header() -> None:
    doc = _doc()
    snapshot = serialize_document(doc)
    assert collect_media_ids(snapshot.doc) == {
        media_id_for_bytes(_PNG),
        media_id_for_bytes(_SVG),
    }
    restored = deserialize_document(from_json(to_json(snapshot)))
    assert restored.section.header is not None
    for image in (restored.blocks[0], restored.section.header[0]):
        assert isinstance(image, ImageBlock)
        assert image.src == ""
        assert image.svg_src is None
        assert image.media_id == media_id_for_bytes(_PNG)
        assert image.svg_media_id == media_id_for_bytes(_SVG)
    assert isinstance(doc.blocks[0], ImageBlock)
    assert doc.blocks[0].svg_src == "sw-media:svg"


def test_svg_dual_media_export_warns_and_keeps_fallback() -> None:
    exported = write_docx(_doc(), {"sw-media:png": _PNG})
    warning = next(w for w in exported.warnings if w.code == "image-svg-companion-unpreserved")
    assert warning.count == 2
    with zipfile.ZipFile(io.BytesIO(exported.bytes)) as archive:
        for part in ("document", "header1"):
            xml = ElementTree.fromstring(archive.read(f"word/{part}.xml"))
            blip = xml.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}blip")
            assert blip is not None
            rel_id = blip.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
            )
            rels = ElementTree.fromstring(archive.read(f"word/_rels/{part}.xml.rels"))
            target = next(rel.get("Target") for rel in rels if rel.get("Id") == rel_id)
            assert target is not None
            assert archive.read(f"word/{target}") == _PNG
        assert not any(name.endswith(".svg") for name in archive.namelist())


def test_svg_dual_media_snapshot_keeps_portable_data_source() -> None:
    doc = _doc()
    image = doc.blocks[0]
    assert isinstance(image, ImageBlock)
    object.__setattr__(image, "svg_src", "data:image/svg+xml;base64,PHN2Zy8+")
    stored = serialize_document(doc).doc.blocks[0]
    assert isinstance(stored, ImageBlock)
    assert stored.svg_src == "data:image/svg+xml;base64,PHN2Zy8+"
