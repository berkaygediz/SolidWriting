# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the bundled CJK fallback face.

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
from solidwriting.formats.pdf.font_resolver import CJK_FONT_FILE, resolve_font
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

CJK = "中文测试，你好世界。"
ZHONG = 0x4E2D  # 中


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




def test_maps_every_noto_sans_sc_style_to_the_single_regular_face() -> None:
    """
    "maps every NotoSansSC style to the single Regular face, which has CJK glyphs"
    """
    for bold, italic in (
        (False, False),
        (True, False),
        (False, True),
        (True, True),
    ):
        r = resolve_font(CJK_FONT_FAMILY, bold, italic)
        assert r.file == "NotoSansSC-Regular.ttf"
        assert r.substituted is False
        assert r.font.has_glyph_for_code_point(ZHONG) is True


def test_latin_clones_lack_cjk_glyphs_the_root_cause_of_the_tofu() -> None:
    """
    "Latin clones lack CJK glyphs (the root cause of the tofu)"
    """
    assert resolve_font("Arial", False, False).font.has_glyph_for_code_point(ZHONG) is False
    times = resolve_font("Times New Roman", False, False)
    assert times.font.has_glyph_for_code_point(ZHONG) is False




def test_resolve_cjk_defaults_the_bundled_family_and_honors_the_empty_opt_out() -> None:
    """
    "resolveCjk defaults the fallback to the bundled family; explicit '' opts out"
    """
    assert resolve_cjk().fallback_font == CJK_FONT_FAMILY
    assert resolve_cjk(CjkConfig()).fallback_font == CJK_FONT_FAMILY
    assert resolve_cjk(CjkConfig(fallback_font="MyCustomCJK")).fallback_font == "MyCustomCJK"
    assert resolve_cjk(CjkConfig(fallback_font="")).fallback_font == ""




def test_renders_a_cjk_paragraph_to_a_valid_pdf_with_no_font_substitution() -> None:
    """
    "renders a CJK paragraph to a valid PDF with no font substitution (zero config)"
    """
    result = run_export(doc_of(CJK), "pdf")
    assert is_pdf(result.bytes)
    assert len(result.bytes) > 500
    assert _warning(result.warnings, "font-substituted") is None


def test_keeps_concurrent_exports_from_cross_contaminating_cjk_state() -> None:
    """
    "keeps concurrent exports from cross-contaminating CJK state"
    """
    with_fallback = run_export(doc_of(CJK), "pdf")
    opted_out = run_export(
        doc_of(CJK),
        "pdf",
        None,
        None,
        LayoutEngineOptions(
            cjk_fallback="",
            arabic_fallback=ARABIC_FONT_FAMILY,
            hebrew_fallback=HEBREW_FONT_FAMILY,
        ),
    )
    embedded = Path(CJK_FONT_FILE).stem.split("-", 1)[0]
    assert embedded in latin1(with_fallback.bytes)
    assert embedded not in latin1(opted_out.bytes)


def test_keeps_the_documents_own_family_in_docx_no_bundled_clone_leak() -> None:
    """
    "document family stays primary; CJK fallback lands only in w:eastAsia (Axis A)"
    """
    xml = docx_xml(run_export(doc_of(CJK), "docx").bytes)
    assert CJK in xml  # the CJK text is written verbatim
    assert "Calibri" in xml  # original family preserved on the run
    assert f'w:ascii="{CJK_FONT_FAMILY}"' not in xml  # primary family unchanged
    assert f'w:hAnsi="{CJK_FONT_FAMILY}"' not in xml
    assert f'w:eastAsia="{CJK_FONT_FAMILY}"' in xml  # Axis A: empty eastAsia slot
