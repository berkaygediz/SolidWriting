# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX round-trip: minor para props.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import itertools
import zipfile
from dataclasses import replace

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


def para(text: str, **style: object) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=replace(CHAR)),),
        style=replace(PARA, **style),  # type: ignore[arg-type]
    )


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def exported_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def paras(d: Document) -> list[Paragraph]:
    return [b for b in d.blocks if isinstance(b, Paragraph)]


# ---------------------------------------------------------------------------


def test_emits_each_element_with_the_right_on_off_encoding() -> None:
    r"""
    "emits each element with the right on/off encoding"
    """
    xml = exported_xml(
        Document(
            section=SECTION,
            blocks=(
                para(
                    "off",
                    widow_control=False,
                    suppress_line_numbers=True,
                    mirror_indents=True,
                    adjust_right_ind=True,
                    text_alignment="bottom",
                    snap_to_grid=False,
                    suppress_auto_hyphens=True,
                    kinsoku=False,
                    overflow_punct=True,
                    word_wrap=False,
                    top_line_punct=True,
                    auto_space_de=False,
                    auto_space_dn=False,
                ),
                para("on", widow_control=True),
                para("plain"),
            ),
        )
    )
    # widowControl OFF carries an explicit w:val="0"; ON is a bare element.
    assert '<w:widowControl w:val="0"/>' in xml
    assert "<w:widowControl/>" in xml
    assert "<w:suppressLineNumbers/>" in xml
    assert "<w:mirrorIndents/>" in xml
    assert "<w:adjustRightInd/>" in xml
    assert '<w:textAlignment w:val="bottom"/>' in xml
    # toggles: OFF ones carry w:val="0"; ON ones are bare elements.
    assert '<w:snapToGrid w:val="0"/>' in xml
    assert "<w:suppressAutoHyphens/>" in xml
    assert '<w:kinsoku w:val="0"/>' in xml
    assert "<w:overflowPunct/>" in xml
    # East-Asian pPr toggles: same on/off encoding.
    assert '<w:wordWrap w:val="0"/>' in xml
    assert "<w:topLinePunct/>" in xml
    assert '<w:autoSpaceDE w:val="0"/>' in xml
    assert '<w:autoSpaceDN w:val="0"/>' in xml


def test_preserves_every_minor_prop_through_a_full_export_re_import_round_trip() -> None:
    r"""
    "preserves every minor prop through a full export → re-import round-trip"
    """
    out = round_trip(
        Document(
            section=SECTION,
            blocks=(
                para(
                    "a",
                    widow_control=False,
                    suppress_line_numbers=True,
                    text_alignment="top",
                    mirror_indents=True,
                    adjust_right_ind=True,
                    snap_to_grid=False,
                    suppress_auto_hyphens=True,
                    kinsoku=False,
                    overflow_punct=True,
                    word_wrap=False,
                    top_line_punct=True,
                    auto_space_de=False,
                    auto_space_dn=False,
                ),
                para("b", widow_control=True, text_alignment="center"),
                para("c"),
            ),
        )
    )
    a, b, c = paras(out)
    assert a.style.widow_control is False
    assert a.style.suppress_line_numbers is True
    assert a.style.text_alignment == "top"
    assert a.style.mirror_indents is True
    assert a.style.adjust_right_ind is True
    assert a.style.snap_to_grid is False
    assert a.style.suppress_auto_hyphens is True
    assert a.style.kinsoku is False
    assert a.style.overflow_punct is True
    assert a.style.word_wrap is False
    assert a.style.top_line_punct is True
    assert a.style.auto_space_de is False
    assert a.style.auto_space_dn is False
    assert b.style.widow_control is True
    assert b.style.text_alignment == "center"
    # A plain paragraph keeps the defaults absent (no spurious round-trip values).
    assert c.style.widow_control is None
    assert c.style.suppress_line_numbers is None
    assert c.style.text_alignment is None
    assert c.style.mirror_indents is None
    assert c.style.adjust_right_ind is None
    assert c.style.snap_to_grid is None
    assert c.style.suppress_auto_hyphens is None
    assert c.style.kinsoku is None
    assert c.style.overflow_punct is None
    assert c.style.word_wrap is None
    assert c.style.top_line_punct is None
    assert c.style.auto_space_de is None
    assert c.style.auto_space_dn is None


def test_preserves_an_explicit_off_false_so_it_can_override_an_inherited_true() -> None:
    r"""
    "preserves an explicit OFF (false) so it can override an inherited true"
    """
    # false is a real override, not the same as absent - it must serialize as
    # w:val="0" and survive the round-trip (so a paragraph can clear a style's true).
    xml = exported_xml(
        Document(
            section=SECTION,
            blocks=(
                para(
                    "off",
                    suppress_line_numbers=False,
                    mirror_indents=False,
                    adjust_right_ind=False,
                ),
            ),
        )
    )
    assert '<w:suppressLineNumbers w:val="0"/>' in xml
    assert '<w:mirrorIndents w:val="0"/>' in xml
    assert '<w:adjustRightInd w:val="0"/>' in xml
    p = paras(
        round_trip(
            Document(
                section=SECTION,
                blocks=(
                    para(
                        "off",
                        suppress_line_numbers=False,
                        mirror_indents=False,
                        adjust_right_ind=False,
                    ),
                ),
            )
        )
    )[0]
    assert p.style.suppress_line_numbers is False
    assert p.style.mirror_indents is False
    assert p.style.adjust_right_ind is False


def test_parses_the_props_from_a_hand_written_w_ppr() -> None:
    r"""
    "parses the props from a hand-written w:pPr"
    """
    body = (
        "<w:p><w:pPr>"
        '<w:widowControl w:val="0"/><w:suppressLineNumbers/><w:mirrorIndents/>'
        "<w:adjustRightInd/>"
        '<w:snapToGrid w:val="0"/><w:suppressAutoHyphens/><w:kinsoku w:val="0"/>'
        "<w:overflowPunct/>"
        '<w:wordWrap w:val="0"/><w:topLinePunct/><w:autoSpaceDE w:val="0"/>'
        '<w:autoSpaceDN w:val="0"/>'
        '<w:textAlignment w:val="center"/>'
        "</w:pPr><w:r><w:t>hand</w:t></w:r></w:p>"
    )
    p = paras(run_import(simple_docx(body)).doc)[0]
    assert p.style.widow_control is False
    assert p.style.suppress_line_numbers is True
    assert p.style.mirror_indents is True
    assert p.style.adjust_right_ind is True
    assert p.style.snap_to_grid is False
    assert p.style.suppress_auto_hyphens is True
    assert p.style.kinsoku is False
    assert p.style.overflow_punct is True
    assert p.style.word_wrap is False
    assert p.style.top_line_punct is True
    assert p.style.auto_space_de is False
    assert p.style.auto_space_dn is False
    assert p.style.text_alignment == "center"


def test_ignores_w_text_alignment_auto_words_default_instead_of_inventing_a_value() -> None:
    r"""
    "ignores w:textAlignment='auto' (OOXML's default) instead of inventing a value"
    """
    body = (
        '<w:p><w:pPr><w:textAlignment w:val="auto"/></w:pPr>'
        "<w:r><w:t>x</w:t></w:r></w:p>"
    )
    p = paras(run_import(simple_docx(body)).doc)[0]
    assert p.style.text_alignment is None
