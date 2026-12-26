# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Section form protection (``w:formProt``, ECMA-376 Part 1 §17.11.3).

OOXML lets a section be switched into FORMS mode: inside such a section a protected document
accepts edits only in the fields, and the flag is written as a bare ``<w:formProt/>`` when it
is on and ``<w:formProt w:val="0"/>`` when it is explicitly off.
"""

from __future__ import annotations

import io
import itertools
import zipfile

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
    SectionProps,
)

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

# Page geometry written in schema order; the tests append w:cols/w:formProt
# after it, which is exactly where CT_SectPr wants them.
_PG = (
    '<w:pgSz w:w="12240" w:h="15840"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
)


def para(text: str) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=SECTION, blocks=tuple(paragraphs))


def body(sect_inner: str) -> str:
    """One paragraph followed by a body-level ``w:sectPr`` (the LAST child)."""
    return (
        '<w:p><w:r><w:t>hello</w:t></w:r></w:p>'
        f"<w:sectPr>{_PG}{sect_inner}</w:sectPr>"
    )


def rt(source: str) -> tuple[str, Document]:
    """Import a hand-written body and export it again: (xml, imported doc)."""
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(source)}
    result = run_import(make_docx(parts))
    assert result.doc is not None
    out = write_docx(result.doc).bytes
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return xml, result.doc


# ---------------------------------------------------------------------------
# Reading the switch


def test_a_bare_formprot_element_reads_as_protection_on():
    """a bare <w:formProt/> means forms mode is on"""
    _, document = rt(body("<w:formProt/>"))
    assert document.section.form_prot is True


def test_an_explicit_wval_0_reads_as_protection_off():
    """<w:formProt w:val="0"/> means the file states it and it is off"""
    _, document = rt(body('<w:formProt w:val="0"/>'))
    assert document.section.form_prot is False


def test_a_section_that_never_states_it_has_no_forms_state():
    """an absent element stays None - it must not become a stated False"""
    _, document = rt(body(""))
    assert document.section.form_prot is None


# ---------------------------------------------------------------------------
# Writing it back


def test_export_writes_the_switch_back_in_the_schema_position():
    """emits w:formProt between w:cols and the schema tail, in one piece"""
    xml, _ = rt(body('<w:cols w:num="2"/><w:formProt/>'))
    assert xml.count("<w:formProt") == 1
    # bare when on - no w:val attribute appears
    assert '<w:formProt w:val=' not in xml
    # CT_SectPr order: pgMar ... cols, formProt
    assert xml.index("<w:pgMar") < xml.index("<w:cols") < xml.index("<w:formProt")


def test_export_writes_the_off_switch_with_an_explicit_zero():
    """an off flag is written as w:val="0", not as a bare element"""
    xml, _ = rt(body('<w:cols w:num="2"/><w:formProt w:val="0"/>'))
    assert xml.count("<w:formProt") == 1
    assert '<w:formProt w:val="0"' in xml


def test_export_says_nothing_when_the_file_said_nothing():
    """a document without the switch exports without it"""
    xml, _ = rt(body(""))
    assert "<w:formProt" not in xml


def test_the_forms_switch_survives_an_idempotent_round_trip():
    """import -> export -> import -> export keeps the flag and the bytes apart"""
    xml1, _ = rt(body("<w:formProt/>"))
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": xml1}
    second = run_import(make_docx(parts))
    assert second.doc is not None
    assert second.doc.section.form_prot is True
    with zipfile.ZipFile(io.BytesIO(write_docx(second.doc).bytes)) as zf:
        xml2 = zf.read("word/document.xml").decode("utf-8")
    assert xml1 == xml2


def test_a_mid_document_section_break_keeps_the_forms_switch():
    """a paragraph-level w:sectPr carries the flag too, not just the body"""
    # The break must state its OWN geometry: a break that merely repeats the
    # body's geometry is merged away (section_is_distinct), and with it the
    # SectionPatch this test is about.
    alt = (
        '<w:pgSz w:w="12240" w:h="7920"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
    )
    source = (
        '<w:p><w:r><w:t>one</w:t></w:r></w:p>'
        f'<w:p><w:pPr><w:sectPr>{alt}<w:formProt/></w:sectPr></w:pPr>'
        '<w:r><w:t>two</w:t></w:r></w:p>'
        f"<w:sectPr>{_PG}</w:sectPr>"
    )
    xml, document = rt(source)
    # The first section (the break paragraph opens it) reads it as a patch.
    paragraphs = [b for b in document.blocks if b.kind == "paragraph"]
    break_props = paragraphs[1].style.section_break
    assert break_props is not None, "the mid-document section break was dropped"
    assert break_props.props.form_prot is True
    # The body section states nothing, so exactly ONE element is written back.
    assert xml.count("<w:formProt") == 1
    assert document.section.form_prot is None
