# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for CJK script-split + line breaking.

Measurement: the deterministic measurement shim (width = u16_len x size x 0.5) is
Python's DEFAULT metrics context, so expectations carry over unchanged.
Skips: none."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.prepare_cache import script_split_runs, set_active_cjk_fallback
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

# --- builders ---------------------------------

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
def _reset_fallback() -> Iterator[None]:
    set_active_cjk_fallback(None)
    yield
    set_active_cjk_fallback(None)


# ---------------------------------------------------------------------------


def test_is_a_no_op_when_no_fallback_font_is_configured():
    """is a no-op when no fallback font is configured"""
    set_active_cjk_fallback(None)
    runs = (Run(text="abc世界xyz", style=CHAR),)
    assert script_split_runs(runs) is runs


def test_splits_a_mixed_run_into_latin_cjk_pieces_retargeting_cjk_to_the_fallback():
    """splits a mixed run into Latin + CJK pieces, retargeting CJK to the fallback"""
    set_active_cjk_fallback("NotoCJK")
    runs = (Run(text="abc世界xyz", style=CHAR),)
    split = script_split_runs(runs)
    assert [r.text for r in split] == ["abc", "世界", "xyz"]
    assert split[0].style.font_family == "Arial, sans-serif"
    assert split[1].style.font_family == "NotoCJK"  # CJK piece retargeted
    assert split[2].style.font_family == "Arial, sans-serif"
    # Offset-transparent: concatenation + length preserved.
    assert "".join(r.text for r in split) == "abc世界xyz"


def test_leaves_a_pure_latin_run_untouched_even_with_a_fallback_configured():
    """leaves a pure-Latin run untouched even with a fallback configured"""
    set_active_cjk_fallback("NotoCJK")
    runs = (Run(text="hello", style=CHAR),)
    assert script_split_runs(runs) is runs


# ---------------------------------------------------------------------------


def test_breaks_long_cjk_text_between_characters_no_spaces_needed():
    """breaks long CJK text between characters (no spaces needed)"""
    # 40 CJK chars at 8px = 320px; content box 624px → wraps once or more.
    text = "今" * 120  # 今×120
    p = para((Run(text=text, style=CHAR),))
    tree = create_layout_engine().layout(doc(p))
    lines = tree.pages[0].blocks[0].lines
    assert len(lines) > 1
    # Every line carries text (broke mid-run, not one giant overflowing line).
    assert all(len(line.fragments) > 0 for line in lines)
