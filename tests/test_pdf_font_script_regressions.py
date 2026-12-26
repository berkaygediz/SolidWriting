# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for PDF font script classification."""

import pymupdf

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.pdf.font_resolver import _script_for_cp
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)


def test_pdf_resolver_classifies_halfwidth_hangul_and_katakana_marks() -> None:
    """Halfwidth Hangul is Korean, but Japanese voicing marks are not."""
    assert _script_for_cp(0xFFA1) == "hangul"
    assert _script_for_cp(0xFFC2) == "hangul"
    assert _script_for_cp(0xFF9E) != "hangul"
    assert _script_for_cp(0xFF9F) != "hangul"


def test_pdf_symbol_without_a_bundled_glyph_paints_a_close_mark() -> None:
    """Heavy check mark resolves natively via Noto Sans Symbols2 without .notdef."""
    from solidwriting.formats.pdf.font_resolver import resolve_font, segment_by_face

    primary = resolve_font("Arial", False, False)
    assert not primary.font.has_glyph_for_code_point(0x2714)
    segs = segment_by_face("a\u2714b", primary)
    painted = "".join(seg.text for seg in segs)
    assert painted == "a\u2714b"
    assert any(seg.face.file == "NotoSansSymbols2-Regular.ttf" for seg in segs)
    # Every chosen face must really draw its characters.
    for seg in segs:
        for ch in seg.text:
            assert seg.face.font.has_glyph_for_code_point(ord(ch))


def test_pdf_halfwidth_hangul_uses_korean_fallback_end_to_end() -> None:
    """Layout and PDF embedding route halfwidth Korean to the Korean face."""
    install_measure_host()
    char = CharStyle(
        font_family="Calibri", font_size_px=16, bold=False, italic=False,
        underline=False, strikethrough=False, color="#000000",
    )
    para = ParaStyle(
        align="left", line_height=1.5, space_before_px=0, space_after_px=0,
        indent_first_line_px=0, indent_left_px=0,
    )
    section = SectionProps(
        page_width_px=816, page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    text = "\uffa1\uffc2"
    doc = Document(
        section=section,
        blocks=(Paragraph(id="halfwidth", revision=0, runs=(Run(text=text, style=char),),
                          style=para),),
    )
    result = run_export(doc, "pdf")
    with pymupdf.open(stream=result.bytes, filetype="pdf") as pdf:
        assert text in pdf[0].get_text()
        font_names = [font[3] for font in pdf[0].get_fonts()]
    assert any("NotoSansKR" in name for name in font_names)
    assert not any("NotoSansSC" in name for name in font_names)
