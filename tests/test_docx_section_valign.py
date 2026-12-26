# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Section vertical alignment (``w:sectPr/w:vAlign``, ECMA-376 Part 1 §17.6.23, ST_VerticalJc).

OOXML's default vertical alignment is top and is written as NOTHING at all; the three real
spellings a file carries are ``center``, ``both`` (OOXML's UI calls it "Justified"), and
``bottom``. Measured before this suite (probe, ``run_import`` -> ``write_docx``): a body
``w:vAlign`` was **DROPPED** - ``SectionProps`` had no field for it, so no section ever
carried a vertical alignment and the element vanished on save.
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


def sect_body(sect_inner: str) -> str:
    """One paragraph plus a body-level ``w:sectPr`` (the LAST child)."""
    return f'<w:p><w:r><w:t>hello</w:t></w:r></w:p><w:sectPr>{_PG}{sect_inner}</w:sectPr>'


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
# The body section level


def test_a_section_keeps_center_vertical_alignment():
    """a body w:vAlign w:val="center" survives the round trip"""
    xml, document = rt(sect_body('<w:vAlign w:val="center"/>'))
    assert document.section.valign == "center"
    assert xml.count("<w:vAlign") == 1
    assert '<w:vAlign w:val="center"/>' in xml


def test_a_section_keeps_both_justified_vertical_alignment():
    """a body w:vAlign w:val="both" (OOXML's Justified) survives the round trip"""
    xml, document = rt(sect_body('<w:vAlign w:val="both"/>'))
    assert document.section.valign == "both"
    assert xml.count("<w:vAlign") == 1
    assert '<w:vAlign w:val="both"/>' in xml


def test_a_section_keeps_bottom_vertical_alignment():
    """a body w:vAlign w:val="bottom" survives the round trip"""
    xml, document = rt(sect_body('<w:vAlign w:val="bottom"/>'))
    assert document.section.valign == "bottom"
    assert '<w:vAlign w:val="bottom"/>' in xml


def test_a_section_that_states_no_valign_stays_default():
    """a section without the element stays None and never grows one"""
    xml, document = rt(sect_body(""))
    assert document.section.valign is None
    assert "<w:vAlign" not in xml


def test_an_explicit_top_valign_is_normalised_away():
    """an explicit w:val="top" writes as nothing (it is the default)"""
    xml, document = rt(sect_body('<w:vAlign w:val="top"/>'))
    assert document.section.valign is None
    assert "<w:vAlign" not in xml


def test_the_section_valign_survives_an_idempotent_round_trip():
    """import -> export -> import -> export keeps the value and the bytes"""
    xml1, _ = rt(sect_body('<w:vAlign w:val="both"/>'))
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": xml1}
    second = run_import(make_docx(parts))
    assert second.doc is not None
    assert second.doc.section.valign == "both"
    with zipfile.ZipFile(io.BytesIO(write_docx(second.doc).bytes)) as zf:
        xml2 = zf.read("word/document.xml").decode("utf-8")
    assert xml1 == xml2


def test_the_valign_element_is_ordered_before_text_direction():
    """SECTPR_ORDER slots w:vAlign after w:formProt, before w:textDirection"""
    xml, document = rt(sect_body('<w:vAlign w:val="center"/><w:textDirection w:val="lrTb"/>'))
    assert document.section.valign == "center"
    assert document.section.text_direction == "lrTb"
    assert xml.index("<w:vAlign") < xml.index("<w:textDirection")


# ---------------------------------------------------------------------------
# The mid-document section break level


def test_a_mid_document_section_break_keeps_its_own_valign():
    """a paragraph-level w:sectPr carries its alignment, not the body's"""
    # The break must state its OWN geometry: one that merely repeats the body's
    # is merged away (section_is_distinct), and with it the SectionPatch.
    alt = (
        '<w:pgSz w:w="12240" w:h="7920"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
    )
    source = (
        '<w:p><w:r><w:t>one</w:t></w:r></w:p>'
        f'<w:p><w:pPr><w:sectPr>{alt}<w:vAlign w:val="bottom"/></w:sectPr></w:pPr>'
        '<w:r><w:t>two</w:t></w:r></w:p>'
        f"<w:sectPr>{_PG}</w:sectPr>"
    )
    xml, document = rt(source)
    paragraphs = [b for b in document.blocks if b.kind == "paragraph"]
    break_props = paragraphs[1].style.section_break
    assert break_props is not None, "the mid-document section break was dropped"
    assert break_props.props.valign == "bottom"
    # Only that break states one, so exactly one element comes back.
    assert xml.count("<w:vAlign") == 1
    assert document.section.valign is None
