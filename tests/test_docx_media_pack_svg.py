# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DOCX SVG media keep the image/svg+xml type across import and export."""

import io
import zipfile
from xml.etree import ElementTree

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    drawing_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import ImageBlock

_SVG = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n'
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    b'<rect width="16" height="16"/>'
    b"</svg>"
)


def test_docx_svg_media_roundtrip_preserves_media_type() -> None:
    source = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(
            f"<w:p><w:r>{drawing_xml('rId10', 914400, 457200)}</w:r></w:p>"
        ),
        "word/_rels/document.xml.rels": rels_xml(
            [RelSpec(id="rId10", type=REL_TYPES.image, target="media/image.svg")]
        ),
        "word/media/image.svg": _SVG,
    })
    opts = RunImportOpts(collect_media_bytes=True)
    imported = run_import(source, opts=opts)
    assert len(imported.media) == 1
    assert imported.media[0].mime == "image/svg+xml"
    exported = write_docx(imported.doc, {imported.media[0].src: _SVG}).bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        assert archive.read("word/media/image1.svg") == _SVG
        root = ElementTree.fromstring(archive.read("[Content_Types].xml"))
        defaults = {node.get("Extension"): node.get("ContentType") for node in root}
        assert defaults["svg"] == "image/svg+xml"
    again = run_import(exported, opts=opts)
    assert len(again.media) == 1
    assert again.media[0].mime == "image/svg+xml"
    assert again.media[0].bytes == _SVG
    assert isinstance(again.doc.blocks[0], ImageBlock)
