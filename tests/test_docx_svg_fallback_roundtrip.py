# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic SVG companion and fallback package round trips."""

import io
import zipfile
from xml.etree import ElementTree

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, ImageBlock, PageMargins, SectionProps
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.model.persist_serialize import (
    collect_media_ids,
    deserialize_document,
    serialize_document,
)

_PNG_BODY = b"\x89PNG\r\n\x1a\nbody"
_PNG_HEADER = b"\x89PNG\r\n\x1a\nheader"
_SVG_BODY = b'<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>'
_SVG_HEADER = b'<svg xmlns="http://www.w3.org/2000/svg"><circle/></svg>'
_SVG_NS = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_DRAW_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _image(name: str) -> ImageBlock:
    return ImageBlock(
        id=name,
        revision=0,
        src=f"{name}-png",
        svg_src=f"{name}-svg",
        width_px=20,
        height_px=10,
        align="left",
    )


def _source() -> bytes:
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        header=(_image("header"),),
    )
    doc = Document(section=section, blocks=(_image("body"),))
    return write_docx(
        doc,
        {
            "body-png": _PNG_BODY,
            "body-svg": _SVG_BODY,
            "header-png": _PNG_HEADER,
            "header-svg": _SVG_HEADER,
        },
    ).bytes


def _rewrite(source: bytes, fn) -> bytes:
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as original, zipfile.ZipFile(result, "w") as out:
        for name in original.namelist():
            data = original.read(name)
            if name in ("word/document.xml", "word/header1.xml"):
                data = fn(name, data.decode()).encode()
            out.writestr(name, data)
    return result.getvalue()


def _images(result) -> tuple[ImageBlock, ImageBlock]:
    body = result.doc.blocks[0]
    assert result.doc.section.header is not None
    header = result.doc.section.header[0]
    assert isinstance(body, ImageBlock)
    assert isinstance(header, ImageBlock)
    return body, header


def test_svg_namespace_body_header_roundtrip() -> None:
    source = _rewrite(
        _source(),
        lambda _name, xml: xml.replace("xmlns:asvg=", "xmlns:vector=")
        .replace("asvg:svgBlip", "vector:svgBlip"),
    )
    imported = run_import(source, opts=RunImportOpts(collect_media_bytes=True))
    body, header = _images(imported)
    records = {m.src: m.bytes for m in imported.media}
    for image, png, svg in (
        (body, _PNG_BODY, _SVG_BODY),
        (header, _PNG_HEADER, _SVG_HEADER),
    ):
        assert records[image.src] == png
        assert image.svg_src is not None
        assert records[image.svg_src] == svg
        assert image.media_id == media_id_for_bytes(png)
        assert image.svg_media_id == media_id_for_bytes(svg)
    assert collect_media_ids(imported.doc) == {
        media_id_for_bytes(data) for data in (_PNG_BODY, _PNG_HEADER, _SVG_BODY, _SVG_HEADER)
    }
    restored = deserialize_document(serialize_document(imported.doc))
    by_id = {f"sw-media:{media_id_for_bytes(data)}": data for data in records.values()}
    exported = write_docx(restored, by_id)
    assert not exported.warnings
    with zipfile.ZipFile(io.BytesIO(exported.bytes)) as archive:
        content_types = ElementTree.fromstring(archive.read("[Content_Types].xml"))
        defaults = {item.get("Extension"): item.get("ContentType") for item in content_types}
        assert defaults["svg"] == "image/svg+xml"
        for part, png, svg in (
            ("document", _PNG_BODY, _SVG_BODY),
            ("header1", _PNG_HEADER, _SVG_HEADER),
        ):
            xml = ElementTree.fromstring(archive.read(f"word/{part}.xml"))
            blip = xml.find(f".//{{{_DRAW_NS}}}blip")
            assert blip is not None
            vector = blip.find(f".//{{{_SVG_NS}}}svgBlip")
            assert vector is not None
            rels = ElementTree.fromstring(archive.read(f"word/_rels/{part}.xml.rels"))
            targets = {rel.get("Id"): rel.get("Target") for rel in rels}
            for node, expected in ((blip, png), (vector, svg)):
                target = targets[node.get(f"{{{_REL_NS}}}embed")]
                assert archive.read(f"word/{target}") == expected
    again = run_import(exported.bytes, opts=RunImportOpts(collect_media_bytes=True))
    for actual, expected in zip(_images(again), (body, header), strict=True):
        assert actual.media_id == expected.media_id
        assert actual.svg_media_id == expected.svg_media_id


def test_svg_namespace_rebinding_ignored() -> None:
    source = _rewrite(
        _source(),
        lambda _name, xml: xml.replace(_SVG_NS, "urn:not-svg"),
    )
    result = run_import(source, opts=RunImportOpts(collect_media_bytes=True))
    assert all(image.svg_src is None for image in _images(result))


def test_svg_missing_relationship_warns() -> None:
    source = _rewrite(
        _source(),
        lambda _name, xml: xml.replace('r:embed="rId2"', 'r:embed="rId999"'),
    )
    result = run_import(source, opts=RunImportOpts(collect_media_bytes=True))
    assert any(w.code == "svg-companion-unresolved" for w in result.warnings)
    assert all(image.svg_src is None for image in _images(result))


def test_svg_namespaces_inherited_and_relationship_alias() -> None:
    def rewrite(_name: str, xml: str) -> str:
        declaration = f'xmlns:asvg="{_SVG_NS}"'
        xml = xml.replace(f" {declaration}", "")
        xml = xml.replace("xmlns:w=", f'{declaration} xmlns:relationship="{_REL_NS}" xmlns:w=', 1)
        return xml.replace("<asvg:svgBlip r:embed=", "<asvg:svgBlip relationship:embed=")

    result = run_import(
        _rewrite(_source(), rewrite), opts=RunImportOpts(collect_media_bytes=True)
    )
    assert [image.svg_media_id for image in _images(result)] == [
        media_id_for_bytes(_SVG_BODY),
        media_id_for_bytes(_SVG_HEADER),
    ]


def test_svg_namespace_shadowed_in_drawing() -> None:
    def rewrite(_name: str, xml: str) -> str:
        declaration = f'xmlns:asvg="{_SVG_NS}"'
        xml = xml.replace(f" {declaration}", "")
        xml = xml.replace("xmlns:w=", f"{declaration} xmlns:w=", 1)
        return xml.replace("<asvg:svgBlip ", '<asvg:svgBlip xmlns:asvg="urn:other" ')

    result = run_import(
        _rewrite(_source(), rewrite), opts=RunImportOpts(collect_media_bytes=True)
    )
    assert all(image.svg_src is None for image in _images(result))


def test_svg_companion_missing_embed_warns() -> None:
    source = _rewrite(
        _source(),
        lambda _name, xml: xml.replace('r:embed="rId2"', 'other="rId2"'),
    )
    result = run_import(source, opts=RunImportOpts(collect_media_bytes=True))
    assert any(w.code == "svg-companion-unresolved" for w in result.warnings)
