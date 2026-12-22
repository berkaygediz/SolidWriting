# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Controls for section-start semantics and column flow, not nextColumn support."""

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


def _paragraph(name: str, *, column_break: bool = False) -> Paragraph:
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
            column_break_before=column_break,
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


def test_p1_section_control_types_belong_to_their_own_sections_on_roundtrip() -> None:
    source = _source(
        '<w:p><w:pPr><w:sectPr><w:type w:val="evenPage"/>'
        '<w:cols w:num="2"/></w:sectPr></w:pPr><w:r><w:t>one</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:sectPr><w:type w:val="continuous"/>'
        '<w:cols w:num="3"/></w:sectPr></w:pPr><w:r><w:t>two</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>three</w:t></w:r></w:p>'
        '<w:sectPr><w:type w:val="oddPage"/><w:cols w:num="4"/></w:sectPr>'
    )
    doc = run_import(source).doc
    sections = resolve_sections(doc)
    assert [s.break_type for s in sections] == ["evenPage", "continuous", "oddPage"]
    assert [s.props.columns.count for s in sections if s.props.columns] == [2, 3, 4]
    result = run_import(write_docx(doc).bytes).doc
    again = resolve_sections(result)
    assert [s.break_type for s in again] == ["evenPage", "continuous", "oddPage"]
    assert [s.props.columns.count for s in again if s.props.columns] == [2, 3, 4]
    with ZipFile(BytesIO(write_docx(doc).bytes)) as archive:
        xml = archive.read("word/document.xml").decode()
    assert all(f'w:val="{kind}"' in xml for kind in ("evenPage", "continuous", "oddPage"))


def test_p1_section_control_inline_column_rollover_and_incremental() -> None:
    section = SectionProps(
        page_width_px=400, page_height_px=500,
        margin_px=PageMargins(top=30, right=30, bottom=30, left=30),
        columns=ColumnsSpec(count=2, gap_px=20),
    )
    first, second, third = (
        _paragraph("first"), _paragraph("second", column_break=True),
        _paragraph("third", column_break=True),
    )
    doc = Document(section=section, blocks=(first, second, third))
    engine = create_layout_engine()
    layout = engine.layout(doc)
    assert len(layout.pages) == 2
    p0, p1 = layout.pages
    assert [block.block_id for block in p0.blocks] == ["first", "second"]
    assert [block.block_id for block in p1.blocks] == ["third"]
    assert p0.blocks[1].x > p0.blocks[0].x
    assert p1.blocks[0].x == p0.blocks[0].x
    edited = replace(doc, blocks=(replace(first, revision=1), second, third))
    assert engine.layout(edited, dirty_block_ids=("first",), dirty_block_indices=(0,)) == (
        create_layout_engine().layout(edited)
    )


def test_p1_section_control_page_transition_uses_new_section_geometry() -> None:
    section = SectionProps(
        page_width_px=400, page_height_px=500,
        margin_px=PageMargins(top=30, right=30, bottom=30, left=30),
        columns=ColumnsSpec(count=3, gap_px=20),
    )
    first = _paragraph("first")
    first = replace(first, style=replace(first.style, section_break=SectionBreak(
        type="nextPage", props=SectionPatch(
            columns=ColumnsSpec(count=2, gap_px=20), page_width_px=500,
        ),
    )))
    doc = Document(section=section, blocks=(first, _paragraph("after")))
    sections = resolve_sections(doc)
    assert [s.props.page_width_px for s in sections] == [500, 400]
    layout = create_layout_engine().layout(doc)
    assert [p.width_px for p in layout.pages] == [500, 400]
