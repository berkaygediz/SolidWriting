# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for minor paragraph props.

Layout effects of the minor paragraph props: ``w:widowControl`` drives
pagination (orphan/widow split rules), and ``w:textAlignment`` shifts the line's
shared baseline within a tall line box. The canvas stub (chars × ½ font-size)
makes both deterministic."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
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
# content box: 816-192 = 624 wide, 1056-192 = 864 tall; 16px chars at ½ size = 8px,
# so line height 1 → 16px lines → exactly 54 lines per page.
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

n = 0


def para(text: str, style: dict[str, object] | None = None) -> Paragraph:
    global n
    out = f"t{n}"
    n += 1
    return Paragraph(
        id=out,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=replace(PARA, **(style or {})),  # type: ignore[arg-type]
    )


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def doc(blocks: list[Paragraph]) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def pages_of(tree: LayoutTree, block_id: str) -> list[int]:
    return [pg.index for pg in tree.pages if any(b.block_id == block_id for b in pg.blocks)]


def first_line_ascent(tree: LayoutTree, block_id: str) -> float:
    for pg in tree.pages:
        for b in pg.blocks:
            if b.block_id == block_id:
                return b.lines[0].ascent
    raise RuntimeError(f"block {block_id} not placed")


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
CAPACITY: int = len(layout(doc([para(f"probe{i}") for i in range(400)])).pages[0].blocks)


def fillers() -> list[Paragraph]:
    return [para(f"f{i}") for i in range(CAPACITY - 1)]


# ~30 words wraps to several lines in the 624px content box, so only its first
# line could fit in the single remaining row.
MULTI_LINE: str = " ".join("lorem" for _ in range(30))


def test_default_on_moves_the_whole_paragraph_rather_than_strand_a_widow_line():
    """default (ON) moves the whole paragraph rather than strand a widow line"""
    tgt = para(MULTI_LINE)
    tree = layout(doc([*fillers(), tgt]))
    # Widow/orphan control keeps it whole on the next page - never a lone first line.
    assert pages_of(tree, tgt.id) == [1]


def test_widow_control_false_lets_the_paragraph_split_across_the_page_boundary():
    """widowControl:false lets the paragraph split across the page boundary"""
    tgt = para(MULTI_LINE, {"widow_control": False})
    tree = layout(doc([*fillers(), tgt]))
    # With the rule off, the first line stays on page 1 and the rest flows over.
    assert pages_of(tree, tgt.id) == [0, 1]


# ---------------------------------------------------------------------------


def ascent_for(v: str | None = None) -> float:
    p = para("hello world", {"line_height": 2, "text_alignment": v} if v else {"line_height": 2})
    return first_line_ascent(layout(doc([p])), p.id)


def test_orders_top_center_bottom():
    """orders top < center < bottom"""
    top = ascent_for("top")
    center = ascent_for("center")
    bottom = ascent_for("bottom")
    assert top < center
    assert center < bottom


def test_treats_baseline_and_absent_as_the_centered_default():
    """treats baseline (and absent) as the centered default"""
    assert ascent_for("baseline") == ascent_for(None)
    assert ascent_for("baseline") == ascent_for("center")
