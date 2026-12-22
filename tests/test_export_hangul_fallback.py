# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the bundled Hangul fallback face.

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
from solidwriting.formats.pdf.font_resolver import HANGUL_FONT_FILE, resolve_font
from solidwriting.layout.clones import (
    ARABIC_FONT_FAMILY,
    CJK_FONT_FAMILY,
    HANGUL_FONT_FAMILY,
    HEBREW_FONT_FAMILY,
)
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
from solidwriting.ui.config import CjkConfig, resolve_cjk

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
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=8,
    indent_first_line_px=0,
    indent_left_px=0,
)

HANGUL = "\uc548\ub155\ud558\uc138\uc694"
GA = 0xAC00  # 가 - a Hangul syllable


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




def test_maps_every_noto_sans_kr_style_to_the_single_regular_face() -> None:
    """
    "maps every NotoSansKR style to the single Regular face, which has Hangul glyphs"
    """
    for bold, italic in (
        (False, False),
        (True, False),
        (False, True),
        (True, True),
    ):
        r = resolve_font(HANGUL_FONT_FAMILY, bold, italic)
        assert r.file == "NotoSansKR-Regular.ttf"
        assert r.substituted is False
        assert r.font.has_glyph_for_code_point(GA) is True


def test_hangul_face_lays_out_the_run_to_non_zero_advance_with_at_least_one_glyph() -> None:
    """
    "Hangul face lays out the run to non-zero advance with at least one glyph"
    """
    r = resolve_font(HANGUL_FONT_FAMILY, False, False)
    run = r.font.layout(HANGUL)
    assert run.advance_width > 0
    assert len(run.glyphs) > 0


def test_the_default_font_clones_lack_hangul_glyphs_the_root_cause_of_the_tofu() -> None:
    """
    "the default-font clones lack Hangul glyphs (the root cause of the tofu)"
    """
    # Calibri→Carlito is the showcase document's default face; Cambria→Caladea and
    # Georgia→Gelasio also lack Hangul. Hangul runs in these exported as tofu
    # before the fallback. (No bundled face other than NotoSansKR covers U+AC00 -
    # the CJK face included - which is why the script-split routes Hangul runs to
    # the bundled KR face.)
    assert resolve_font("Calibri", False, False).font.has_glyph_for_code_point(GA) is False
    assert resolve_font("Cambria", False, False).font.has_glyph_for_code_point(GA) is False
    assert resolve_font("Georgia", False, False).font.has_glyph_for_code_point(GA) is False




def test_resolve_cjk_defaults_the_hangul_fallback_and_honors_the_empty_opt_out() -> None:
    """
    "resolveCjk defaults the Hangul fallback to the bundled family; explicit '' opts out"
    """
    assert resolve_cjk().hangul_fallback_font == HANGUL_FONT_FAMILY
    assert resolve_cjk(CjkConfig()).hangul_fallback_font == HANGUL_FONT_FAMILY
    assert (
        resolve_cjk(CjkConfig(hangul_fallback_font="MyCustomHangul")).hangul_fallback_font
        == "MyCustomHangul"
    )
    assert resolve_cjk(CjkConfig(hangul_fallback_font="")).hangul_fallback_font == ""




def test_renders_a_hangul_paragraph_to_a_valid_pdf_with_no_font_substitution() -> None:
    """
    "renders a Hangul paragraph to a valid PDF with no font substitution (zero config)"
    """
    result = run_export(doc_of(HANGUL), "pdf")
    assert is_pdf(result.bytes)
    assert len(result.bytes) > 500
    assert _warning(result.warnings, "font-substituted") is None


def test_embeds_the_hangul_face_in_the_pdf_family_name_present_in_the_byte_stream() -> None:
    """
    "embeds the Hangul face in the PDF (family name present in the byte stream)"
    """
    result = run_export(doc_of(HANGUL), "pdf")
    assert Path(HANGUL_FONT_FILE).stem.split("-", 1)[0] in latin1(result.bytes)


def test_keeps_the_documents_own_family_in_docx_no_bundled_clone_leak() -> None:
    """
    "document family stays primary; Hangul fallback lands only in w:eastAsia (Axis A)"
    """
    xml = docx_xml(run_export(doc_of(HANGUL), "docx").bytes)
    assert HANGUL in xml
    assert "Calibri" in xml
    assert f'w:ascii="{HANGUL_FONT_FAMILY}"' not in xml  # primary family unchanged
    assert f'w:hAnsi="{HANGUL_FONT_FAMILY}"' not in xml
    assert f'w:eastAsia="{HANGUL_FONT_FAMILY}"' in xml  # Axis A: empty eastAsia slot


def test_opt_out_hangul_fallback_font_empty_does_not_embed_the_hangul_face() -> None:
    """
    "opt-out (hangulFallbackFont:'') does NOT embed the Hangul face"
    """
    result = run_export(
        doc_of(HANGUL),
        "pdf",
        None,
        None,
        LayoutEngineOptions(
            cjk_fallback=CJK_FONT_FAMILY,
            arabic_fallback=ARABIC_FONT_FAMILY,
            hangul_fallback="",
            hebrew_fallback=HEBREW_FONT_FAMILY,
        ),
    )
    embedded = Path(HANGUL_FONT_FILE).stem.split("-", 1)[0]
    assert embedded not in latin1(result.bytes)
