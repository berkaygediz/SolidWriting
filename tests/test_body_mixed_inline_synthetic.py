# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic body inline pictures and story-boundary regressions."""

from io import BytesIO
from zipfile import ZipFile

import pymupdf
import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    drawing_xml,
    footer_part_xml,
    header_part_xml,
    make_docx,
    rels_xml,
)
from test_docx_comments import COMMENTS_XML
from test_docx_note_relationship_roundtrip import _source

from solidwriting.formats.docx.pipeline import RunImportOpts, run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import ImageBlock, Paragraph, ShapeBlock, TableBlock


def _picture(width: int = 1143000, height: int = 571500, *, anchored: bool = False) -> str:
    return drawing_xml("img", width, height, anchored=anchored)


def _package(body: str, extra: dict[str, str | bytes] | None = None) -> bytes:
    parts: dict[str, str | bytes] = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec("img", REL_TYPES.image, "media/image.png"),
            RelSpec("num", REL_TYPES.numbering, "numbering.xml"),
        ]),
        "word/media/image.png": PNG_1PX,
        "word/numbering.xml": (
            '<w:numbering xmlns:w="http://schemas.openxmlformats.org/'
            'wordprocessingml/2006/main"><w:abstractNum w:abstractNumId="0">'
            '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>'
            '<w:lvlText w:val="%1."/></w:lvl></w:abstractNum>'
            '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>'
        ),
    }
    parts.update(extra or {})
    return make_docx(parts)


def _runs(p: Paragraph) -> str:
    return "".join(r.text for r in p.runs)


def _mixed() -> str:
    return (
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/>'
        '</w:numPr></w:pPr><w:r><w:rPr><w:b/></w:rPr><w:t>A😀</w:t></w:r>'
        '<w:bookmarkStart w:id="1" w:name="mark"/>'
        '<w:commentRangeStart w:id="0"/>'
        f'<w:r><w:rPr><w:i/></w:rPr>{_picture()}</w:r>'
        '<w:r><w:t>B</w:t></w:r>'
        f'<w:r>{_picture()}</w:r>'
        '<w:commentRangeEnd w:id="0"/><w:bookmarkEnd w:id="1"/>'
        '<w:r><w:commentReference w:id="0"/></w:r><w:r><w:t>C</w:t></w:r></w:p>'
    )


def test_body_mixed_inline_synthetic_roundtrip_markers_list_and_media() -> None:
    data = _package(_mixed(), {"word/comments.xml": COMMENTS_XML})
    options = RunImportOpts(collect_media_bytes=True)
    imported = run_import(data, opts=options)
    assert len(imported.doc.blocks) == 1
    para = imported.doc.blocks[0]
    assert isinstance(para, Paragraph)
    assert _runs(para) == "A😀\ufffcB\ufffcC"
    assert para.style.list is not None
    images = [r for r in para.runs if r.style.inline_image is not None]
    assert len(images) == 2 and images[0].style.italic is True
    assert para.runs[0].style.bold is True

    def markers(doc) -> None:
        assert doc.bookmarks is not None and doc.comments is not None
        bookmark = doc.bookmarks["mark"]
        comment = doc.comments["0"]
        assert (bookmark.start.offset, bookmark.end.offset) == (3, 6)
        assert comment.start is not None and comment.end is not None
        assert (comment.start.offset, comment.end.offset) == (3, 6)

    markers(imported.doc)
    exported = write_docx(imported.doc, {m.src: m.bytes for m in imported.media}).bytes
    with ZipFile(BytesIO(exported)) as archive:
        xml = archive.read("word/document.xml").decode()
        rels = archive.read("word/_rels/document.xml.rels").decode()
        assert xml.count("<wp:inline") == 2
        assert xml.index("A😀") < xml.index("<wp:inline") < xml.rindex("<wp:inline")
        assert "relationships/image" in rels
        assert any(
            archive.read(n) == PNG_1PX
            for n in archive.namelist()
            if n.startswith("word/media/")
        )
    restored = run_import(exported, opts=options)
    assert isinstance(restored.doc.blocks[0], Paragraph)
    assert _runs(restored.doc.blocks[0]) == "A😀\ufffcB\ufffcC"
    assert sum(r.style.inline_image is not None for r in restored.doc.blocks[0].runs) == 2
    markers(restored.doc)


def test_body_mixed_inline_synthetic_image_only_anchors_vml_and_cell_mixed_stays_inline() -> None:
    vml = (
        '<w:pict><v:shape style="width:90pt;height:45pt">'
        '<v:imagedata r:id="img"/></v:shape></w:pict>'
    )
    body = (
        f'<w:p><w:r>{_picture()}</w:r></w:p>'
        f'<w:p><w:r><w:t>A</w:t>{_picture(anchored=True)}<w:t>B</w:t></w:r></w:p>'
        f'<w:p><w:r><w:t>A</w:t>{vml}<w:t>B</w:t></w:r></w:p>'
        f'<w:tbl><w:tr><w:tc><w:p><w:r><w:t>A</w:t>{_picture()}'
        '<w:t>B</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
    )
    doc = run_import(_package(body)).doc
    assert isinstance(doc.blocks[0], ImageBlock)
    assert [type(b) for b in doc.blocks[1:7]] == [
        Paragraph, ImageBlock, Paragraph, Paragraph, ImageBlock, Paragraph
    ]
    table = doc.blocks[-1]
    assert isinstance(table, TableBlock)
    cell_blocks = table.rows[0].cells[0].blocks
    assert [type(b) for b in cell_blocks] == [Paragraph]
    assert _runs(cell_blocks[0]) == "A\ufffcB"
    assert cell_blocks[0].runs[1].style.inline_image is not None


def test_table_cell_inline_image_caption_wraps_without_block_gap() -> None:
    body = (
        '<w:tbl><w:tblPr><w:tblW w:w="2882" w:type="dxa"/></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="2882"/></w:tblGrid>'
        '<w:tr><w:tc><w:tcPr><w:tcW w:w="2882" w:type="dxa"/>'
        '<w:tcMar><w:top w:w="55"/><w:left w:w="55"/>'
        '<w:bottom w:w="55"/><w:right w:w="55"/></w:tcMar></w:tcPr>'
        f'<w:p><w:r>{_picture(1757519, 1757519)}<w:t>cap</w:t></w:r></w:p>'
        "</w:tc></w:tr></w:tbl>"
    )
    result = run_import(_package(body), opts=RunImportOpts(collect_media_bytes=True))
    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    cell_blocks = table.rows[0].cells[0].blocks
    assert [type(b) for b in cell_blocks] == [Paragraph]
    para = cell_blocks[0]
    assert _runs(para) == "\ufffccap"
    image = para.runs[0].style.inline_image
    assert image is not None
    assert image.width_px == pytest.approx(1757519 / 914400 * 96, abs=0.05)

    layout = create_layout_engine().layout(result.doc)
    placed_table = next(
        b for p in layout.pages for b in p.blocks if b.block_id == table.id
    )
    assert placed_table.table is not None
    placed = next(
        b
        for row in placed_table.table.rows
        for cell in row.cells
        for b in cell.blocks
        if b.block_id == para.id
    )
    assert len(placed.lines) == 2
    assert placed.lines[0].fragments[0].style.inline_image is not None
    assert "".join(f.text for f in placed.lines[1].fragments) == "cap"
    assert placed.lines[1].y == pytest.approx(
        placed.lines[0].y + placed.lines[0].height, abs=0.01
    )


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_body_mixed_inline_synthetic_notes_keep_block_images(kind: str) -> None:
    doc = run_import(_source(kind, image=True)).doc
    notes = getattr(doc, f"{kind}s")
    assert notes is not None
    blocks = next(iter(notes.values()))
    assert any(isinstance(b, ImageBlock) for b in blocks)
    assert any(isinstance(b, Paragraph) and "note text" in _runs(b) for b in blocks)


def test_body_mixed_inline_synthetic_header_footer_keep_block_images() -> None:
    mixed = f'<w:p><w:r><w:t>A</w:t>{_picture()}<w:t>B</w:t></w:r></w:p>'
    body = (
        '<w:p><w:r><w:t>body</w:t></w:r></w:p><w:sectPr>'
        '<w:headerReference w:type="default" r:id="hdr"/>'
        '<w:footerReference w:type="default" r:id="ftr"/></w:sectPr>'
    )
    rels = rels_xml([
        RelSpec("hdr", REL_TYPES.header, "header1.xml"),
        RelSpec("ftr", REL_TYPES.footer, "footer1.xml"),
    ])
    img_rels = rels_xml([RelSpec("img", REL_TYPES.image, "media/image.png")])
    doc = run_import(_package(body, {
        "word/_rels/document.xml.rels": rels,
        "word/header1.xml": header_part_xml(mixed),
        "word/footer1.xml": footer_part_xml(mixed),
        "word/_rels/header1.xml.rels": img_rels,
        "word/_rels/footer1.xml.rels": img_rels,
    })).doc
    for story in (doc.section.header, doc.section.footer):
        assert story is not None
        assert [type(b) for b in story] == [Paragraph, ImageBlock, Paragraph]


def test_body_mixed_inline_synthetic_textbox_keeps_existing_inline_images() -> None:
    body = (
        '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="2743200" cy="914400"/>'
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/'
        'word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr/>'
        '<wps:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></wps:spPr>'
        '<wps:txbx><w:txbxContent><w:p><w:r><w:t>A</w:t></w:r>'
        f'<w:r>{_picture()}</w:r><w:r><w:t>B</w:t></w:r></w:p>'
        '</w:txbxContent></wps:txbx><wps:bodyPr/></wps:wsp>'
        '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'
    )
    doc = run_import(_package(body)).doc
    shape = next(b for b in doc.blocks if isinstance(b, ShapeBlock))
    assert shape.text is not None
    para = shape.text.blocks[0]
    assert _runs(para) == "A\ufffcB"
    assert para.runs[1].style.inline_image is not None


def test_body_mixed_inline_synthetic_pdf_baseline_and_wide_wrapping() -> None:
    body = (
        f'<w:p><w:r><w:t>Before</w:t>{_picture()}<w:t>After</w:t></w:r></w:p>'
        f'<w:p><w:r><w:t>Before</w:t>{_picture(6350000, 1016000)}'
        '<w:t>After</w:t></w:r></w:p>'
    )
    result = run_import(_package(body), opts=RunImportOpts(collect_media_bytes=True))
    assert len(result.doc.blocks) == 2
    layout = create_layout_engine().layout(result.doc)
    second = next(
        b for p in layout.pages for b in p.blocks if b.block_id == result.doc.blocks[1].id
    )
    assert len(second.lines) == 3
    assert second.lines[1].fragments[0].width == pytest.approx(500 * 4 / 3, abs=0.02)
    pdf = run_pdf_export(result.doc, images={m.src: m.bytes for m in result.media})
    page = pymupdf.open(stream=pdf.bytes, filetype="pdf")[0]
    images = page.get_image_info()
    assert len(images) == 2
    spans = [
        s for b in page.get_text("dict")["blocks"] if b["type"] == 0
        for line in b["lines"] for s in line["spans"]
    ]
    before = [s for s in spans if "Before" in s["text"]]
    after = [s for s in spans if "After" in s["text"]]
    assert len(before) == len(after) == 2
    assert images[0]["bbox"][3] == pytest.approx(before[0]["origin"][1], abs=0.02)
    assert after[0]["origin"][1] == pytest.approx(before[0]["origin"][1], abs=0.02)
    assert images[1]["bbox"][2] - images[1]["bbox"][0] == pytest.approx(500, abs=0.03)
    assert before[1]["origin"][1] < images[1]["bbox"][1] < after[1]["origin"][1]
