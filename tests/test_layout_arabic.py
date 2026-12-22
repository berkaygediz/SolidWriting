# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for Arabic script-split + line breaking.

Measurement: the deterministic measurement shim (width = u16_len x size x 0.5,
ascent 0.8, descent 0.2) is Python's DEFAULT metrics context, so numeric
expectations carry over unchanged. Skips: none."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.prepare_cache import (
    script_split_runs,
    set_active_arabic_fallback,
    set_active_cjk_fallback,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

# --- builders -------------------------------

CHAR: CharStyle = CharStyle(
    font_family="Arial, sans-serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_next_id = 0


def fresh() -> str:
    global _next_id
    out = f"t{_next_id}"
    _next_id += 1
    return out


def para(runs: Sequence[Run], style: dict[str, object] | None = None) -> Paragraph:
    return Paragraph(
        id=fresh(),
        revision=0,
        runs=tuple(runs),
        style=replace(PARA, **(style or {})),  # type: ignore[arg-type]
    )


def doc(p: Paragraph) -> Document:
    return Document(section=SECTION, blocks=(p,))


@pytest.fixture(autouse=True)
def _reset_fallbacks() -> Iterator[None]:
    """Clear the active CJK and Arabic fallbacks after each test."""
    set_active_cjk_fallback(None)
    set_active_arabic_fallback(None)
    yield
    set_active_cjk_fallback(None)
    set_active_arabic_fallback(None)


# ---------------------------------------------------------------------------


def test_is_a_no_op_when_no_arabic_fallback_is_configured():
    """is a no-op when no Arabic fallback is configured"""
    set_active_arabic_fallback(None)
    runs = (Run(text="مرحبا بالعالم", style=CHAR),)
    assert script_split_runs(runs) is runs


def test_splits_a_mixed_run_into_latin_arabic_pieces_retargeting_arabic_to_the_fallback():
    """splits a mixed run into Latin + Arabic pieces, retargeting Arabic to the fallback"""
    set_active_arabic_fallback("NotoArabic")
    runs = (Run(text="hello مرحبا world", style=CHAR),)
    split = script_split_runs(runs)
    assert [r.text for r in split] == ["hello ", "مرحبا", " world"]
    assert split[0].style.font_family == "Arial, sans-serif"
    assert split[1].style.font_family == "NotoArabic"
    assert split[2].style.font_family == "Arial, sans-serif"
    # Offset-transparent: concatenation preserved.
    assert "".join(r.text for r in split) == "hello مرحبا world"


def test_leaves_a_pure_latin_run_untouched_even_with_arabic_fallback_configured():
    """leaves a pure-Latin run untouched even with Arabic fallback configured"""
    set_active_arabic_fallback("NotoArabic")
    runs = (Run(text="hello", style=CHAR),)
    assert script_split_runs(runs) is runs


def test_handles_a_run_that_is_all_arabic():
    """handles a run that is all Arabic"""
    set_active_arabic_fallback("NotoArabic")
    runs = (Run(text="مرحبا", style=CHAR),)
    split = script_split_runs(runs)
    assert len(split) == 1
    assert split[0].style.font_family == "NotoArabic"


def test_splits_correctly_when_both_cjk_and_arabic_fallbacks_are_active():
    """splits correctly when both CJK and Arabic fallbacks are active"""
    set_active_cjk_fallback("NotoCJK")
    set_active_arabic_fallback("NotoArabic")
    runs = (Run(text="abc مرحبا 中文 xyz", style=CHAR),)
    split = script_split_runs(runs)
    texts = [r.text for r in split]
    families = [r.style.font_family for r in split]
    # "abc " is Latin, "مرحبا" Arabic, " " Latin, "中文" CJK, " xyz" Latin
    assert texts == ["abc ", "مرحبا", " ", "中文", " xyz"]
    assert families[0] == "Arial, sans-serif"
    assert families[1] == "NotoArabic"
    assert families[2] == "Arial, sans-serif"
    assert families[3] == "NotoCJK"
    assert families[4] == "Arial, sans-serif"
    assert "".join(texts) == "abc مرحبا 中文 xyz"


def test_does_not_re_split_a_run_already_targeting_the_arabic_fallback_family():
    """does not re-split a run already targeting the Arabic fallback family"""
    set_active_arabic_fallback("NotoArabic")
    arabic_style = replace(CHAR, font_family="NotoArabic")
    runs = (Run(text="مرحبا", style=arabic_style),)
    assert script_split_runs(runs) is runs


# ---------------------------------------------------------------------------


def test_wraps_long_arabic_text_at_word_boundaries():
    """wraps long Arabic text at word boundaries"""
    # A paragraph of repeated Arabic words wide enough to require line breaks.
    text = "مرحبا بالعالم " * 20
    p = para((Run(text=text, style=CHAR),), {"direction": "rtl"})
    tree = create_layout_engine().layout(doc(p))
    lines = tree.pages[0].blocks[0].lines
    assert len(lines) > 1
    assert all(len(line.fragments) > 0 for line in lines)
