# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Phase 2C symbol font mapping, w14:ligatures, and Small Caps 80%."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.formats.docx._model_mapping.list_mapping import bullet_glyph
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.pdf.font_resolver import (
    register_builtin_fonts,
    resolve_font,
    segment_by_face,
)
from solidwriting.layout.prepare_cache import SMALL_CAPS_SCALE, apply_case_transforms
from solidwriting.model.document import Document, PageMargins, Paragraph, Run, SectionProps
from tests.test_engine import CHAR, PARA


def test_small_caps_scale_matches_word_2024_ltsc_80_percent() -> None:
    assert SMALL_CAPS_SCALE == 0.80
    style = replace(CHAR, font_size_px=20.0, small_caps=True)
    runs = apply_case_transforms((Run(text="Hello", style=style),))
    assert len(runs) == 2
    assert runs[0].text == "H" and runs[0].style.font_size_px == 20.0
    assert runs[1].text == "ELLO" and runs[1].style.font_size_px == 16.0


def test_docx_w14_ligatures_and_kern_roundtrip() -> None:
    style = replace(CHAR, kerning_min_px=16.0, ligatures="standardContextual")
    doc = Document(
        blocks=(
            Paragraph(id="p1", runs=(Run(text="office", style=style),), style=PARA, revision=0),
        ),
        section=SectionProps(
            page_width_px=600.0,
            page_height_px=800.0,
            margin_px=PageMargins(top=40.0, bottom=40.0, left=40.0, right=40.0),
        ),
    )
    exported = run_export(doc, "docx").bytes
    reimported = run_import(exported).doc
    run_style = reimported.blocks[0].runs[0].style  # type: ignore[union-attr]
    assert run_style.kerning_min_px == 16.0
    assert run_style.ligatures == "standardContextual"


def test_list_bullet_glyph_maps_symbol_wingdings_webdings_to_unicode() -> None:
    assert bullet_glyph("\uf0b7", font_family="Symbol") == "\u2022"
    assert bullet_glyph("\uf061", font_family="Symbol") == "\u03b1"
    assert bullet_glyph("\uf04a", font_family="Wingdings") == "\u263a"
    assert bullet_glyph("\uf06a", font_family="Wingdings 2") == "\u2460"
    assert bullet_glyph("\uf022", font_family="Wingdings 3") == "\u2192"
    assert bullet_glyph("\uf069", font_family="Webdings") == "\u2139"


def test_pdf_segment_by_face_decodes_proprietary_symbol_fonts_without_notdef() -> None:
    register_builtin_fonts()
    primary = resolve_font("Symbol", False, False)
    assert primary.substituted is True
    segs = segment_by_face("\uf061+\uf062", primary, requested_family="Symbol")
    rendered = "".join(s.text for s in segs)
    assert "α" in rendered and "β" in rendered
    assert "\uf061" not in rendered

    wing = resolve_font("Wingdings", False, False)
    wing_segs = segment_by_face("\uf0fc", wing, requested_family="Wingdings")
    wing_text = "".join(s.text for s in wing_segs)
    assert wing_text in ("\u2714", "\u2713")
    assert "\uf0fc" not in wing_text


def test_pdf_font_face_kerning_adjustment_returns_int() -> None:
    register_builtin_fonts()
    resolved = resolve_font("Arimo", False, False)
    delta = resolved.font.kerning_adjustment(ord("A"), ord("V"))
    assert isinstance(delta, int)
