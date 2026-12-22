# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Markers use UTF-16 positions around inline pictures and supplementary characters."""

from dataclasses import replace

from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    drawing_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import RunImportOpts, run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import ShapeBlock


def test_docx_marker_utf16_inline_image_roundtrip() -> None:
    image = drawing_xml("image1", 914400, 457200)
    body = (
        '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="2743200" cy="914400"/>'
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/'
        'word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr/>'
        '<wps:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr>'
        '<wps:txbx><w:txbxContent><w:p><w:r><w:t>A😀</w:t></w:r>'
        f'<w:r>{image}</w:r><w:r><w:t>BC</w:t></w:r>'
        '<w:bookmarkStart w:id="1" w:name="endMarker"/>'
        '<w:r><w:t>DE</w:t></w:r><w:bookmarkEnd w:id="1"/></w:p>'
        "</w:txbxContent></wps:txbx><wps:bodyPr/></wps:wsp>"
        "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>"
    )
    data = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec("image1", REL_TYPES.image, "media/image.png")]
            ),
            "word/media/image.png": PNG_1PX,
        }
    )
    imported = run_import(data, opts=RunImportOpts(collect_media_bytes=True))
    assert imported.doc.bookmarks is not None
    mark = imported.doc.bookmarks["endMarker"]
    assert (mark.start.offset, mark.end.offset) == (6, 8)
    images = {item.src: item.bytes for item in imported.media}
    exported = write_docx(imported.doc, images=images)
    restored = run_import(exported.bytes, opts=RunImportOpts(collect_media_bytes=True))
    assert restored.doc.bookmarks is not None
    mark = restored.doc.bookmarks["endMarker"]
    assert (mark.start.offset, mark.end.offset) == (6, 8)
    shape = next(block for block in restored.doc.blocks if isinstance(block, ShapeBlock))
    assert shape.text is not None
    assert "".join(run.text for run in shape.text.blocks[0].runs) == "A😀\ufffcBCDE"


def test_docx_marker_utf16_inside_merged_text_run() -> None:
    body = (
        "<w:p><w:r><w:t>A😀B</w:t></w:r>"
        '<w:bookmarkStart w:id="1" w:name="marked"/>'
        "<w:r><w:t>CD</w:t></w:r><w:bookmarkEnd w:id=\"1\"/></w:p>"
    )
    data = make_docx(
        {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
    )
    imported = run_import(data)
    assert imported.doc.bookmarks is not None
    mark = imported.doc.bookmarks["marked"]
    assert (mark.start.offset, mark.end.offset) == (4, 6)
    restored = run_import(write_docx(imported.doc).bytes)
    assert restored.doc.bookmarks is not None
    mark = restored.doc.bookmarks["marked"]
    assert (mark.start.offset, mark.end.offset) == (4, 6)


def test_docx_marker_surrogate_boundary_warns() -> None:
    body = (
        '<w:p><w:r><w:t>A😀</w:t></w:r><w:bookmarkStart w:id="1" w:name="marked"/>'
        '<w:r><w:t>Z</w:t></w:r><w:bookmarkEnd w:id="1"/></w:p>'
    )
    data = make_docx(
        {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
    )
    doc = run_import(data).doc
    assert doc.bookmarks is not None
    mark = doc.bookmarks["marked"]
    mark = replace(mark, start=replace(mark.start, offset=2), end=replace(mark.end, offset=2))
    doc = replace(doc, bookmarks={"marked": mark})
    exported = write_docx(doc)
    assert any(w.code == "marker-surrogate-boundary-adjusted" for w in exported.warnings)
    restored = run_import(exported.bytes).doc
    assert restored.bookmarks is not None
    mark = restored.bookmarks["marked"]
    assert (mark.start.offset, mark.end.offset) == (1, 3)
