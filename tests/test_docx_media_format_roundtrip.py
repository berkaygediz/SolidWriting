# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DOCX image media retain their format across import and export."""

import io
import zipfile
from xml.etree import ElementTree

import pytest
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


@pytest.mark.parametrize(
    ("extension", "mime", "data"),
    [
        ("bmp", "image/bmp", b"BM" + b"\0" * 16),
        ("tiff", "image/tiff", b"II\x2a\x00" + b"\0" * 16),
        ("tiff", "image/tiff", b"MM\x00\x2a" + b"\0" * 16),
        ("webp", "image/webp", b"RIFF\x10\x00\x00\x00WEBP" + b"\0" * 8),
    ],
)
def test_docx_raster_format_roundtrip_preserves_media_type(
    extension: str, mime: str, data: bytes
) -> None:
    source = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(
            f"<w:p><w:r>{drawing_xml('rId10', 914400, 457200)}</w:r></w:p>"
        ),
        "word/_rels/document.xml.rels": rels_xml(
            [RelSpec(id="rId10", type=REL_TYPES.image, target=f"media/image.{extension}")]
        ),
        f"word/media/image.{extension}": data,
    })
    opts = RunImportOpts(collect_media_bytes=True)
    imported = run_import(source, opts=opts)
    assert len(imported.media) == 1
    assert imported.media[0].mime == mime
    exported = write_docx(imported.doc, {imported.media[0].src: data}).bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        assert archive.read(f"word/media/image1.{extension}") == data
        root = ElementTree.fromstring(archive.read("[Content_Types].xml"))
        defaults = {node.get("Extension"): node.get("ContentType") for node in root}
        assert defaults[extension] == mime
    again = run_import(exported, opts=opts)
    assert len(again.media) == 1
    assert again.media[0].mime == mime
    assert again.media[0].bytes == data
    assert isinstance(again.doc.blocks[0], ImageBlock)
