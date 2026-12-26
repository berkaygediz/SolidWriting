# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for universal HarfBuzz GPOS/GSUB, synthetic styles, and ToUnicode."""

from __future__ import annotations

import pymupdf

from solidwriting.formats.pdf._shaped_text import opentype_features, shape_emission
from solidwriting.formats.pdf.font_resolver import (
    register_builtin_fonts,
    resolve_font,
    segment_by_face,
)
from solidwriting.formats.pdf.measure_context import word_advance
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.clones import clone_family_for
from solidwriting.layout.prepare_cache import set_active_cjk_fallback
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)


def _char(**kw: object) -> CharStyle:
    base: dict[str, object] = {
        "font_family": "Calibri",
        "font_size_px": 16.0,
        "bold": False,
        "italic": False,
        "underline": False,
        "strikethrough": False,
        "color": "#000000",
    }
    base.update(kw)
    return CharStyle(**base)  # type: ignore[arg-type]


def _para(pid: str, text: str, *, align: str = "left", **char_kw: object) -> Paragraph:
    return Paragraph(
        id=pid,
        revision=0,
        runs=(Run(text=text, style=_char(**char_kw)),),
        style=ParaStyle(
            align=align,  # type: ignore[arg-type]
            line_height=1.15,
            space_before_px=0.0,
            space_after_px=0.0,
            indent_first_line_px=0.0,
            indent_left_px=0.0,
        ),
    )


def test_harfbuzz_gpos_kerning_and_gsub_ligatures_work_for_ltr_faces() -> None:
    register_builtin_fonts()
    resolved = resolve_font("Calibri", False, False)
    un_kerned = word_advance(resolved.font, "AVAVToWa", 24.0, kerning_min_px=None)
    kerned = word_advance(resolved.font, "AVAVToWa", 24.0, kerning_min_px=8.0)
    assert kerned < un_kerned

    feats = opentype_features(apply_kerning=True, ligatures="standard")
    assert feats["kern"] == 1 and feats["liga"] == 1 and feats["dlig"] == 0
    glyphs = shape_emission("office", resolved.bytes, False, features=feats)
    assert len(glyphs) > 0


def test_single_face_scripts_receive_synthetic_bold_and_italic_in_resolver_and_pdf() -> None:
    register_builtin_fonts()
    ar = resolve_font("Noto Sans Arabic", True, True)
    assert ar.synth_bold is True
    assert ar.synth_italic is True

    # Bold Latin run containing CJK fallback glyphs preserves synthetic bold on CJK segment.
    primary = resolve_font("Calibri", True, False)
    set_active_cjk_fallback("Noto Sans SC")
    try:
        segs = segment_by_face(
            "Hi 中文", primary, requested_family="Calibri", bold=True, italic=False
        )
        assert len(segs) == 2
        assert segs[0].face.synth_bold is False
        assert segs[1].face.synth_bold is True

        doc = Document(
            section=SectionProps(
                page_width_px=816.0,
                page_height_px=1056.0,
                margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
            ),
            blocks=(_para("p1", "Bold Arabic مرحبا and 中文", bold=True, italic=True),),
        )
        pdf_bytes = run_pdf_export(doc).bytes
        assert pdf_bytes.startswith(b"%PDF")
    finally:
        set_active_cjk_fallback(None)


def test_clone_family_strips_charset_suffixes_and_handles_semicolon_stacks() -> None:
    assert clone_family_for("Arial CE") == ("Arimo", False)
    assert clone_family_for("Times New Roman Cyr") == ("Tinos", False)
    assert clone_family_for("Calibri Tur") == ("Carlito", False)
    assert clone_family_for("MissingFace; Georgia") == ("Gelasio", False)
    assert clone_family_for("Times New Roman, serif") == ("Tinos", False)
    assert clone_family_for("Calibri, serif") == ("Carlito", False)
    assert clone_family_for("UnknownSerifFace, serif") == ("Tinos", True)


def test_phase3a_open_licensed_clones_and_symbols2_resolve_and_load() -> None:
    register_builtin_fonts()
    assert clone_family_for("Verdana") == ("DejaVu Sans", False)
    assert clone_family_for("Palatino Linotype") == ("Source Serif 4", False)
    assert clone_family_for("Book Antiqua") == ("Source Serif 4", False)
    assert clone_family_for("Aptos") == ("Inter", False)

    for family, expected_prefix in (
        ("Verdana", "DejaVuSans"),
        ("Palatino Linotype", "SourceSerif4"),
        ("Inter", "Inter"),
    ):
        for bold, italic, suffix in (
            (False, False, "Regular"),
            (True, False, "Bold"),
            (False, True, "Italic"),
            (True, True, "BoldItalic"),
        ):
            res = resolve_font(family, bold, italic)
            assert res.file == f"{expected_prefix}-{suffix}.ttf"
            assert res.substituted is False
            assert res.synth_bold is False and res.synth_italic is False

    # Heavy check mark / ballot box symbols resolve through Noto Sans Symbols2 without .notdef.
    primary = resolve_font("Calibri", False, False)
    segs = segment_by_face("Check \u2714 \u2611", primary, requested_family="Calibri")
    assert any(seg.face.file == "NotoSansSymbols2-Regular.ttf" for seg in segs)


def test_multi_font_shaped_pdf_preserves_tounicode_text_extraction() -> None:
    register_builtin_fonts()
    section = SectionProps(
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=PageMargins(top=72.0, right=72.0, bottom=72.0, left=72.0),
    )
    doc = Document(
        section=section,
        blocks=(
            _para(
                "p_reg",
                "Regular office AVAV Türkçe çğıöşü",
                kerning_min_px=8.0,
                ligatures="standard",
            ),
            _para(
                "p_bold",
                "Bold TEKLİFİ HAZIRLAYAN YÖNETİM",
                bold=True,
                kerning_min_px=8.0,
                ligatures="standard",
            ),
            _para(
                "p_ital",
                "Italic affine WA To Şablon",
                italic=True,
                kerning_min_px=8.0,
                ligatures="standard",
            ),
        ),
    )
    pdf_bytes = run_pdf_export(doc).bytes
    pdf = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        extracted = "".join(page.get_text("text") for page in pdf)
    finally:
        pdf.close()

    assert not any(0xF0000 <= ord(ch) <= 0x10FFFF for ch in extracted)
    assert "TEKLİFİ HAZIRLAYAN" in extracted
    assert "Türkçe çğıöşü" in extracted
    assert "Şablon" in extracted
