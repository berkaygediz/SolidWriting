# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Partial font configuration keeps the unnamed defaults.

A config may override the CJK, Arabic and Hebrew fallback faces independently. ``{
fallbackFont: "" }`` opts out of CJK **only** - Arabic and Hebrew keep the bundled faces.
:func:`solidwriting.formats.export_pipeline.run_export` fills each field the same way (an
empty string still opts out; only an absent/``None`` field falls back to the bundled default).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.pdf.font_resolver import ARABIC_FONT_FILE, CJK_FONT_FILE
from solidwriting.layout.clones import ARABIC_FONT_FAMILY, CJK_FONT_FAMILY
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
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=8,
    indent_first_line_px=0,
    indent_left_px=0,
)
RTL = dataclasses.replace(PARA, align="right", direction="rtl")

#: One run per script, so each fallback is exercised by the same document.
CJK = "中文测试，你好世界。"
ARABIC = "مرحبا بالعالم"


def _block(id: str, text: str, style: ParaStyle) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=(Run(text=text, style=CHAR),), style=style)


def _doc() -> Document:
    return Document(
        section=SECTION,
        blocks=(_block("zh", CJK, PARA), _block("ar", ARABIC, RTL)),
    )


def _families(cjk: LayoutEngineOptions | None) -> set[str]:
    """The bundled script faces actually referenced by this job's PDF bytes."""
    result = run_export(_doc(), "pdf", None, None, cjk)
    stream: Any = result.bytes.decode("latin1")
    files = {CJK_FONT_FAMILY: CJK_FONT_FILE, ARABIC_FONT_FAMILY: ARABIC_FONT_FILE}
    return {
        family
        for family, file in files.items()
        if Path(file).stem.split("-", 1)[0] in stream
    }


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    """Layout measures text - the same barrier every export suite installs."""
    install_measure_host()


def test_no_config_keeps_both_bundled_script_fallbacks() -> None:
    """Zero config: both bundled fallbacks are used."""
    assert _families(None) == {CJK_FONT_FAMILY, ARABIC_FONT_FAMILY}


def test_a_config_naming_only_cjk_keeps_the_arabic_default() -> None:
    """``{ cjkFallback: "" }`` opts out of CJK only."""
    got = _families(LayoutEngineOptions(cjk_fallback=""))
    assert CJK_FONT_FAMILY not in got  # the empty string really did opt out
    assert ARABIC_FONT_FAMILY in got  # …and the unnamed field kept its default


def test_a_config_naming_only_arabic_keeps_the_cjk_default() -> None:
    """The mirror leg: ``{ arabicFallbackFont: "" }`` only."""
    got = _families(LayoutEngineOptions(arabic_fallback=""))
    assert ARABIC_FONT_FAMILY not in got
    assert CJK_FONT_FAMILY in got


def test_a_config_naming_every_field_keeps_only_what_it_names() -> None:
    """An explicit empty string wins for every field named."""
    got = _families(
        LayoutEngineOptions(cjk_fallback="", arabic_fallback="", hebrew_fallback="")
    )
    assert got == set()
