# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for anchored images/shapes carrying their wp:wrap* metadata.

Anchored drawings (``<wp:anchor>``) carry a text-wrap child that OOXML
re-emits verbatim on save. SolidWriting parses the wrap kind into a coarse
``wrap`` flag for paint and keeps the raw wrap element (``wrap_xml``) so a
load/save round trip re-emits ``wp:wrapTight`` (with its polygon),
``wp:wrapTopAndBottom``, or ``wp:wrapNone`` untouched instead of collapsing
everything to ``bothSides`` / ``none``.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import ImageBlock, ShapeBlock

_IMAGE_REL = [RelSpec(id="rId10", type=REL_TYPES.image, target="media/img.png")]


def docx_with_anchor(anchor: str) -> bytes:
    parts: dict[str, str | bytes] = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(f"<w:p><w:r>{anchor}</w:r></w:p>"),
        "word/_rels/document.xml.rels": rels_xml(_IMAGE_REL),
        "word/media/img.png": PNG_1PX,
    }
    return make_docx(parts)


def _export_xml(doc, src: str) -> str:
    out = write_docx(doc, {src: PNG_1PX})
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def image(b) -> ImageBlock:
    assert b.kind == "image"  # image block
    assert isinstance(b, ImageBlock)
    return b


def shape(b) -> ShapeBlock:
    assert b.kind == "shape"  # shape block
    assert isinstance(b, ShapeBlock)
    return b


def test_wrap_tight_and_wrap_polygon_round_trip_verbatim() -> None:
    r"""
    "an anchored image with wrapTight + polygon round-trips byte-honestly"
    """
    anchor = (
        '<w:drawing><wp:anchor behindDoc="0" relativeHeight="2">'
        '<wp:positionH relativeFrom="margin"><wp:posOffset>914400</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="paragraph"><wp:posOffset>19050</wp:posOffset></wp:positionV>'
        '<wp:extent cx="914400" cy="457200"/>'
        '<wp:wrapTight wrapText="left">'
        '<wp:wrapPolygon edited="0">'
        '<wp:start x="0" y="0"/><wp:lineTo x="914400" y="0"/><wp:lineTo x="914400" y="457200"/>'
        "</wp:wrapPolygon></wp:wrapTight>"
        '<a:graphic><a:graphicData><pic:pic><pic:blipFill>'
        '<a:blip r:embed="rId10"/></pic:blipFill></pic:pic></a:graphicData></a:graphic>'
        "</wp:anchor></w:drawing>"
    )
    imported = run_import(docx_with_anchor(anchor))
    img = image(imported.doc.blocks[0])
    assert img.wrap == "square"  # paint stays on the coarse flag
    assert img.wrap_xml is not None
    assert "wrapTight" in img.wrap_xml
    assert "wrapText=\"left\"" in img.wrap_xml
    assert "wrapPolygon" in img.wrap_xml
    xml = _export_xml(imported.doc, img.src)
    assert "<wp:wrapTight" in xml
    assert 'wrapText="left"' in xml
    assert "<wp:wrapPolygon" in xml
    assert "<wp:start" in xml
    assert "<wp:lineTo" in xml


def test_wrap_top_and_bottom_falls_back_to_block_flow_yet_keeps_the_verbatim_element() -> None:
    r"""
    "an anchored image with wrapTopAndBottom keeps its raw element on the model"

    The importer carries wrapTopAndBottom on the model but treats it as
    unsupported block flow (the layout engine has no side-band mode for it),
    so the raw element is captured for a future model that can. It is NOT
    re-emitted today - the export is a plain inline picture - and this test
    pins that honest behaviour rather than inventing a placement.
    """
    anchor = (
        '<w:drawing><wp:anchor behindDoc="0" relativeHeight="2">'
        '<wp:positionH relativeFrom="margin"><wp:posOffset>914400</wp:posOffset></wp:positionH>'
        '<wp:extent cx="914400" cy="457200"/>'
        "<wp:wrapTopAndBottom/>"
        '<a:graphic><a:graphicData><pic:pic><pic:blipFill>'
        '<a:blip r:embed="rId10"/></pic:blipFill></pic:pic></a:graphicData></a:graphic>'
        "</wp:anchor></w:drawing>"
    )
    imported = run_import(docx_with_anchor(anchor))
    img = image(imported.doc.blocks[0])
    assert img.wrap is None
    assert img.anchor is None  # no float to preserve; the model flows it
    assert img.wrap_xml is not None
    assert "wrapTopAndBottom" in img.wrap_xml  # captured verbatim, not invented
    xml = _export_xml(imported.doc, img.src)
    assert "<wp:inline" in xml  # no fake wrap element is invented on save
    assert "<wp:wrapSquare" not in xml
    assert "<wp:wrapTopAndBottom" not in xml


def test_wrap_none_anchor_stays_wrap_none() -> None:
    r"""
    "an anchored behindDoc image keeps wrapNone through a round trip"
    """
    anchor = (
        '<w:drawing><wp:anchor behindDoc="1">'
        '<wp:positionH relativeFrom="margin"><wp:posOffset>-933450</wp:posOffset></wp:positionH>'
        '<wp:extent cx="914400" cy="457200"/>'
        "<wp:wrapNone/>"
        '<a:graphic><a:graphicData><pic:pic><pic:blipFill>'
        '<a:blip r:embed="rId10"/></pic:blipFill></pic:pic></a:graphicData></a:graphic>'
        "</wp:anchor></w:drawing>"
    )
    imported = run_import(docx_with_anchor(anchor))
    img = image(imported.doc.blocks[0])
    assert img.wrap is None
    assert img.anchor is not None
    assert img.anchor.behind is True
    assert img.wrap_xml is not None
    assert "wrapNone" in img.wrap_xml
    xml = _export_xml(imported.doc, img.src)
    assert "<wp:wrapNone" in xml


def test_shape_anchor_wrap_tight_round_trip_verbatim() -> None:
    r"""
    "an anchored shape carrying wrapTight round-trips byte-honestly"
    """
    drawing = (
        '<w:p><w:r><w:drawing><wp:anchor behindDoc="0" relativeHeight="2">'
        '<wp:positionH relativeFrom="margin"><wp:posOffset>914400</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="paragraph"><wp:posOffset>19050</wp:posOffset></wp:positionV>'
        '<wp:extent cx="2095500" cy="857250"/>'
        '<wp:wrapTight wrapText="largest">'
        '<wp:wrapPolygon edited="0"><wp:start x="0" y="0"/>'
        '<wp:lineTo x="2095500" y="0"/><wp:lineTo x="2095500" y="857250"/>'
        "</wp:wrapPolygon></wp:wrapTight>"
        '<wp:docPr id="3" name="Shape2"/>'
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        "<wps:wsp><wps:cNvSpPr/>"
        '<wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="2095500" cy="857250"/></a:xfrm>'
        '<a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom></wps:spPr>'
        "<wps:bodyPr/></wps:wsp>"
        "</a:graphicData></a:graphic></wp:anchor></w:drawing></w:r></w:p>"
    )
    imported = run_import(
        make_docx(
            {
                "[Content_Types].xml": CONTENT_TYPES_XML,
                "word/document.xml": document_xml(drawing),
                "word/_rels/document.xml.rels": rels_xml([]),
            }
        )
    )
    sh = shape(imported.doc.blocks[0])
    assert sh.wrap == "square"
    assert sh.wrap_xml is not None
    assert "wrapTight" in sh.wrap_xml
    assert "wrapText=\"largest\"" in sh.wrap_xml
    xml = _export_xml(imported.doc, "")
    assert "<wp:wrapTight" in xml
    assert 'wrapText="largest"' in xml
    assert "<wp:wrapPolygon" in xml
