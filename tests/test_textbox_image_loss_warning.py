# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline images in text boxes retain their paragraph position."""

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
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.model.document import ShapeBlock


def test_textbox_inline_image_is_retained() -> None:
    image = drawing_xml("image1", 914400, 457200)
    body = (
        '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="2743200" cy="914400"/>'
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/'
        'word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr/>'
        '<wps:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr>'
        "<wps:txbx><w:txbxContent><w:p><w:r><w:t>Before</w:t></w:r>"
        f'<w:r>{image}</w:r><w:bookmarkStart w:id="1" w:name="afterPicture"/>'
        '<w:r><w:t>After</w:t></w:r><w:bookmarkEnd w:id="1"/></w:p>'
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
    result = run_import(data, opts=RunImportOpts(collect_media_bytes=True))
    assert len(result.media) == 1
    assert not {"shape-text-image-dropped", "shape-text-nonpara-dropped"} & {
        warning.code for warning in result.warnings
    }
    shape = next(block for block in result.doc.blocks if isinstance(block, ShapeBlock))
    assert shape.text is not None
    runs = shape.text.blocks[0].runs
    assert "".join(run.text for run in runs) == "Before\ufffcAfter"
    assert runs[1].style.inline_image is not None
    assert result.doc.bookmarks is not None
    bookmark = result.doc.bookmarks["afterPicture"]
    assert bookmark.start.block_id == shape.text.blocks[0].id
    assert bookmark.start.offset == 7
    assert bookmark.end.offset == 12
    images = {item.src: item.bytes for item in result.media}
    exported = write_docx(result.doc, images=images)
    imported_again = run_import(exported.bytes, opts=RunImportOpts(collect_media_bytes=True))
    restored = next(block for block in imported_again.doc.blocks if isinstance(block, ShapeBlock))
    assert restored.text is not None
    restored_runs = restored.text.blocks[0].runs
    assert "".join(run.text for run in restored_runs) == "Before\ufffcAfter"
    assert restored_runs[1].style.inline_image is not None
    import pymupdf

    pdf = run_pdf_export(result.doc, images=images)
    with pymupdf.open(stream=pdf.bytes, filetype="pdf") as opened:
        assert len(opened[0].get_image_info()) == 1
