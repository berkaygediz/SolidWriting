# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX round-trip: contextual spacing.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import itertools
import zipfile
from dataclasses import asdict, replace

from docx_fixture import simple_docx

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
from solidwriting.model.stylesheet import NamedStyle, Stylesheet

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
    space_after_px=12,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = itertools.count()


def para(text: str, contextual_spacing: bool | None = None) -> Paragraph:
    style = replace(PARA, contextual_spacing=contextual_spacing)
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=replace(CHAR)),),
        style=style,
    )


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def exported_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def para_of(d: Document, i: int) -> Paragraph:
    b = d.blocks[i]
    assert isinstance(b, Paragraph)
    return b


# ---------------------------------------------------------------------------


def test_parses_w_contextual_spacing_from_a_hand_written_ppr() -> None:
    r"""
    "parses w:contextualSpacing from a hand-written pPr"
    """
    body = (
        '<w:p><w:pPr><w:contextualSpacing/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
        + "<w:p><w:r><w:t>y</w:t></w:r></w:p>"
    )
    d = run_import(simple_docx(body)).doc
    assert para_of(d, 0).style.contextual_spacing is True
    assert para_of(d, 1).style.contextual_spacing is None


def test_emits_w_contextual_spacing_only_for_flagged_paragraphs() -> None:
    r"""
    "emits w:contextualSpacing only for flagged paragraphs"
    """
    xml = exported_xml(Document(section=SECTION, blocks=(para("a", True), para("b"))))
    assert "<w:contextualSpacing/>" in xml
    # Exactly one paragraph carries it.
    assert xml.count("<w:contextualSpacing/>") == 1


def test_preserves_the_flag_through_a_full_export_re_import_round_trip() -> None:
    r"""
    "preserves the flag through a full export → re-import round-trip"
    """
    out = round_trip(
        Document(section=SECTION, blocks=(para("a", True), para("b", True), para("c")))
    )
    assert para_of(out, 0).style.contextual_spacing is True
    assert para_of(out, 1).style.contextual_spacing is True
    assert para_of(out, 2).style.contextual_spacing is None


def test_preserves_an_explicit_false_override_w_val_0_so_it_can_clear_inherited_suppression() -> (
    None
):
    r"""
    "preserves an explicit false override (w:val=\"0\") so it can clear inherited suppression"
    """
    xml = exported_xml(Document(section=SECTION, blocks=(para("off", False),)))
    assert '<w:contextualSpacing w:val="0"/>' in xml
    out = round_trip(Document(section=SECTION, blocks=(para("off", False), para("on", True))))
    assert para_of(out, 0).style.contextual_spacing is False
    assert para_of(out, 1).style.contextual_spacing is True


def test_round_trips_contextual_spacing_carried_on_a_paragraph_style_delta() -> None:
    r"""
    "round-trips contextualSpacing carried on a paragraph STYLE delta"
    """
    stylesheet = Stylesheet(
        default_style_id="Normal",
        styles=(
            NamedStyle(
                id="Normal",
                name="Normal",
                char={k: v for k, v in asdict(CHAR).items() if v is not None},
                para={k: v for k, v in asdict(PARA).items() if v is not None},
            ),
            NamedStyle(
                id="Verse",
                name="Verse",
                based_on="Normal",
                char={},
                para={"contextual_spacing": True},
            ),
        ),
    )
    styled = replace(para("v"), style=replace(PARA, named_style="Verse"))
    out = round_trip(Document(section=SECTION, stylesheet=stylesheet, blocks=(styled,)))
    assert out.stylesheet is not None
    verse = next(s for s in out.stylesheet.styles if s.id == "Verse")
    assert verse.para.get("contextual_spacing") is True
