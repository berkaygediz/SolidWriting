# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX TOC build."""

from __future__ import annotations

import re

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    drawing_xml,
    make_docx,
    rels_xml,
    simple_docx,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Paragraph
from solidwriting.model.text import text_of_runs
from solidwriting.model.toc import TocLevelStyle, TocOptions, TocTitleSpec, generate_toc_into_doc


def empty_toc(range_: str = "1-3", run_pr: str = "") -> str:
    return (
        '<w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve"> TOC {chr(92)}o "{range_}" '
        f"{chr(92)}h {chr(92)}z </w:instrText></w:r>"
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f"<w:r>{run_pr}<w:t>Please press F9 to update the Table of Contents.</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )


def heading(name: str, text: str, level: int = 1, brk: bool = False) -> str:
    page_break = "<w:pageBreakBefore/>" if brk else ""
    bid = re.sub(r"\D", "", name)  # name.replace(/\D/g, "")
    return (
        f'<w:p><w:pPr><w:pStyle w:val="Heading{level}"/>'
        f'<w:outlineLvl w:val="{level - 1}"/>{page_break}</w:pPr>'
        f'<w:bookmarkStart w:id="{bid}" w:name="{name}"/><w:r><w:t>{text}</w:t></w:r>'
        f'<w:bookmarkEnd w:id="{bid}"/></w:p>'
    )


def toc_entries(blocks) -> list[Paragraph]:
    return [b for b in blocks if b.kind == "paragraph" and b.style.toc_entry]


# ---------------------------------------------------------------------------

# caption - must NOT carry a heading style, or it would itself be pulled in as a
# TOC entry.


def toc_caption(text: str = "TABLE OF CONTENTS") -> str:
    return (
        '<w:p><w:pPr><w:jc w:val="center"/></w:pPr>'
        f'<w:r><w:rPr><w:b/></w:rPr><w:t>{text}</w:t></w:r></w:p>'
    )


def text_para(t: str) -> str:
    return f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>"


def sdt_block(alias: str, *paras: str) -> str:
    """
    content control wrapping one or more paragraphs)."""
    return (
        f'<w:sdt><w:sdtPr><w:alias w:val="{alias}"/><w:tag w:val="{alias}"/></w:sdtPr>'
        f'<w:sdtContent>{"".join(paras)}</w:sdtContent></w:sdt>'
    )


def drawing_para(rel_id: str) -> str:
    return f"<w:p><w:r>{drawing_xml(rel_id, 914400, 914400)}</w:r></w:p>"


def cover_noise() -> str:
    """
    the TOC - the shape that made ordinal counting place the anchor ~11 blocks too
    early, before the heading)."""
    return (
        sdt_block("Title", text_para("CM099026 — Property Appraisal Report"))
        + sdt_block(
            "Address", text_para("2876 Example Ave"), text_para("Sample City, State, 00000")
        )
        + sdt_block("Date", text_para("June 2026"))
        + drawing_para("rId1")
        + '<w:tbl><w:tr><w:tc>'
        + text_para("Prepared for")
        + "</w:tc><w:tc>"
        + text_para("Example Client")
        + "</w:tc></w:tr>"
        + '<w:tr><w:tc>'
        + text_para("Parcel")
        + "</w:tc><w:tc>"
        + text_para("00-0000-000")
        + "</w:tc></w:tr></w:tbl>"
        + drawing_para("rId1")
    )


def docx_with_image(body: str) -> bytes:
    """
    carrying a single image rel for the drawings)."""
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId1", type=REL_TYPES.image, target="media/image1.png")]
            ),
            "word/media/image1.png": PNG_1PX,
        }
    )


def toc_entry_para(
    anchor: str, text: str, page: int, style: str = "TOC1", indent_twips: int = 0
) -> str:
    """
    Build one populated TOC entry: a hyperlink to its heading
    bookmark plus a trailing tab/page-number."""
    ind = f'<w:ind w:left="{indent_twips}"/>' if indent_twips else ""
    return (
        f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{ind}</w:pPr>'
        f'<w:hyperlink w:anchor="{anchor}"><w:r><w:t>{text}</w:t></w:r>'
        f'<w:r><w:tab/><w:t>{page}</w:t></w:r></w:hyperlink>'
    )


def _near(expected: float, digits: int) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


# ---------------------------------------------------------------------------


def test_anchors_an_empty_toc_field_and_builds_entries_at_its_location_no_autotitle() -> None:
    r"""
    "anchors an empty TOC field and builds entries at its location (no auto-title)"
    """
    doc = run_import(
        simple_docx(
            empty_toc() + heading("_Toc1", "Chapter One") + heading("_Toc2", "Chapter Two", 1, True)
        )
    ).doc
    assert doc.toc_instruction is not None
    assert doc.toc_anchor_block_id == doc.blocks[0].id  # the empty TOC paragraph
    assert len(toc_entries(doc.blocks)) == 0  # nothing built yet
    h1 = doc.blocks[1].id
    h2 = doc.blocks[2].id

    r = generate_toc_into_doc(doc, TocOptions())
    assert r.generated == 2
    entries = toc_entries(r.doc.blocks)
    assert [e.style.toc_entry.target_id for e in entries] == [h1, h2]
    # empty para replaced
    assert any(b.id == doc.toc_anchor_block_id for b in r.doc.blocks) is False
    # No generated title - the doc owns its own "TABLE OF CONTENTS" heading.
    assert (
        any(
            b.kind == "paragraph" and b.style.named_style == "tocTitle" for b in r.doc.blocks
        )
        is False
    )


def test_honors_the_fields_o_range_15_lists_five_levels_not_the_default_three() -> None:
    r"""
    "honors the field's \o range (1-5 lists five levels, not the default three)"
    """
    body = empty_toc("1-5") + "".join(
        heading(f"_Toc{lvl}", f"H{lvl}", lvl) for lvl in (1, 2, 3, 4, 5)
    )
    r = generate_toc_into_doc(run_import(simple_docx(body)).doc, TocOptions())
    assert r.generated == 5
    assert [e.style.toc_entry.level for e in toc_entries(r.doc.blocks)] == [1, 2, 3, 4, 5]


def test_inherits_the_toc_field_paragraphs_font_into_the_built_entries() -> None:
    r"""
    "inherits the TOC field paragraph's font into the built entries"
    """
    # The placeholder run carries Arial 20pt (sz=40 half-points) - entries inherit it
    # instead of the built-in Georgia default.
    run_pr = '<w:rPr><w:rFonts w:ascii="Arial"/><w:sz w:val="40"/></w:rPr>'
    doc = run_import(simple_docx(empty_toc("1-3", run_pr) + heading("_Toc1", "Only"))).doc
    entry = toc_entries(generate_toc_into_doc(doc, TocOptions()).doc.blocks)[0]
    assert re.search("Arial", entry.runs[0].style.font_family)
    assert entry.runs[0].style.font_size_px == _near(26.67, 1)  # 20pt


def test_lets_explicit_tocoptions_override_the_inherited_look_title_and_size() -> None:
    r"""
    "lets explicit TocOptions override the inherited look (title + size)"
    """
    doc = run_import(simple_docx(empty_toc() + heading("_Toc1", "Only"))).doc
    r = generate_toc_into_doc(
        doc,
        TocOptions(
            title=TocTitleSpec(text="Contents"),
            levels={1: TocLevelStyle(char={"font_size_px": 99})},
        ),
    )
    first = r.doc.blocks[0]
    assert isinstance(first, Paragraph)
    assert first.runs[0].text == "Contents"
    assert toc_entries(r.doc.blocks)[0].runs[0].style.font_size_px == 99


def test_anchors_at_the_toc_field_even_with_sdttabledrawing_noise() -> None:
    r"""
    "anchors at the TOC field even with sdt/table/drawing noise"
    """
    # Regression: a C#-rendered report (cover-page <w:sdt>s, a table, drawings)
    # where ordinal counting placed the TOC ~11 blocks too early, before the heading.
    body = (
        cover_noise()
        + toc_caption()
        + "<w:p/>"  # spacer between the caption and the field, like OOXML emits
        + empty_toc()
        + heading("_Toc1", "Introduction")
        + heading("_Toc2", "Methodology", 1, True)
        + heading("_Toc3", "Findings", 2)
    )
    doc = run_import(docx_with_image(body)).doc
    heading_idx = next(
        i
        for i, b in enumerate(doc.blocks)
        if b.kind == "paragraph" and text_of_runs(b.runs).strip() == "TABLE OF CONTENTS"
    )
    anchor_idx = next(i for i, b in enumerate(doc.blocks) if b.id == doc.toc_anchor_block_id)
    assert heading_idx >= 0  # toBeGreaterThanOrEqual(0)
    # The anchor must be the TOC field paragraph, just after its heading (+ a spacer)
    # - NOT pulled forward into the cover-page noise.
    assert anchor_idx > heading_idx
    assert anchor_idx - heading_idx <= 2

    # After building, the first entry lands right after the heading, not pages earlier.
    r = generate_toc_into_doc(doc, TocOptions())
    built_heading_idx = next(
        i
        for i, b in enumerate(r.doc.blocks)
        if b.kind == "paragraph" and text_of_runs(b.runs).strip() == "TABLE OF CONTENTS"
    )
    first_entry_idx = next(
        i for i, b in enumerate(r.doc.blocks) if b.kind == "paragraph" and b.style.toc_entry
    )
    assert r.generated == 3
    assert first_entry_idx > built_heading_idx
    assert first_entry_idx - built_heading_idx <= 2


def test_preserves_an_already_populated_toc_instead_of_rebuilding() -> None:
    r"""
    "preserves an already-populated TOC instead of rebuilding"
    """
    # Regression: a report whose TOC field ALREADY has entries must be preserved
    # (its own styling + layout-recomputed page numbers), NOT rebuilt with defaults.
    # A real TOC field spans its entry paragraphs: begin/instr in the first, end in
    # the last; each entry is a hyperlink to its heading bookmark + a page number.
    body = (
        toc_caption()
        + '<w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr>'
        + '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        + '<w:r><w:instrText xml:space="preserve"> TOC '
        + chr(92)
        + 'o "1-3" '
        + chr(92)
        + "h "
        + chr(92)
        + 'z </w:instrText></w:r>'
        + '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        + '<w:hyperlink w:anchor="_Toc001"><w:r><w:t>Chapter One</w:t></w:r>'
        + "<w:r><w:tab/><w:t>1</w:t></w:r></w:hyperlink>"
        + "</w:p>"
        + toc_entry_para("_Toc002", "Section 1.1", 2, "TOC2", 220)
        + '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        + heading("_Toc001", "Chapter One")
        + heading("_Toc002", "Section 1.1", 2)
    )
    doc = run_import(simple_docx(body)).doc
    before = toc_entries(doc.blocks)
    assert len(before) == 2  # imported entries were marked as tocEntry
    assert doc.toc_anchor_block_id is None  # populated → no empty-field anchor

    r = generate_toc_into_doc(doc, TocOptions())
    assert r.generated == 0  # preserved, not regenerated
    # Same entry blocks (identical ids ⇒ untouched; a rebuild would mint fresh ids).
    assert [e.id for e in toc_entries(r.doc.blocks)] == [e.id for e in before]


def test_never_lists_an_image_or_table_as_a_toc_entry() -> None:
    r"""
    "never lists an image or table as a TOC entry"
    """
    # A misapplied heading style on an image/table must NOT pull that object into the
    # TOC. Only non-empty text paragraphs are entries.
    image_heading = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:outlineLvl w:val="0"/></w:pPr>'
        f"<w:r>{drawing_xml('rId1', 914400, 914400)}</w:r></w:p>"
    )  # heading style, image only, no text
    table = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>cell text</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    body = empty_toc() + heading("_Toc1", "Real Heading") + image_heading + table
    docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId1", type=REL_TYPES.image, target="media/image1.png")]
            ),
            "word/media/image1.png": PNG_1PX,
        }
    )
    r = generate_toc_into_doc(run_import(docx).doc, TocOptions())
    # Only the real text heading - the image-only heading (empty text) and the table
    # are excluded.
    assert [text_of_runs(e.runs) for e in toc_entries(r.doc.blocks)] == ["Real Heading"]
