# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Page numbering per section (``w:pgNumType``, ECMA-376 Part 1 §17.8.1).

The element carries three independent things, and solidwriting kept only the first of them:
"""

from __future__ import annotations

import io
import itertools
import re
import zipfile
from dataclasses import replace

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionPatch,
    SectionProps,
)
from solidwriting.model.sections import effective_section

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = itertools.count()

# Geometry of the body section, written in schema order.
_PG = (
    '<w:pgSz w:w="12240" w:h="15840"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
)
# The mid-document break needs its OWN geometry: a break that merely repeats
# the body's is merged away (section_is_distinct) and the patch with it.
_PG_ALT = (
    '<w:pgSz w:w="12240" w:h="7920"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
)

_PGNUM_TAG = re.compile(r"<w:pgNumType\b[^>]*/?>")


def para(text: str) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=SECTION, blocks=tuple(paragraphs))


def sect_body(sect_inner: str) -> str:
    """One paragraph followed by a body-level ``w:sectPr`` (the LAST child)."""
    return '<w:p><w:r><w:t>hello</w:t></w:r></w:p>' f"<w:sectPr>{_PG}{sect_inner}</w:sectPr>"


def rt(source: str) -> tuple[str, Document]:
    """Import a hand-written body and export it again: (xml, imported doc)."""
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(source)}
    result = run_import(make_docx(parts))
    assert result.doc is not None
    out = write_docx(result.doc).bytes
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return xml, result.doc


def pg_tag(xml: str) -> str:
    """The single ``w:pgNumType`` element the export wrote (assert it exists)."""
    match = _PGNUM_TAG.search(xml)
    assert match is not None, f"no w:pgNumType was exported: {xml}"
    return match.group(0)


# ---------------------------------------------------------------------------
# Reading the three spellings


def test_a_bare_pagenumtype_element_is_recorded_as_stated_not_as_a_restart():
    """a bare <w:pgNumType/> is recorded, without inventing a start value"""
    _, document = rt(sect_body("<w:pgNumType/>"))
    section = document.section
    assert section.page_number_set is True
    assert section.page_number_start is None, "a bare element must not become a restart"
    assert section.page_number_format is None


def test_a_stated_format_is_read():
    """w:fmt="lowerRoman" is read as the section's numbering style"""
    _, document = rt(sect_body('<w:pgNumType w:fmt="lowerRoman"/>'))
    section = document.section
    assert section.page_number_format == "lowerRoman"
    assert section.page_number_start is None
    assert section.page_number_set is True


def test_a_section_without_the_element_states_nothing():
    """an absent w:pgNumType leaves every field at its default"""
    _, document = rt(sect_body(""))
    section = document.section
    assert section.page_number_set is False
    assert section.page_number_format is None
    assert section.page_number_start is None


# ---------------------------------------------------------------------------
# Writing it back


def test_a_bare_element_comes_back_bare():
    """exports <w:pgNumType/> with no attributes at all"""
    xml, _ = rt(sect_body("<w:pgNumType/>"))
    assert xml.count("<w:pgNumType") == 1, "the element was dropped on export"
    assert pg_tag(xml) == "<w:pgNumType/>"


def test_a_stated_format_comes_back_with_no_start_invented():
    """exports w:fmt alone - the exporter never invents a w:start"""
    xml, _ = rt(sect_body('<w:pgNumType w:fmt="lowerRoman"/>'))
    tag = pg_tag(xml)
    assert 'w:fmt="lowerRoman"' in tag, tag
    assert "w:start" not in tag, f"a w:start was invented: {tag}"


def test_a_restart_keeps_its_plain_shape():
    """w:start alone still exports without a w:fmt (no normalisation here)"""
    xml, _ = rt(sect_body('<w:pgNumType w:start="3"/>'))
    tag = pg_tag(xml)
    assert 'w:start="3"' in tag, tag
    assert "w:fmt" not in tag, f"the shape changed: {tag}"


def test_start_and_format_travel_together():
    """both attributes survive side by side"""
    xml, document = rt(sect_body('<w:pgNumType w:start="3" w:fmt="upperLetter"/>'))
    assert document.section.page_number_start == 3
    assert document.section.page_number_format == "upperLetter"
    tag = pg_tag(xml)
    assert 'w:start="3"' in tag, tag
    assert 'w:fmt="upperLetter"' in tag, tag


def test_export_says_nothing_when_the_file_said_nothing():
    """a section without the element exports without it"""
    xml, _ = rt(sect_body(""))
    assert "<w:pgNumType" not in xml


# ---------------------------------------------------------------------------
# Placement and stability


def test_the_element_stays_after_the_line_numbering_block():
    """w:pgNumType keeps CT_SectPr's position, after w:lnNumType and before w:cols"""
    # The section must declare columns so that w:cols is written and can act as
    # the after-marker (SECTPR_ORDER: pgMar ... lnNumType, pgNumType, cols).
    xml, _ = rt(sect_body('<w:pgNumType/><w:cols w:num="2"/>'))
    assert xml.index("<w:pgMar") < xml.index("<w:pgNumType") < xml.index("<w:cols")


def test_a_mid_document_section_break_carries_the_format():
    """a paragraph-level w:sectPr keeps w:fmt too, not just the body section"""
    source = (
        '<w:p><w:r><w:t>one</w:t></w:r></w:p>'
        f'<w:p><w:pPr><w:sectPr>{_PG_ALT}<w:pgNumType w:fmt="lowerRoman"/></w:sectPr></w:pPr>'
        '<w:r><w:t>two</w:t></w:r></w:p>'
        f"<w:sectPr>{_PG}</w:sectPr>"
    )
    xml, document = rt(source)
    paragraphs = [b for b in document.blocks if b.kind == "paragraph"]
    break_props = paragraphs[1].style.section_break
    assert break_props is not None, "the mid-document section break was dropped"
    assert break_props.props.page_number_format == "lowerRoman"
    # The body section states nothing, so exactly one element is written back.
    assert xml.count("<w:pgNumType") == 1
    assert document.section.page_number_format is None


def test_the_element_survives_an_idempotent_round_trip():
    """import -> export -> import -> export keeps the bytes apart"""
    xml1, _ = rt(sect_body('<w:pgNumType w:fmt="lowerRoman"/>'))
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": xml1}
    second = run_import(make_docx(parts))
    assert second.doc is not None
    assert second.doc.section.page_number_format == "lowerRoman"
    assert second.doc.section.page_number_set is True
    with zipfile.ZipFile(io.BytesIO(write_docx(second.doc).bytes)) as zf:
        xml2 = zf.read("word/document.xml").decode("utf-8")
    assert xml1 == xml2


def test_the_format_is_a_section_own_property_never_inherited():
    """a break that states nothing loses the format, like w:start does"""
    base = replace(SECTION, page_number_format="lowerRoman", page_number_set=True)
    merged = effective_section(base, SectionPatch(page_width_px=612.0))
    assert merged.page_number_format is None
    assert merged.page_number_set is False
