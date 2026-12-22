# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""In-tree HarfBuzz emission for RTL text (ADR-0006).

Reportlab ships without ``rlbidi`` on this install — its bidi/shaping path is inert — so RTL
glyphs must be shaped here and emitted through a Private Use allocation that carries the
source code points verbatim. This suite checks the round trip that actually matters:
"""

from __future__ import annotations

import dataclasses

import pymupdf
import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Calibri, sans-serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
_PARA_RTL = ParaStyle(
    align="right",
    line_height=1.5,
    space_before_px=0,
    space_after_px=8,
    indent_first_line_px=0,
    indent_left_px=0,
    direction="rtl",
)
_PARA_LTR = dataclasses.replace(_PARA_RTL, align="left", direction="ltr")


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    """Complex-script paint measures against the same measure host every suite uses."""
    install_measure_host()


def _doc(text: str, style: ParaStyle = _PARA_RTL) -> Document:
    return Document(
        section=_SECTION,
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(Run(text=text, style=dataclasses.replace(_CHAR)),),
                style=style,
            ),
        ),
    )


def _extract(data: bytes) -> str:
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        return "".join(page.get_text() for page in doc)
    finally:
        doc.close()


def test_shaped_arabic_roundtrip_preserves_original_codepoints() -> None:
    """Arabic exports shaped and extracts as the source code points."""
    result = run_pdf_export(_doc("سلام"))
    assert result.bytes.startswith(b"%PDF")
    text = _extract(result.bytes)
    assert "سلام" in text
    # Presentation forms must never appear as text output.
    assert not any(0xFB50 <= ord(ch) <= 0xFDFF for ch in text)


def test_shaped_hebrew_roundtrip_preserves_nikkud() -> None:
    """Hebrew with niqqud survives shaping (qamats stays on lamed)."""
    result = run_pdf_export(_doc("שָלום"))
    assert result.bytes.startswith(b"%PDF")
    assert "שָלום" in _extract(result.bytes)


def test_shaped_arabic_does_not_substitute_the_face() -> None:
    """A zero-config export with Arabic text reports no font substitution."""
    result = run_pdf_export(_doc("سلام"))
    codes = [w.code for w in result.warnings]
    assert "font-substituted" not in codes


def test_mixed_ltr_arabic_line_extracts_its_arabic_letters() -> None:
    """A Latin-Arabic mixed line keeps the Arabic code points verbatim."""
    result = run_pdf_export(_doc("hello سلام world", _PARA_LTR))
    assert result.bytes.startswith(b"%PDF")
    assert "سلام" in _extract(result.bytes)
