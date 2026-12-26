# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for w:defaultTabStop interval.

w:defaultTabStop (settings.xml) drives the tab interval a ``	`` advances by when
it runs past the last explicit tab stop. The canvas stub makes glyph width =
chars x ½ font-size, so the geometry is exact: "a" (one 16px char) is 8px wide,
and the first default stop strictly past 8px is the interval itself."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

# --- builders -----------------------

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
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


def tabbed_doc(default_tab_stop_px: float | None = None) -> Document:
    p = Paragraph(
        id="p0",
        revision=0,
        runs=(Run(text="a\tb", style=CHAR),),
        style=PARA,
    )
    return Document(section=SECTION, blocks=(p,), default_tab_stop_px=default_tab_stop_px)


def tabbed_x(d: Document) -> float:
    """fragment whose text is "b" - i.e. where the tab landed."""
    tree = create_layout_engine().layout(d)
    frags = [
        f for line in tree.pages[0].blocks[0].lines for f in line.fragments
    ]
    b = next((f for f in frags if f.text == "b"), None)
    assert b is not None, "expected a fragment for the text after the tab"
    return b.x


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """Re-pin the measure seam to the deterministic shim for every test here and
    restore whatever context was installed (Python shares one process across
    test modules)."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_falls_back_to_words_0_5in_48px_default_when_the_doc_sets_none():
    """falls back to OOXML's 0.5in (48px) default when the doc sets none"""
    assert tabbed_x(tabbed_doc()) == close(48, 1)


def test_honors_a_custom_default_tab_interval_a_t_past_the_last_stop_advances_by_it():
    """honors a custom default tab interval (a \t past the last stop advances by it)"""
    assert tabbed_x(tabbed_doc(96)) == close(96, 1)
    assert tabbed_x(tabbed_doc(72)) == close(72, 1)


def test_a_non_positive_override_is_ignored_keeps_the_48px_fallback():
    """a non-positive override is ignored (keeps the 48px fallback)"""
    assert tabbed_x(tabbed_doc(0)) == close(48, 1)
