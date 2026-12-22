# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: RTL glyph/word draw order in the PDF pipeline.

* the RTL line must come back as the visual mirror ``"םלועםולש"`` (each word
  mirrored, words in visual left-to-right = reverse-logical order), which read
  right to left is the original ``"שלום עולם"``;
* the LTR control line must come back in natural order (``"Helloworld"``).

No Qt. I/O: reads the bundled TTF faces and renders PDF bytes in memory."""

from __future__ import annotations

from dataclasses import replace
from io import BytesIO

import pymupdf
import pytest
from fontTools.ttLib import TTFont

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.pdf.font_resolver import fonts_dir, has_rtl_script, is_rtl_run
from solidwriting.formats.pdf.pdf_document import PdfDocument, _has_advanced_layout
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
    font_family="Calibri, sans-serif",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0.0,
    space_after_px=8.0,
    indent_first_line_px=0.0,
    indent_left_px=0.0,
)
SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
)

_pid = [0]


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    """Before all."""
    install_measure_host()


def para(text: str, p: dict[str, object] | None = None) -> Paragraph:
    _pid[0] += 1
    return Paragraph(
        id=f"p{_pid[0]}",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=replace(PARA, **(p or {})),  # type: ignore[arg-type]
    )


def doc_of(text: str, p: dict[str, object] | None = None) -> Document:
    return Document(section=SECTION, blocks=(para(text, p),))  # type: ignore[arg-type]


def _x_order(data: bytes) -> tuple[str, str]:
    """Page-0 glyph text as (ascending-x, descending-x) strings.

    ``rawdict`` keeps one entry per drawn glyph with its pen origin; sorting by
    ``origin[0]`` recovers the visual left-to-right order regardless of how the
    content stream batches the draws. Reversing that string is exactly the
    right-to-left reading order."""
    pdf = pymupdf.open(stream=data, filetype="pdf")
    try:
        raw = pdf[0].get_text("rawdict")
        chars = [
            c
            for b in raw["blocks"]
            if b["type"] == 0
            for line in b["lines"]
            for span in line["spans"]
            for c in span["chars"]
        ]
    finally:
        pdf.close()
    ordered = sorted(chars, key=lambda c: c["origin"][0])
    asc = "".join(c["c"] for c in ordered)
    return asc, asc[::-1]


def _nows(text: str) -> str:
    """Drop every whitespace (the space glyph never survives an RTL line)."""
    return "".join(text.split())


# --- unit: the three pure helpers -------------------------------------------


def test_has_rtl_script_detects_rtl_anywhere_but_not_latin_only() -> None:
    """Shaping is required for embedded RTL words, not just RTL-first text."""
    assert has_rtl_script("שלום") is True
    assert has_rtl_script("שלום world") is True
    assert has_rtl_script("world שלום") is True
    assert has_rtl_script("Hello") is False
    assert has_rtl_script("123   ") is False
    assert has_rtl_script("") is False


def test_has_rtl_script_scans_non_ascii_latin_text_too() -> None:
    """The ASCII fast path must not become the answer for non-ASCII text.

    Latin text with diacritics is not ASCII, so it takes the per-character
    script lookup; none of those code points is RTL and the result stays False.
    """
    assert has_rtl_script("Größe café naïve") is False
    assert has_rtl_script("Größe שלום") is True


def test_is_rtl_run_decides_on_the_first_strong_code_point() -> None:
    """Skip common, inherited and unknown scripts when picking direction.

    Digits and punctuation never vote, and all-common input answers LTR.
    """
    assert is_rtl_run("שלום") is True
    assert is_rtl_run("مقدمة") is True
    assert is_rtl_run("12 שלום") is True  # digits + space are Common → skipped
    assert is_rtl_run("(שלום") is True  # '(' is Common too
    assert is_rtl_run("Hello שלום") is False  # Latin H wins as first strong
    assert is_rtl_run("Hello") is False
    assert is_rtl_run("1234") is False
    assert is_rtl_run("") is False
    assert is_rtl_run("   ") is False


def _font_without_advanced_layout() -> bytes:
    font = TTFont(fonts_dir() / "Tinos-Italic.ttf")
    for table in ("morx", "GSUB", "GPOS"):
        if table in font:
            del font[table]
    output = BytesIO()
    font.save(output)
    return output.getvalue()


def test_advanced_layout_gate_hebrew_has_it_and_the_times_italic_faces_do_not() -> None:
    """Fonts with layout tables are distinguished from fonts without them."""
    hebrew = (fonts_dir() / "NotoSansHebrew-Regular.ttf").read_bytes()
    arabic = (fonts_dir() / "NotoSansArabic-Regular.ttf").read_bytes()
    assert _has_advanced_layout(hebrew) is True
    assert _has_advanced_layout(arabic) is True
    assert _has_advanced_layout(_font_without_advanced_layout()) is False


def test_shaping_is_limited_to_advanced_layout_faces_with_an_rtl_script() -> None:
    """HarfBuzz is requested only for supported faces that need RTL shaping."""
    pdf = PdfDocument()
    hebrew_bytes = (fonts_dir() / "NotoSansHebrew-Regular.ttf").read_bytes()
    times_bytes = _font_without_advanced_layout()
    pdf.register_font("NotoSansHebrew-Regular.ttf", hebrew_bytes)
    pdf.register_font("TimesNewRoman-Italic.ttf", times_bytes)
    pdf.font("NotoSansHebrew-Regular.ttf")
    assert pdf._shaping_for("שלום") is True
    assert pdf._direction("שלום") == "rtl"
    assert pdf._shaping_for("Hello") is False
    assert pdf._direction("Hello") == "ltr"
    pdf.font("TimesNewRoman-Italic.ttf")
    assert pdf._shaping_for("שלום") is False


# --- e2e: one line through the real pipeline --------------------------------


def test_exports_a_hebrew_rtl_line_reading_right_to_left_in_visual_word_order() -> None:
    """One RTL paragraph through ``run_export(doc, "pdf")``.

    The logical text is painted by HarfBuzz in visual RTL order; pymupdf
    reports the shaped glyphs in left-to-right page order, so ``asc`` is the
    mirrored visual word order (each Hebrew word spelled left-to-right
    reversed, words mirrored too), matching the module docstring contract.
"""
    result = run_export(doc_of("שלום עולם", {"direction": "rtl"}), "pdf")
    assert result.bytes[:4] == b"%PDF"
    assert "NotoSansHebrew" in result.bytes.decode("latin1")
    asc, desc = _x_order(result.bytes)
    assert _nows(asc) == "\u05dd\u05dc\u05d5\u05e2\u05dd\u05d5\u05dc\u05e9"
    assert _nows(desc) == "\u05e9\u05dc\u05d5\u05dd\u05e2\u05d5\u05dc\u05dd"


def test_exports_an_ltr_line_in_natural_left_to_right_order() -> None:
    """The control: an LTR line is not reversed anywhere, so the x-ascending
    string is the input itself (whitespace stripped)."""
    result = run_export(doc_of("Hello world", {"direction": "ltr"}), "pdf")
    assert result.bytes[:4] == b"%PDF"
    asc, desc = _x_order(result.bytes)
    assert _nows(asc) == "Helloworld"
    assert _nows(desc) == "dlrowolleH"
