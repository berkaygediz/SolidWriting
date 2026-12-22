# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""nextColumn section breaks are recognized, kept and round-tripped.

Tier 1: the break round-trips through model and DOCX and the engine treats a
nextColumn break with an empty current column as a no-op, never forcing a
page like a page break would. Tier 2: a nextColumn break advances to the
next newspaper column and rolls over to the first column of a fresh page
when the cursor already sits in the last column.
"""

from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

from docx_fixture import CONTENT_TYPES_XML, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    ColumnsSpec,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
)
from solidwriting.model.sections import resolve_sections


def _paragraph(name: str) -> Paragraph:
    return Paragraph(
        id=name,
        revision=0,
        runs=(Run(text=name, style=CharStyle(
            font_family="Georgia, serif", font_size_px=14, bold=False,
            italic=False, underline=False, strikethrough=False, color="#000000",
        )),),
        style=ParaStyle(
            align="left", line_height=1.2, space_before_px=0,
            space_after_px=0, indent_first_line_px=0, indent_left_px=0,
        ),
    )


def _source(body: str) -> bytes:
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body>' + body + '</w:body></w:document>'
    )
    return make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": xml,
        "word/_rels/document.xml.rels": rels_xml([]),
    })


_GEOM = (
    '<w:pgSz w:w="12240" w:h="15840"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
)


def test_next_column_paragraph_section_round_trips() -> None:
    source = _source(
        f'<w:p><w:pPr><w:sectPr><w:type w:val="nextColumn"/>{_GEOM}'
        '<w:cols w:num="2"/></w:sectPr></w:pPr><w:r><w:t>one</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>two</w:t></w:r></w:p>'
        f'<w:sectPr>{_GEOM}<w:cols w:num="3"/></w:sectPr>'
    )
    doc = run_import(source).doc
    sections = resolve_sections(doc)
    assert sections[0].break_type == "nextColumn"
    carrier = next(b for b in doc.blocks if isinstance(b, Paragraph))
    assert carrier.style.section_break is not None
    assert carrier.style.section_break.type == "nextColumn"

    exported = write_docx(doc).bytes
    with ZipFile(BytesIO(exported)) as archive:
        xml = archive.read("word/document.xml").decode()
    assert 'w:val="nextColumn"' in xml

    again = resolve_sections(run_import(exported).doc)
    assert again[0].break_type == "nextColumn"


def test_next_column_body_section_start_type_is_kept() -> None:
    source = _source(
        '<w:p><w:r><w:t>x</w:t></w:r></w:p>'
        f'<w:sectPr><w:type w:val="nextColumn"/>{_GEOM}<w:cols w:num="3"/></w:sectPr>'
    )
    doc = run_import(source).doc
    assert resolve_sections(doc)[-1].break_type == "nextColumn"


def test_continuous_body_section_start_type_is_kept() -> None:
    # Regression: the final body sectPr would drop an even/odd/continuous
    # start type silently.
    source = _source(
        '<w:p><w:r><w:t>x</w:t></w:r></w:p>'
        f'<w:sectPr><w:type w:val="continuous"/>{_GEOM}<w:cols w:num="2"/></w:sectPr>'
    )
    doc = run_import(source).doc
    assert resolve_sections(doc)[-1].break_type == "continuous"


def test_body_section_without_type_exports_no_type() -> None:
    source = _source(
        '<w:p><w:r><w:t>x</w:t></w:r></w:p>'
        f'<w:sectPr>{_GEOM}<w:cols w:num="2"/></w:sectPr>'
    )
    doc = run_import(source).doc
    # w:type defaults to nextPage for the body section; the model therefore
    # reports "nextPage", and the export must omit w:type for that default.
    assert resolve_sections(doc)[-1].break_type == "nextPage"
    exported = write_docx(doc).bytes
    with ZipFile(BytesIO(exported)) as archive:
        xml = archive.read("word/document.xml").decode()
    body_sectpr = xml[xml.rfind("<w:sectPr>"):]
    assert "<w:type" not in body_sectpr


def test_next_column_section_stays_in_flow_like_continuous() -> None:
    section = SectionProps(
        page_width_px=400, page_height_px=500,
        margin_px=PageMargins(top=30, right=30, bottom=30, left=30),
        columns=ColumnsSpec(count=2, gap_px=20),
        # Explicit continuous body: the implicit default final body is nextPage
        # (w:type names the section itself), which forces a page; a continuous
        # final section must stay in flow.
        break_type="continuous",
    )
    first = _paragraph("first")
    first = replace(first, style=replace(first.style, section_break=SectionBreak(
        type="nextColumn",
        props=SectionPatch(columns=ColumnsSpec(count=3, gap_px=20)),
    )))
    doc = Document(section=section, blocks=(first, _paragraph("second")))
    layout = create_layout_engine().layout(doc)
    assert len(layout.pages) == 1
    assert [b.block_id for b in layout.pages[0].blocks] == ["first", "second"]


def test_next_column_advances_to_next_column() -> None:
    section = SectionProps(
        page_width_px=400, page_height_px=500,
        margin_px=PageMargins(top=30, right=30, bottom=30, left=30),
        columns=ColumnsSpec(count=2, gap_px=20),
        break_type="nextColumn",
    )
    first = _paragraph("first")
    first = replace(first, style=replace(first.style, section_break=SectionBreak(
        type="nextColumn",
        props=SectionPatch(columns=ColumnsSpec(count=2, gap_px=20)),
    )))
    doc = Document(section=section, blocks=(first, _paragraph("second")))
    layout = create_layout_engine().layout(doc)
    assert len(layout.pages) == 1
    col0 = next(b for b in layout.pages[0].blocks if b.block_id == "first")
    col1 = next(b for b in layout.pages[0].blocks if b.block_id == "second")
    assert col1.x > col0.x


def test_next_column_rolls_onto_fresh_page_at_last_column() -> None:
    section = SectionProps(
        page_width_px=400, page_height_px=500,
        margin_px=PageMargins(top=30, right=30, bottom=30, left=30),
        columns=ColumnsSpec(count=3, gap_px=20),
        break_type="nextColumn",
    )

    def with_break(name: str) -> Paragraph:
        para = _paragraph(name)
        return replace(para, style=replace(para.style, section_break=SectionBreak(
            type="nextColumn",
            props=SectionPatch(columns=ColumnsSpec(count=3, gap_px=20)),
        )))

    a, b, c = with_break("a"), with_break("b"), with_break("c")
    doc = Document(section=section, blocks=(a, b, c, _paragraph("tail")))
    layout = create_layout_engine().layout(doc)
    assert len(layout.pages) == 2
    assert [b.block_id for b in layout.pages[0].blocks] == ["a", "b", "c"]
    assert [b.block_id for b in layout.pages[1].blocks] == ["tail"]
    tail = layout.pages[1].blocks[0]
    col0 = next(b for b in layout.pages[0].blocks if b.block_id == "a")
    assert tail.x == col0.x
