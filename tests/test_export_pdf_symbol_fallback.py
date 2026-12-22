# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for non-Latin symbol fallback.

No Qt. I/O: reads the bundled TTF faces and renders PDF bytes in memory."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.formats.export_types import ExportWarning
from solidwriting.formats.pdf.font_resolver import resolve_font, segment_by_face
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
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


def para(text: str, char: dict[str, object] | None = None) -> Paragraph:
    _pid[0] += 1
    return Paragraph(
        id=f"sp{_pid[0]}",
        revision=0,
        runs=(Run(text=text, style=replace(CHAR, **(char or {}))),),
        style=PARA,
    )


def doc_of(*blocks: object) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))  # type: ignore[arg-type]


def is_pdf(data: bytes) -> bool:
    return data[:4] == b"%PDF"


def latin1(data: bytes) -> str:
    return data.decode("latin1")


def _warning(warnings: tuple[ExportWarning, ...], code: str) -> ExportWarning | None:
    return next((w for w in warnings if w.code == code), None)


# segment_by_face - per-glyph fallback segmentation


def test_returns_a_single_primary_segment_for_ascii_only_text_fast_path() -> None:
    """
    "returns a single primary segment for ASCII-only text (fast path)"
    """
    primary = resolve_font("Calibri", False, False)
    segs = segment_by_face("Hello, world.", primary)
    assert len(segs) == 1
    assert segs[0].text == "Hello, world."
    assert segs[0].face.file == primary.file


def test_routes_u2713_to_a_fallback_face_that_has_the_glyph() -> None:
    """
    "routes ✓ U+2713 to a fallback face that has the glyph"
    """
    primary = resolve_font("Calibri", False, False)
    assert primary.font.has_glyph_for_code_point(0x2713) is False  # root-cause check

    segs = segment_by_face("✓", primary)
    assert len(segs) == 1
    assert segs[0].face.font.has_glyph_for_code_point(0x2713) is True
    assert segs[0].face.file != primary.file


def test_routes_u2612_to_stixtwomath_ballot_box_with_x() -> None:
    """
    "routes ☒ U+2612 to StixTwoMath (ballot box with X)"
    """
    primary = resolve_font("Calibri", False, False)
    segs = segment_by_face("☒", primary)
    assert segs[0].face.font.has_glyph_for_code_point(0x2612) is True


def test_splits_mixed_latin_and_symbol_text_into_correct_segments() -> None:
    """
    "splits mixed Latin + symbol text into correct segments"
    """
    primary = resolve_font("Calibri", False, False)
    # "A" in primary, "✓" in fallback, "B" in primary again
    segs = segment_by_face("A✓B", primary)
    # 3 segments: A (primary), ✓ (fallback), B (primary)
    assert len(segs) == 3
    assert segs[0].text == "A"
    assert segs[0].face.file == primary.file
    assert segs[1].text == "✓"
    assert segs[1].face.font.has_glyph_for_code_point(0x2713) is True
    assert segs[2].text == "B"
    assert segs[2].face.file == primary.file


def test_merges_adjacent_symbols_that_belong_to_the_same_fallback_face() -> None:
    """
    "merges adjacent symbols that belong to the same fallback face"
    """
    primary = resolve_font("Calibri", False, False)
    # ✓ and ☒ should both go to StixTwoMath → one segment
    segs = segment_by_face("✓☒", primary)
    assert len(segs) == 1
    assert segs[0].text == "✓☒"
    assert segs[0].face.font.has_glyph_for_code_point(0x2713) is True


def test_keeps_a_trailing_variation_selector_glued_to_its_base_symbol() -> None:
    """
    "keeps a trailing variation selector glued to its base symbol (☑️ → one run)"
    """
    primary = resolve_font("Calibri", False, False)
    # ☑ U+2611 + VS16 U+FE0F - the selector must not split onto the primary face.
    segs = segment_by_face("☑️", primary)
    assert len(segs) == 1
    assert segs[0].text == "☑️"
    assert segs[0].face.font.has_glyph_for_code_point(0x2611) is True


# PdfMeasureContext - per-glyph fallback advances


def test_measures_u2713_with_a_nonzero_advance_fallback_face_not_notdef() -> None:
    """
    "measures ✓ with a nonzero advance (fallback face, not .notdef)"
    """
    ctx = PdfMeasureContext()
    ctx.font = "16px Calibri, sans-serif"
    assert ctx.measure_text("✓").width > 0


def test_measures_u2612_with_a_nonzero_advance() -> None:
    """
    "measures ☒ with a nonzero advance"
    """
    ctx = PdfMeasureContext()
    ctx.font = "16px Calibri, sans-serif"
    assert ctx.measure_text("☒").width > 0


def test_measure_is_consistent_across_calls_cache_and_determinism() -> None:
    """
    "measure is consistent across calls (cache and determinism)"
    """
    ctx = PdfMeasureContext()
    ctx.font = "16px Calibri, sans-serif"
    w1 = ctx.measure_text("✓ done").width
    w2 = ctx.measure_text("✓ done").width
    assert w1 == w2
    assert w1 > 0


def test_latin_only_advance_is_unchanged_by_the_fallback_path_fast_path() -> None:
    """
    "Latin-only advance is unchanged by the fallback path (fast path)"
    """
    # The ASCII fast path must return the same value as the original single-face
    # layout call.  We verify this by measuring with the old approach directly.
    ctx = PdfMeasureContext()
    ctx.font = "16px Calibri, sans-serif"
    primary = resolve_font("Calibri", False, False)
    text = "The quick brown fox"
    direct = primary.font.layout_advance(text) * (16.0 / primary.font.units_per_em)
    assert abs(ctx.measure_text(text).width - direct) < 5e-6  # within 0.00001 of direct


# PDF export - non-Latin symbol fallback


def test_embeds_stixtwomath_when_a_run_contains_u2713() -> None:
    """
    "embeds StixTwoMath when a run contains ✓"
    """
    result = run_pdf_export(doc_of(para("✓ supported")))
    assert is_pdf(result.bytes)
    # No substitution warning on the primary (Calibri/Carlito) font.
    assert _warning(result.warnings, "font-substituted") is None
    # StixTwoMath must be embedded as a font resource.
    # The PDF writer embeds fonts under their PostScript name (STIXTwoMath),
    # differs from our registration key (StixTwoMath / StixTwoMath-Regular.ttf).
    assert "STIXTwoMath" in latin1(result.bytes)


def test_embeds_stixtwomath_when_a_run_contains_u2612_ballot_box_with_x() -> None:
    """
    "embeds StixTwoMath when a run contains ☒ (ballot box with X)"
    """
    result = run_pdf_export(doc_of(para("Status: ☒")))
    assert is_pdf(result.bytes)
    # The PDF writer embeds fonts under their PostScript name (STIXTwoMath),
    # differs from our registration key (StixTwoMath / StixTwoMath-Regular.ttf).
    assert "STIXTwoMath" in latin1(result.bytes)


def test_embeds_stixtwomath_for_all_four_ballot_box_variants() -> None:
    """
    "embeds StixTwoMath for all four ballot-box variants"
    """
    result = run_pdf_export(doc_of(para("☐ unchecked  ☑ checked  ☒ rejected")))
    assert is_pdf(result.bytes)
    # The PDF writer embeds fonts under their PostScript name (STIXTwoMath),
    # differs from our registration key (StixTwoMath / StixTwoMath-Regular.ttf).
    assert "STIXTwoMath" in latin1(result.bytes)


def test_does_not_embed_stixtwomath_for_a_latin_only_run_byte_identical_fast_path() -> None:
    """
    "does NOT embed StixTwoMath for a Latin-only run (byte-identical fast path)"
    """
    result = run_pdf_export(doc_of(para("Hello, world. No symbols here.")))
    assert is_pdf(result.bytes)
    # StixTwoMath (PostScript name: STIXTwoMath) should not be embedded
    # when it was never needed for a fallback glyph.
    assert "STIXTwoMath" not in latin1(result.bytes)


def test_renders_a_paragraph_mixing_latin_and_u2713_without_font_substituted_warning() -> None:
    """
    "renders a paragraph mixing Latin and ✓ without font-substituted warning"
    """
    result = run_pdf_export(doc_of(para("Feature A — ✓ done, Feature B — ✗ pending")))
    assert _warning(result.warnings, "font-substituted") is None
