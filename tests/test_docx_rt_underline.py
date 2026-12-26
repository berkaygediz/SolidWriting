# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX round-trip: underline.

No Qt, no I/O beyond in-memory zip write + re-import."""

from __future__ import annotations

from dataclasses import replace

from docx_fixture import styled_docx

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
    font_size_px=16,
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

STYLES: tuple[str, ...] = (
    "single",
    "double",
    "thick",
    "dotted",
    "dash",
    "dotDash",
    "dotDotDash",
    "wave",
)


def styled_run(text: str, **patch: object) -> Run:
    return Run(text=text, style=replace(CHAR, **patch))  # type: ignore[arg-type]


def run_of(p: Paragraph, text: str) -> Run:
    r = next((r for r in p.runs if r.text == text), None)
    assert r is not None
    return r


def first_para(doc: Document) -> Paragraph:
    b = doc.blocks[0]
    assert isinstance(b, Paragraph)
    return b


# ---------------------------------------------------------------------------


def test_preserves_every_underline_line_style_through_export_re_import() -> None:
    r"""
    "preserves every underline line style through export → re-import"
    """
    runs = tuple(
        styled_run(
            f"u{i}",
            underline=True,
        )
        if s == "single"
        else styled_run(f"u{i}", underline=True, underline_style=s)
        for i, s in enumerate(STYLES)
    )
    doc = Document(
        section=SECTION,
        blocks=(Paragraph(id="p1", revision=0, style=replace(PARA), runs=runs),),
    )

    back = run_import(write_docx(doc).bytes).doc
    p = first_para(back)
    for i, s in enumerate(STYLES):
        r = next((rr for rr in p.runs if rr.text == f"u{i}"), None)
        assert r is not None
        assert r.style.underline is True
        # "single" carries no explicit style (a plain solid line); the rest survive.
        assert r.style.underline_style == (None if s == "single" else s)


def test_preserves_an_explicit_underline_color_and_pairs_it_with_a_style() -> None:
    r"""
    "preserves an explicit underline color (and pairs it with a style)"
    """
    doc = Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p1",
                revision=0,
                style=replace(PARA),
                runs=(
                    styled_run(
                        "red wavy",
                        underline=True,
                        underline_style="wave",
                        underline_color="#d93025",
                    ),
                    styled_run(
                        "blue double",
                        underline=True,
                        underline_style="double",
                        underline_color="#1a73e8",
                    ),
                    styled_run("auto single", underline=True),
                ),
            ),
        ),
    )

    back = run_import(write_docx(doc).bytes).doc
    p = first_para(back)
    red = run_of(p, "red wavy")
    assert red.style.underline_style == "wave"
    assert red.style.underline_color == "#d93025"
    blue = run_of(p, "blue double")
    assert blue.style.underline_style == "double"
    assert blue.style.underline_color == "#1a73e8"
    # A plain underline with no color stays color-less (paints in the text color).
    plain = run_of(p, "auto single")
    assert plain.style.underline is True
    assert plain.style.underline_color is None


def test_folds_word_s_heavy_long_underline_variants_onto_the_model_s_base_styles() -> None:
    r"""
    "folds OOXML's heavy/long underline variants onto the model's base styles"
    """
    # dottedHeavy/dashedHeavy/wavyDouble aren't model styles - they only arrive on
    # import, so exercise the real DOCX path rather than an impossible model value.
    cases: list[tuple[str, str]] = [
        ("dottedHeavy", "dotted"),
        ("dashLongHeavy", "dash"),
        ("wavyDouble", "wave"),
    ]
    for val, base in cases:
        body = f'<w:p><w:r><w:rPr><w:u w:val="{val}"/></w:rPr><w:t>heavy</w:t></w:r></w:p>'
        back = run_import(styled_docx(body)).doc
        r = first_para(back).runs[0]
        assert r.style.underline is True
        assert r.style.underline_style == base


def test_resolves_a_themed_underline_color_w_u_w_theme_color_through_theme1_xml() -> None:
    r"""
    "resolves a themed underline color (w:u/@w:themeColor) through theme1.xml"
    """
    # accent1 = 4472C4 in the bundled THEME_XML fixture.
    body = (
        '<w:p><w:r><w:rPr><w:u w:val="single" w:themeColor="accent1"/></w:rPr>'
        "<w:t>themed</w:t></w:r></w:p>"
    )
    back = run_import(styled_docx(body)).doc
    r = first_para(back).runs[0]
    assert r.style.underline is True
    assert r.style.underline_color == "#4472c4"
