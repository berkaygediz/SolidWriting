# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for equation hit-testing.

hitTestEquation finds the display-equation block under a page point - the
geometry that powers right-click → "Edit Equation…"; inlineEquationAt returns
the inline equation's character range (a single U+FFFC run), both across the
whole box. These tests live in the ``math/layout/`` SUBDIRECTORY, which is
why the broader layout test sweep
missed them."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest
from unified_libs.math.mathml import parse_mathml

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import (
    InlineEquationRange,
    hit_test_equation,
    hit_test_selectable_object,
    inline_equation_at,
    object_rect,
)
from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    EquationBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.text import style_of_char_at

# --- builders ----------------------

FRAC = "<math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>"
CHAR: CharStyle = CharStyle(
    font_family="Times New Roman",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=8,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def doc_of(*blocks: object) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))  # type: ignore[arg-type]


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def placed_of(tree: LayoutTree, block_id: str) -> PlacedBlock:
    for pg in tree.pages:
        for pb in pg.blocks:
            if pb.block_id == block_id:
                return pb
    raise AssertionError(f"block {block_id} not placed")


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """``installMeasureHost()`` seam (Python: re-pin the deterministic shim and
    restore whatever context was installed)."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_returns_the_equation_block_id_at_its_center_and_none_off_it():
    """Returns the equation blockId at its center and None off it."""
    block = EquationBlock(
        id="eq",
        revision=0,
        align="center",
        equation=replace(parse_mathml(FRAC), display=True),
    )
    tree = layout(doc_of(block))
    placed = placed_of(tree, "eq")
    assert placed.equation is not None
    cx = placed.x + placed.equation.width / 2
    cy = placed.y + placed.equation.height / 2

    hit = hit_test_equation(tree, 0, cx, cy)
    assert hit is not None
    assert hit.block_id == "eq"
    assert hit_test_equation(tree, 0, placed.x - 50, cy) is None

    # Selectable like an image: the generic object hit-test + object_rect resolve it.
    sel = hit_test_selectable_object(tree, 0, cx, cy)
    assert sel is not None
    assert sel.block_id == "eq"
    rect = object_rect(tree, "eq")
    assert rect is not None
    assert rect.width == close(placed.equation.width)
    assert rect.height == close(placed.equation.height)


def test_inline_equation_at_returns_the_inline_equations_character_range():
    """inlineEquationAt returns the inline equation's character range"""
    para = Paragraph(
        id="p",
        revision=0,
        style=PARA,
        runs=(
            Run(text="x = ", style=CHAR),
            Run(
                text="￼",
                style=replace(
                    CHAR, equation=replace(parse_mathml(FRAC), display=False)
                ),
            ),
            Run(text=" ok", style=CHAR),
        ),
    )
    tree = layout(doc_of(para))
    block0 = tree.pages[0].blocks[0]
    frag = next(
        (f for line in block0.lines for f in line.fragments if f.equation is not None),
        None,
    )
    assert frag is not None
    cy = block0.y + block0.lines[0].y + 8
    fx = block0.x + frag.x
    # The equation run is "x = " (4 chars) → offset 4..5. It must resolve across
    # the WHOLE box - both the left and right halves (the reported bug: only the
    # right half worked).
    for frac in (0.2, 0.5, 0.8):
        hit = inline_equation_at(tree, 0, fx + frag.width * frac, cy)
        assert hit == InlineEquationRange(block_id="p", start=4, end=5), f"frac={frac}"
    # And the run AT the sentinel index carries the equation (styleOfCharAt), while
    # the char before it (the space) does not.
    at_sentinel = style_of_char_at(para.runs, 4)
    assert at_sentinel is not None
    assert at_sentinel.equation is not None
    at_space = style_of_char_at(para.runs, 3)
    assert at_space is not None
    assert at_space.equation is None
