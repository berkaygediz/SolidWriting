# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Capture-only round trips of DrawingML shape picture fills (``a:blipFill``).

A shape's picture fill references an embedded image part. The import routes the bytes through
the media store (the same collector ordinary images use), keeps the portable content address
on the model (``ShapeBlock.fill_image_src`` / ``fill_image_media_id``) and the export rebuilds
the ``a:blipFill`` with a fresh relationship id instead of keeping the source's rId. The
painter does not render the fill yet - the bytes only ride the round trip.
"""

from __future__ import annotations

# ruff: noqa: E501 - verbatim XML fixture literals; one attribute per line.
import io
import zipfile
from xml.etree import ElementTree

from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
    simple_docx,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, ShapeBlock
from solidwriting.model.persist_media import media_id_for_bytes

_DRAW_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_DRAWING = """<w:p><w:r><w:drawing>
  <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="PictureFill"/>
    <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
      <wps:wsp><wps:cNvSpPr/><wps:spPr>
        <a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>
        <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
        <a:blipFill><a:blip r:embed="rId4" \
xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>\
<a:stretch><a:fillRect/></a:stretch></a:blipFill>
      </wps:spPr><wps:bodyPr/></wps:wsp>
    </a:graphicData></a:graphic>
  </wp:inline>
</w:drawing></w:r></w:p>"""

_DRAWING_SOLID_PLUS_BLIPFILL = """<w:p><w:r><w:drawing>
  <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="PictureFill"/>
    <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
      <wps:wsp><wps:cNvSpPr/><wps:spPr>
        <a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>
        <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
        <a:solidFill><a:srgbClr val="bcd6ef"/></a:solidFill>
        <a:blipFill><a:blip r:embed="rId4" \
xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>\
<a:stretch><a:fillRect/></a:stretch></a:blipFill>
      </wps:spPr><wps:bodyPr/></wps:wsp>
    </a:graphicData></a:graphic>
  </wp:inline>
</w:drawing></w:r></w:p>"""


def _source() -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(_DRAWING),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId4", type=REL_TYPES.image, target="media/pic.png")]
            ),
            "word/media/pic.png": PNG_1PX,
        }
    )


def first_shape(doc: Document) -> ShapeBlock:
    s = next((b for b in doc.blocks if isinstance(b, ShapeBlock)), None)
    assert s is not None
    return s


def test_shape_picture_fill_round_trips_capture_only() -> None:
    res = run_import(_source(), opts=RunImportOpts(collect_media_bytes=True))
    s = first_shape(res.doc)
    assert s.fill is None
    assert s.fill_extra_xml is None
    assert s.fill_image_src is not None
    records = {m.src: m.bytes for m in res.media}
    assert records[s.fill_image_src] == PNG_1PX
    assert s.fill_image_media_id == media_id_for_bytes(PNG_1PX)

    exported = write_docx(res.doc, records)
    with zipfile.ZipFile(io.BytesIO(exported.bytes)) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert "<a:blipFill>" in doc_xml
        assert "<a:stretch><a:fillRect/></a:stretch>" in doc_xml
        tree = ElementTree.fromstring(doc_xml)
        blip = tree.find(f".//{{{_DRAW_NS}}}blip")
        assert blip is not None
        embed = blip.get(f"{{{_REL_NS}}}embed")
        assert embed is not None
        rels_root = ElementTree.fromstring(zf.read("word/_rels/document.xml.rels"))
        targets = {rel.get("Id"): rel.get("Target") for rel in rels_root}
        target = targets[embed]
        assert target.startswith("media/")
        assert target.endswith(".png")
        assert zf.read(f"word/{target}") == PNG_1PX

    again = run_import(exported.bytes, opts=RunImportOpts(collect_media_bytes=True))
    again_shape = first_shape(again.doc)
    assert again_shape.fill is None
    assert again_shape.fill_extra_xml is None
    assert again_shape.fill_image_media_id == s.fill_image_media_id
    assert again_shape.fill_image_src == s.fill_image_src


def test_shape_picture_fill_warns_captured_not_dropped() -> None:
    res = run_import(_source(), opts=RunImportOpts(collect_media_bytes=True))
    codes = [w.code for w in res.warnings]
    assert "shape-fill-picture-captured" in codes
    assert "shape-fill-picture-dropped" not in codes


def test_shape_picture_fill_with_missing_media_keeps_dropped_warning() -> None:
    drawing = _DRAWING.replace('r:embed="rId4"', 'r:embed="rId9"')
    res = run_import(simple_docx(drawing))
    s = first_shape(res.doc)
    assert s.fill is None
    assert s.fill_extra_xml is None
    assert s.fill_image_src is None
    assert s.fill_image_media_id is None
    codes = [w.code for w in res.warnings]
    assert "shape-fill-picture-dropped" in codes
    assert "shape-fill-picture-captured" not in codes


def test_shape_picture_fill_with_modeled_fill_wins_silently() -> None:
    src = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(_DRAWING_SOLID_PLUS_BLIPFILL),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId4", type=REL_TYPES.image, target="media/pic.png")]
            ),
            "word/media/pic.png": PNG_1PX,
        }
    )
    res = run_import(src, opts=RunImportOpts(collect_media_bytes=True))
    s = first_shape(res.doc)
    assert s.fill is not None
    assert s.fill_image_src is None
    assert s.fill_image_media_id is None
    codes = [w.code for w in res.warnings]
    assert "shape-fill-picture-captured" not in codes
    assert "shape-fill-picture-dropped" not in codes
