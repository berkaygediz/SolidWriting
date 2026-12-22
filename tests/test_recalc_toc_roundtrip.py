# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A17b2 regression tests: TOC recalculation and refresh on open/export."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import replace

import pymupdf
import pytest
from docx_fixture import simple_docx

from solidwriting.editor.commands import insert_toc_cmd
from solidwriting.editor.state import EditorState
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.recalc.generate_toc_docx import generate_toc_in_docx
from solidwriting.formats.recalc.patch_toc_docx import patch_toc_page_numbers
from solidwriting.formats.recalc.recalc_toc import recalc_toc, refresh_toc
from solidwriting.formats.recalc.zip_sync import unzip_sync
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
    TocEntry,
)
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition
from solidwriting.model.text import text_of_runs
from solidwriting.model.toc import (
    TocOptions,
    TocSwitches,
    build_toc_paragraphs,
    toc_heading_level,
)
from solidwriting.ui.toc_properties import TocPropertiesOptions, show_toc_properties

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


def heading(block_id: str, text: str, **style: object) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=replace(CHAR, bold=True)),),
        style=replace(PARA, named_style="heading1", **style),
    )


def plain(block_id: str, text: str, **style: object) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=replace(PARA, **style),
    )


def bookmark_to(block_id: str, length: int) -> BookmarkRange:
    return BookmarkRange(
        start=DocPosition(block_id=block_id, offset=0),
        end=DocPosition(block_id=block_id, offset=length),
    )


def test_recalc_toc_uses_style_target_for_styled_entry_with_cached_number() -> None:
    before = plain("before", "Before")
    entry = Paragraph(
        id="toc1",
        revision=2,
        runs=(
            Run(text="Chapter One", style=replace(CHAR, bold=True)),
            Run(text="\t9", style=replace(CHAR, italic=True)),
        ),
        style=replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
    )
    after = plain("after", "After", space_before_px=7.0)
    doc = Document(
        section=SECTION,
        blocks=(before, entry, after, heading("h1", "Chapter One")),
    )

    out = recalc_toc(doc)

    assert out.changed == 1
    new_before, new_entry, new_after, new_heading = out.doc.blocks
    assert new_before is before
    assert new_after is after
    assert new_heading is doc.blocks[3]
    assert isinstance(new_entry, Paragraph)
    assert text_of_runs(new_entry.runs) == "Chapter One\t1"
    assert new_entry.id == "toc1"
    assert new_entry.revision == 3
    assert new_entry.style.toc_entry == TocEntry(target_id="h1", level=1)
    assert new_entry.runs[0].style.bold is True
    assert new_entry.runs[-1].style.italic is True


def test_recalc_toc_updates_entry_inside_table_cell_preserving_table() -> None:
    cell_entry = Paragraph(
        id="toc-cell-entry",
        revision=0,
        runs=(
            Run(text="Cell Heading", style=replace(CHAR, link="#_Toc1")),
            Run(text="\t8", style=CHAR),
        ),
        style=replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
    )
    table = TableBlock(
        id="tbl",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c0", blocks=(cell_entry,)),)),),
    )
    doc = Document(
        section=SECTION,
        blocks=(table, heading("h1", "Cell Heading")),
        bookmarks={"_Toc1": bookmark_to("h1", len("Cell Heading"))},
    )

    out = recalc_toc(doc)

    assert out.changed == 1
    new_table = out.doc.blocks[0]
    assert isinstance(new_table, TableBlock)
    assert new_table.id == "tbl"
    new_entry = new_table.rows[0].cells[0].blocks[0]
    assert isinstance(new_entry, Paragraph)
    assert new_entry.id == "toc-cell-entry"
    assert text_of_runs(new_entry.runs) == "Cell Heading\t1"


def test_recalc_toc_rewrites_cached_number_with_custom_separator() -> None:
    entry = Paragraph(
        id="toc1",
        revision=0,
        runs=(
            Run(text="Chapter One", style=replace(CHAR, link="#_Toc1")),
            Run(text="—9", style=replace(CHAR, italic=True)),
        ),
        style=PARA,
    )
    doc = Document(
        section=SECTION,
        blocks=(entry, heading("h1", "Chapter One", page_break_before=True)),
        bookmarks={"_Toc1": bookmark_to("h1", len("Chapter One"))},
        toc_instruction=' TOC \\o "1-3" \\p "—" ',
    )

    out = recalc_toc(doc)

    new_entry = out.doc.blocks[0]
    assert isinstance(new_entry, Paragraph)
    assert text_of_runs(new_entry.runs) == "Chapter One—2"
    assert new_entry.runs[-1].style.italic is True


def test_refresh_toc_renames_entry_preserving_run_and_paragraph_formatting() -> None:
    entry = Paragraph(
        id="toc1",
        revision=1,
        runs=(
            Run(
                text="Old title",
                style=replace(CHAR, font_family="Verdana", font_size_px=15.0, bold=True),
            ),
            Run(text="\t3", style=replace(CHAR, italic=True)),
        ),
        style=replace(PARA, named_style="TOC 1", toc_entry=TocEntry(target_id="h1", level=1)),
    )
    before = plain("before", "Intro", space_after_px=4.0)
    after = plain("after", "Outro", align="center")
    doc = Document(
        section=SECTION,
        blocks=(before, entry, heading("h1", "New title"), after),
    )

    out = refresh_toc(doc, layout=False)

    assert out.changed == 1
    new_before, new_entry, new_heading, new_after = out.doc.blocks
    assert new_before is before
    assert new_after is after
    assert new_heading is doc.blocks[2]
    assert isinstance(new_entry, Paragraph)
    assert new_entry.id == "toc1"
    assert new_entry.revision == 2
    assert text_of_runs(new_entry.runs) == "New title\t3"
    assert new_entry.runs[0].style.font_family == "Verdana"
    assert new_entry.runs[0].style.font_size_px == 15.0
    assert new_entry.runs[0].style.bold is True
    assert new_entry.runs[-1].style.italic is True
    assert new_entry.style.named_style == "TOC 1"
    assert new_entry.style.toc_entry == TocEntry(target_id="h1", level=1)


def test_refresh_toc_leaves_non_toc_linked_paragraph_untouched() -> None:
    linked_body = Paragraph(
        id="body-link",
        revision=0,
        runs=(
            Run(text="See ", style=CHAR),
            Run(text="target", style=replace(CHAR, link="#_Toc1")),
            Run(text=" for details.", style=CHAR),
        ),
        style=PARA,
    )
    doc = Document(
        section=SECTION,
        blocks=(
            linked_body,
            heading("h1", "Different heading"),
        ),
        bookmarks={"_Toc1": bookmark_to("h1", len("Different heading"))},
    )

    out = refresh_toc(doc, layout=False)

    assert out.changed == 0
    assert out.doc is doc
    new_body = out.doc.blocks[0]
    assert isinstance(new_body, Paragraph)
    assert text_of_runs(new_body.runs) == "See target for details."
    assert new_body is linked_body


def test_refresh_toc_updates_labels_and_page_numbers_with_custom_separator() -> None:
    entry = Paragraph(
        id="toc1",
        revision=0,
        runs=(
            Run(text="Old title", style=replace(CHAR, link="#_Toc1")),
            Run(text="—9", style=replace(CHAR, italic=True)),
        ),
        style=replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
    )
    body = plain("body", "Body between TOC and heading")
    doc = Document(
        section=SECTION,
        blocks=(entry, body, heading("h1", "New title", page_break_before=True)),
        bookmarks={"_Toc1": bookmark_to("h1", len("New title"))},
        toc_instruction=' TOC \\o "1-3" \\p "—" ',
    )

    out = refresh_toc(doc)

    assert out.changed == 1
    assert out.doc.blocks[1] is body
    new_entry = out.doc.blocks[0]
    assert isinstance(new_entry, Paragraph)
    assert text_of_runs(new_entry.runs) == "New title—2"
    assert new_entry.runs[-1].style.italic is True


def test_refresh_toc_adds_new_heading_and_removes_old_heading_preserving_neighbors() -> None:
    title = Paragraph(
        id="toc-title",
        revision=0,
        runs=(Run(text="Contents", style=replace(CHAR, font_size_px=20.0, bold=True)),),
        style=replace(PARA, named_style="tocTitle"),
    )
    entry_style = replace(PARA, toc_entry=TocEntry(target_id="h1", level=1))
    e1 = Paragraph(
        id="e1",
        revision=0,
        runs=(
            Run(text="Alpha", style=replace(CHAR, font_family="Verdana", font_size_px=15.0)),
        ),
        style=entry_style,
    )
    e2 = Paragraph(
        id="e2",
        revision=0,
        runs=(
            Run(text="Beta", style=replace(CHAR, font_family="Verdana", font_size_px=15.0)),
        ),
        style=replace(entry_style, toc_entry=TocEntry(target_id="h2", level=1)),
    )
    intro = plain("intro", "Intro paragraph", space_after_px=9.0)
    outro = plain("outro", "Outro paragraph", align="center")
    doc = Document(
        section=SECTION,
        blocks=(
            intro,
            title,
            e1,
            e2,
            heading("h1", "Alpha"),
            heading("h3", "Gamma"),
            outro,
        ),
    )

    out = refresh_toc(doc, layout=False)

    assert out.doc.blocks[0] is intro
    assert out.doc.blocks[-1] is outro
    paragraphs = [b for b in out.doc.blocks if isinstance(b, Paragraph)]
    titles = [p for p in paragraphs if p.style.named_style == "tocTitle"]
    assert [text_of_runs(p.runs) for p in titles] == ["Contents"]
    entries = [p for p in paragraphs if p.style.toc_entry is not None]
    assert [p.style.toc_entry.target_id for p in entries if p.style.toc_entry] == ["h1", "h3"]
    assert [text_of_runs(p.runs) for p in entries] == ["Alpha", "Gamma"]
    assert entries[0].runs[0].style.font_family == "Verdana"
    assert entries[0].runs[0].style.font_size_px == 15.0
    assert any(p.id == "h3" for p in paragraphs)


def test_docx_export_refreshes_heading_label_page_number_and_keeps_body() -> None:
    entry = Paragraph(
        id="toc1",
        revision=0,
        runs=(Run(text="Old heading", style=CHAR),),
        style=replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
    )
    intro = plain("intro", "Intro retained")
    outro = plain("outro", "Outro retained")
    doc = Document(
        section=SECTION,
        blocks=(
            intro,
            entry,
            heading("h1", "Fresh heading", page_break_before=True),
            outro,
        ),
    )

    result = run_export(doc, "docx")

    with zipfile.ZipFile(io.BytesIO(result.bytes)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert xml.count("<w:t>Fresh heading</w:t>") >= 2
    assert "Old heading" not in xml
    assert "Intro retained" in xml
    assert "Outro retained" in xml
    pageref_at = xml.find("PAGEREF ")
    assert pageref_at >= 0
    m = re.search(r"<w:t[^>]*>([0-9]+)</w:t>", xml[pageref_at:])
    assert m is not None
    assert m.group(1) == "2"


def test_pdf_export_refreshes_heading_label() -> None:
    entry = Paragraph(
        id="toc1",
        revision=0,
        runs=(Run(text="Old heading", style=CHAR),),
        style=replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
    )
    doc = Document(
        section=SECTION,
        blocks=(
            entry,
            heading("h1", "Fresh heading", page_break_before=True),
            plain("body", "Body retained"),
        ),
    )

    result = run_export(doc, "pdf")
    pdf = pymupdf.open(stream=result.bytes, filetype="pdf")
    try:
        text = "\n".join(page.get_text() for page in pdf)
    finally:
        pdf.close()
    assert "Fresh heading" in text
    assert "Old heading" not in text
    assert "Body retained" in text


def test_import_open_refreshes_stale_toc_label_from_heading() -> None:
    body = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r></w:p>'
        '<w:p><w:hyperlink w:anchor="_Toc1"><w:r><w:t>Stale heading</w:t></w:r>'
        "<w:r><w:tab/><w:t>3</w:t></w:r></w:hyperlink>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:bookmarkStart w:id="1" w:name="_Toc1"/>'
        "<w:r><w:t>Current heading</w:t></w:r>"
        '<w:bookmarkEnd w:id="1"/></w:p>'
    )

    result = run_import(simple_docx(body))

    entries = [
        b
        for b in result.doc.blocks
        if isinstance(b, Paragraph) and b.style.toc_entry is not None
    ]
    assert len(entries) == 1
    assert text_of_runs(entries[0].runs) == "Current heading"
    assert result.toc_changed == 1


def test_insert_toc_cmd_accepts_a_single_heading_without_title() -> None:
    doc = Document(
        section=SECTION,
        blocks=(heading("h1", "Only Heading"), plain("body", "body")),
    )
    state = EditorState(doc=doc, selection=None)

    txn = insert_toc_cmd(TocOptions(title=None))(state)

    assert txn is not None
    after = doc
    for op in txn.ops:
        after = apply_op(after, op).doc
    entries = [
        b
        for b in after.blocks
        if isinstance(b, Paragraph) and b.style.toc_entry is not None
    ]
    assert len(entries) == 1
    assert text_of_runs(entries[0].runs) == "Only Heading"


def test_max_level_option_caps_document_toc_instruction_range() -> None:
    def heading_at(block_id: str, text: str, level: int) -> Paragraph:
        return Paragraph(
            id=block_id,
            revision=0,
            runs=(Run(text=text, style=CHAR),),
            style=replace(PARA, named_style=f"heading{level}"),
        )

    doc = Document(
        section=SECTION,
        blocks=(
            heading_at("h1", "One", 1),
            heading_at("h2", "Two", 2),
            heading_at("h3", "Three", 3),
        ),
        toc_instruction=' TOC \\o "1-5" ',
    )

    entries = [
        p
        for p in build_toc_paragraphs(doc, TocOptions(title=None, max_level=1))
        if p.style.toc_entry
    ]

    assert [
        p.style.toc_entry.target_id for p in entries if p.style.toc_entry
    ] == ["h1"]


def test_toc_refresh_notice_reports_changed_entries_and_is_none_when_current() -> None:
    from solidwriting.formats.recalc.recalc_toc import toc_refresh_notice

    doc = Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="toc1",
                revision=0,
                runs=(Run(text="Old", style=CHAR),),
                style=replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
            ),
            heading("h1", "New"),
        ),
    )
    changed = refresh_toc(doc, layout=False)
    assert toc_refresh_notice(changed) == (
        "Table of contents updated (1 heading)."
    )
    current = refresh_toc(changed.doc, layout=False)
    assert toc_refresh_notice(current) is None


def test_heading_ten_style_resolves_as_level_ten_not_level_one() -> None:
    doc = Document(section=SECTION, blocks=())
    p = Paragraph(
        id="p",
        revision=0,
        runs=(Run(text="Heading Ten", style=CHAR),),
        style=replace(PARA, named_style="Heading 10"),
    )
    assert toc_heading_level(p, doc) == 10
    p2 = replace(p, style=replace(PARA, named_style="Heading10"))
    assert toc_heading_level(p2, doc) == 10


def test_toc_properties_preview_escapes_quotes_and_backslashes_in_separator() -> None:
    handle = show_toc_properties(
        TocPropertiesOptions(
            initial=TocSwitches(separator='a"b\\c'),
            on_apply=lambda _sw: None,
        )
    )
    try:
        preview = handle.instruction.text()
    finally:
        handle.close()
    assert '\\p "a\\"b\\\\c"' in preview


def test_generate_toc_a17b2_entity_encoded_instruction_survives_once() -> None:
    toc_field = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve">'
        " TOC \\o &quot;1-3&quot; \\h </w:instrText></w:r>"
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Press F9</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    heading_xml = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:bookmarkStart w:id="1" w:name="_Toc1"/>'
        "<w:r><w:t>Chapter One</w:t></w:r>"
        '<w:bookmarkEnd w:id="1"/></w:p>'
    )
    out = generate_toc_in_docx(simple_docx(toc_field + heading_xml))

    assert out.generated == 1
    xml = unzip_sync(out.bytes)["word/document.xml"].decode("utf-8")
    assert "&amp;quot;" not in xml
    assert 'TOC \\o "1-3" \\h' in xml
    assert "PAGEREF _Toc1" in xml


def test_patch_toc_entity_encoded_cached_number_is_rewritten() -> None:
    body = (
        "<w:p>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve">'
        ' HYPERLINK \\l "_Toc&#49;" </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Chapter One</w:t></w:r><w:r><w:tab/></w:r>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> PAGEREF _Toc&#49; \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>&#57;</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        "</w:p>"
    )
    src = simple_docx(body)

    out = patch_toc_page_numbers(src, {"_Toc1": "5"})

    assert out.changed == 1
    assert out.skipped == 0
    assert run_import(out.bytes).doc.blocks[0].kind == "paragraph"
    entry = run_import(out.bytes).doc.blocks[0]
    assert isinstance(entry, Paragraph)
    assert text_of_runs(entry.runs) == "Chapter One\t5"


def test_patch_toc_fldsimple_pageref_result_is_rewritten() -> None:
    body = (
        "<w:p>"
        '<w:fldSimple w:instr=" PAGEREF _Toc1 \\h ">'
        "<w:r><w:t>9</w:t></w:r>"
        "</w:fldSimple>"
        "</w:p>"
    )
    src = simple_docx(body)

    out = patch_toc_page_numbers(src, {"_Toc1": "4"})

    assert out.changed == 1
    entry = run_import(out.bytes).doc.blocks[0]
    assert isinstance(entry, Paragraph)
    assert text_of_runs(entry.runs) == "4"


def test_generate_toc_a17b2_fldsimple_toc_field_is_recognized() -> None:
    toc_field = (
        '<w:p><w:fldSimple w:instr=" TOC \\o &quot;1-3&quot; \\h ">'
        "<w:r><w:t>Press F9</w:t></w:r>"
        "</w:fldSimple></w:p>"
    )
    heading_xml = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:bookmarkStart w:id="1" w:name="_Toc1"/>'
        "<w:r><w:t>Chapter One</w:t></w:r>"
        '<w:bookmarkEnd w:id="1"/></w:p>'
    )
    out = generate_toc_in_docx(simple_docx(toc_field + heading_xml))

    assert out.generated == 1
    xml = unzip_sync(out.bytes)["word/document.xml"].decode("utf-8")
    assert 'TOC \\o "1-3" \\h' in xml
    assert "PAGEREF _Toc1" in xml


def test_generate_toc_a17b2_direct_outline_heading_gets_its_own_bookmark() -> None:
    toc_field = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Press F9</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    direct = (
        '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr>'
        "<w:r><w:t>Direct heading</w:t></w:r></w:p>"
    )
    styled = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:outlineLvl w:val="0"/></w:pPr>'
        "<w:r><w:t>Styled heading</w:t></w:r></w:p>"
    )
    out = generate_toc_in_docx(simple_docx(toc_field + direct + styled))

    assert out.generated == 2
    assert out.bookmarks_synthesized == 2
    xml = unzip_sync(out.bytes)["word/document.xml"].decode("utf-8")
    direct_para = re.search(
        r'<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr>.*?</w:p>',
        xml,
        re.S,
    )
    styled_para = re.search(
        r'<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:outlineLvl w:val="0"/></w:pPr>'
        r".*?</w:p>",
        xml,
        re.S,
    )
    assert direct_para is not None and styled_para is not None
    assert 'w:name="_SwToc0"' in direct_para.group(0)
    assert "Direct heading" in direct_para.group(0)
    assert 'w:name="_SwToc1"' in styled_para.group(0)
    assert "Styled heading" in styled_para.group(0)
    assert "PAGEREF _SwToc0" in xml
    assert "PAGEREF _SwToc1" in xml


def test_generate_toc_a17b2_synth_bookmark_avoids_existing_ids_and_names() -> None:
    toc_field = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Press F9</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    existing = (
        '<w:p><w:bookmarkStart w:id="900000" w:name="_SwToc0"/>'
        "<w:r><w:t>Existing bookmark</w:t></w:r>"
        '<w:bookmarkEnd w:id="900000"/></w:p>'
    )
    heading_xml = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>New heading</w:t></w:r></w:p>"
    )
    out = generate_toc_in_docx(simple_docx(toc_field + existing + heading_xml))

    assert out.generated == 1
    assert out.bookmarks_synthesized == 1
    xml = unzip_sync(out.bytes)["word/document.xml"].decode("utf-8")
    assert 'w:id="900000" w:name="_SwToc0"' in xml
    assert xml.count('w:name="_SwToc0"') == 1
    assert xml.count('w:id="900000"') == 2  # start + end of the existing bookmark
    assert 'PAGEREF _SwToc0' not in xml
    assert re.search(r"PAGEREF _SwToc\d+", xml) is not None


def test_patch_toc_skips_empty_leading_result_run_before_number() -> None:
    body = (
        "<w:p>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> PAGEREF _Toc1 \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t></w:t></w:r><w:r><w:t>9</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        "</w:p>"
    )
    src = simple_docx(body)

    out = patch_toc_page_numbers(src, {"_Toc1": "4"})

    assert out.changed == 1
    entry = run_import(out.bytes).doc.blocks[0]
    assert isinstance(entry, Paragraph)
    assert text_of_runs(entry.runs) == "4"
