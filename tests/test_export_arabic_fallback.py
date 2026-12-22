# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the bundled Arabic fallback face.

No Qt; the DOCX it does no I/O beyond the in-memory zip (the PDF its read the
bundled TTF faces through the font host and render PDF bytes in memory)."""

from __future__ import annotations

import dataclasses
import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.export_types import ExportWarning
from solidwriting.formats.pdf.font_resolver import ARABIC_FONT_FILE, resolve_font
from solidwriting.layout.clones import ARABIC_FONT_FAMILY, CJK_FONT_FAMILY, HEBREW_FONT_FAMILY
from solidwriting.layout.engine import LayoutEngineOptions
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Calibri, sans-serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="right",
    line_height=1.5,
    space_before_px=0,
    space_after_px=8,
    indent_first_line_px=0,
    indent_left_px=0,
    direction="rtl",
)

ARABIC = "مرحبا بالعالم"
MIM = 0x0645  # م - a Basic Arabic letter


def doc_of(text: str, **char: Any) -> Document:
    return Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(Run(text=text, style=dataclasses.replace(CHAR, **char)),),
                style=PARA,
            ),
        ),
    )


def docx_xml(result_bytes: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(result_bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def is_pdf(data: bytes) -> bool:
    return data[:4] == b"%PDF"


def latin1(data: bytes) -> str:
    return data.decode("latin1")


def _warning(warnings: tuple[ExportWarning, ...], code: str) -> ExportWarning | None:
    return next((w for w in warnings if w.code == code), None)


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()




def test_maps_every_noto_sans_arabic_style_to_the_single_regular_face() -> None:
    """
    "maps every NotoSansArabic style to the single Regular face, which has Arabic glyphs"
    """
    for bold, italic in (
        (False, False),
        (True, False),
        (False, True),
        (True, True),
    ):
        r = resolve_font(ARABIC_FONT_FAMILY, bold, italic)
        assert r.file == "NotoSansArabic-Regular.ttf"
        assert r.substituted is False
        assert r.font.has_glyph_for_code_point(MIM) is True


def test_arabic_face_shapes_the_run_to_non_zero_advance_with_at_least_one_glyph() -> None:
    """
    "Arabic face shapes the run to non-zero advance with at least one glyph"
    """
    r = resolve_font(ARABIC_FONT_FAMILY, False, False)
    run = r.font.layout(ARABIC)
    assert run.advance_width > 0
    assert len(run.glyphs) > 0


def test_latin_clones_lack_arabic_glyphs_the_root_cause_of_the_tofu() -> None:
    """
    "Latin clones lack Arabic glyphs (the root cause of the tofu)"
    """
    assert resolve_font("Arial", False, False).font.has_glyph_for_code_point(MIM) is False
    assert resolve_font("Calibri", False, False).font.has_glyph_for_code_point(MIM) is False




def test_renders_an_arabic_paragraph_to_a_valid_pdf_with_no_font_substitution() -> None:
    """
    "renders an Arabic paragraph to a valid PDF with no font substitution (zero config)"
    """
    result = run_export(doc_of(ARABIC), "pdf")
    assert is_pdf(result.bytes)
    assert len(result.bytes) > 500
    assert _warning(result.warnings, "font-substituted") is None


def test_embeds_the_arabic_face_in_the_pdf_family_name_present_in_the_byte_stream() -> None:
    """
    "embeds the Arabic face in the PDF (family name present in the byte stream)"
    """
    result = run_export(doc_of(ARABIC), "pdf")
    assert Path(ARABIC_FONT_FILE).stem.split("-", 1)[0] in latin1(result.bytes)


def test_keeps_the_documents_own_family_in_docx_no_bundled_clone_leak() -> None:
    """
    "document family stays primary; Arabic fallback lands only in the w:cs slot (Axis A)"
    """
    xml = docx_xml(run_export(doc_of(ARABIC), "docx").bytes)
    assert ARABIC in xml
    assert "Calibri" in xml
    assert f'w:ascii="{ARABIC_FONT_FAMILY}"' not in xml  # primary family unchanged
    assert f'w:hAnsi="{ARABIC_FONT_FAMILY}"' not in xml
    assert f'w:cs="{ARABIC_FONT_FAMILY}"' in xml  # Axis A: empty cs slot -> fallback


def test_opt_out_arabic_fallback_font_empty_does_not_embed_the_arabic_face() -> None:
    """
    "opt-out (arabicFallbackFont:'') does NOT embed the Arabic face"
    """
    result = run_export(
        doc_of(ARABIC),
        "pdf",
        None,
        None,
        LayoutEngineOptions(
            cjk_fallback=CJK_FONT_FAMILY,
            arabic_fallback="",
            hebrew_fallback=HEBREW_FONT_FAMILY,
        ),
    )
    embedded = Path(ARABIC_FONT_FILE).stem.split("-", 1)[0]
    assert embedded not in latin1(result.bytes)
