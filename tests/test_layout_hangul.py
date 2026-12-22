# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for Hangul script-split + line breaking.

Measurement: the deterministic measurement shim (width = u16_len x size x 0.5) is
Python's DEFAULT metrics context, so expectations carry over unchanged.
Skips: none."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.prepare_cache import (
    script_split_runs,
    set_active_arabic_fallback,
    set_active_cjk_fallback,
    set_active_hangul_fallback,
    set_active_hebrew_fallback,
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

# --- builders ------------------------------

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
    """Clear the active script fallbacks after each test."""
    set_active_cjk_fallback(None)
    set_active_arabic_fallback(None)
    set_active_hangul_fallback(None)
    set_active_hebrew_fallback(None)
    yield
    set_active_cjk_fallback(None)
    set_active_arabic_fallback(None)
    set_active_hangul_fallback(None)
    set_active_hebrew_fallback(None)


# ---------------------------------------------------------------------------


def test_is_a_no_op_when_no_hangul_fallback_is_configured():
    """is a no-op when no Hangul fallback is configured"""
    set_active_hangul_fallback(None)
    runs = (Run(text="\ud55c\uae00 \ud14c\uc2a4\ud2b8", style=CHAR),)
    assert script_split_runs(runs) is runs


def test_splits_a_mixed_run_into_latin_hangul_pieces_retargeting_hangul_to_the_fallback():
    """splits a mixed run into Latin + Hangul pieces, retargeting Hangul to the fallback"""
    set_active_hangul_fallback("NotoKr")
    runs = (Run(text="hello \ud55c\uae00 world", style=CHAR),)
    split = script_split_runs(runs)
    assert [r.text for r in split] == ["hello ", "\ud55c\uae00", " world"]
    assert split[0].style.font_family == "Arial, sans-serif"
    assert split[1].style.font_family == "NotoKr"
    assert split[2].style.font_family == "Arial, sans-serif"
    # Offset-transparent: concatenation preserved.
    assert "".join(r.text for r in split) == "hello \ud55c\uae00 world"


def test_leaves_a_pure_latin_run_untouched_even_with_hangul_fallback_configured():
    """leaves a pure-Latin run untouched even with Hangul fallback configured"""
    set_active_hangul_fallback("NotoKr")
    runs = (Run(text="hello", style=CHAR),)
    assert script_split_runs(runs) is runs


def test_handles_a_run_that_is_all_hangul():
    """handles a run that is all Hangul"""
    set_active_hangul_fallback("NotoKr")
    runs = (Run(text="\ud55c\uae00", style=CHAR),)
    split = script_split_runs(runs)
    assert len(split) == 1
    assert split[0].style.font_family == "NotoKr"


def test_does_not_re_split_a_run_already_targeting_the_hangul_fallback_family():
    """does not re-split a run already targeting the Hangul fallback family"""
    set_active_hangul_fallback("NotoKr")
    hangul_style = replace(CHAR, font_family="NotoKr")
    runs = (Run(text="\ud55c\uae00", style=hangul_style),)
    assert script_split_runs(runs) is runs


def test_splits_correctly_when_cjk_arabic_hangul_and_hebrew_fallbacks_are_all_active():
    """splits correctly when CJK, Arabic, Hangul and Hebrew fallbacks are all active"""
    set_active_cjk_fallback("NotoCJK")
    set_active_arabic_fallback("NotoArabic")
    set_active_hangul_fallback("NotoKr")
    set_active_hebrew_fallback("NotoHebrew")
    # "abc " Latin, "한" Hangul, " " Latin, "م" Arabic, " " Latin, "中文" CJK,
    # " " Latin, "א" Hebrew, " xyz" Latin.
    runs = (Run(text="abc \ud55c \u0645 \u4E2D\u6587 \u05D0 xyz", style=CHAR),)
    split = script_split_runs(runs)
    texts = [r.text for r in split]
    families = [r.style.font_family for r in split]
    assert texts == [
        "abc ",
        "\ud55c",
        " ",
        "\u0645",
        " ",
        "\u4E2D\u6587",
        " ",
        "\u05D0",
        " xyz",
    ]
    assert families[0] == "Arial, sans-serif"
    assert families[1] == "NotoKr"
    assert families[3] == "NotoArabic"
    assert families[5] == "NotoCJK"
    assert families[7] == "NotoHebrew"
    assert "".join(texts) == "abc \ud55c \u0645 \u4E2D\u6587 \u05D0 xyz"


# ---------------------------------------------------------------------------


def test_wraps_long_hangul_text_at_word_boundaries():
    """wraps long Hangul text at word boundaries"""
    text = "\ud55c\uae00 \uc5b8\uc5b4 \ud14c\uc2a4\ud2b8 " * 20
    p = para((Run(text=text, style=CHAR),))
    tree = create_layout_engine().layout(doc(p))
    lines = tree.pages[0].blocks[0].lines
    assert len(lines) > 1
    assert all(len(line.fragments) > 0 for line in lines)
