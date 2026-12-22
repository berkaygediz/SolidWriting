# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for display equation layout.

End-to-end: a display EquationBlock goes through the real layout engine (with
the headless measurement host) and comes out as a placed equation carrying a
typeset box of glyphs + rules. Guards the model -> layout -> geometry spine."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest
from unified_libs.math.math_ast import MathEquation
from unified_libs.math.mathml import latex_to_math, parse_mathml

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    Document,
    EquationBlock,
    PageMargins,
    SectionProps,
)

# --- builders ------------------------

QUAD = (
    "<math><mi>x</mi><mo>=</mo><mfrac><mrow><mo>-</mo><mi>b</mi><mo>±</mo>"
    "<msqrt><mrow><msup><mi>b</mi><mn>2</mn></msup><mo>-</mo><mn>4</mn><mi>a</mi><mi>c</mi></mrow></msqrt>"
    "</mrow><mrow><mn>2</mn><mi>a</mi></mrow></mfrac></math>"
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def doc_with(*blocks: object) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))  # type: ignore[arg-type]


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def placed_of(tree: LayoutTree, block_id: str) -> PlacedBlock:
    for pg in tree.pages:
        for pb in pg.blocks:
            if pb.block_id == block_id:
                return pb
    raise AssertionError(f"block {block_id} not placed")


def latex_block(block_id: str, src: str) -> EquationBlock:
    return EquationBlock(
        id=block_id,
        revision=0,
        align="center",
        equation=MathEquation(root=latex_to_math(src), display=True),
    )


def mathml_block(block_id: str, xml: str) -> EquationBlock:
    return EquationBlock(
        id=block_id,
        revision=0,
        align="center",
        equation=replace(parse_mathml(xml), display=True),
    )


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """seam (Python: re-pin the deterministic shim and restore the prior context)."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_places_a_centered_equation_with_a_typeset_box_of_glyphs_and_rules():
    """places a centered equation with a typeset box of glyphs and rules"""
    tree = layout(doc_with(mathml_block("e1", QUAD)))
    placed = placed_of(tree, "e1")
    assert placed.equation is not None
    eq = placed.equation
    assert eq.width > 0
    assert eq.height > 0
    assert len(eq.box.glyphs) > 5  # x = -b ± √ ... 2a
    assert len(eq.box.rules) >= 2  # fraction bar + radical vinculum
    # The √ surd and the variable b (remapped to math-italic) both appear.
    assert any(g.text == "√" for g in eq.box.glyphs)
    assert any(g.text == "\U0001D44F" for g in eq.box.glyphs)  # 𝑏


def test_typesets_a_latex_authored_quadratic_with_a_fraction_bar_radical():
    """typesets a LaTeX-authored quadratic with a fraction bar + radical"""
    block = latex_block("lx", "x = \\frac{-b \\pm \\sqrt{b^2-4ac}}{2a}")
    tree = layout(doc_with(block))
    eq = placed_of(tree, "lx").equation
    assert eq is not None
    assert len(eq.box.rules) >= 2  # fraction bar + radical vinculum
    assert any(g.text == "√" for g in eq.box.glyphs)
    assert any(g.text == "±" for g in eq.box.glyphs)
    assert eq.height > 40  # stacked (display 22px), not a flat line


def test_vertically_centers_matrix_brackets_with_the_matrix_content():
    """vertically centers matrix brackets with the matrix content"""
    block = latex_block("mx", "\\begin{bmatrix} 1 & 0 \\\\ 0 & 1 \\end{bmatrix}")
    tree = layout(doc_with(block))
    eq = placed_of(tree, "mx").equation
    assert eq is not None
    bracket = next((g for g in eq.box.glyphs if g.text == "["), None)
    nums = [g for g in eq.box.glyphs if g.text in ("1", "0")]
    assert bracket is not None
    assert len(nums) == 4
    num_center = (min(g.y for g in nums) + max(g.y for g in nums)) / 2
    # Bracket visual center (STIX 0.762 asc / 0.238 desc of its own size).
    bracket_center = bracket.y + ((0.238 - 0.762) / 2) * bracket.size_px
    # The brackets must hug the content, not float above it (the bug): centers
    # within a fraction of the bracket size, and the content sits inside the bracket.
    assert abs(bracket_center - num_center) < bracket.size_px * 0.3
    b_top = bracket.y - 0.762 * bracket.size_px
    b_bot = bracket.y + 0.238 * bracket.size_px
    for g in nums:
        assert g.y > b_top
        assert g.y < b_bot


def test_centers_within_the_content_width():
    """centers within the content width"""
    tree = layout(doc_with(mathml_block("e2", "<math><mi>e</mi></math>")))
    placed = placed_of(tree, "e2")
    # content box is 816 - 96*2 = 624; a tiny glyph centers well right of the margin.
    assert placed.x > 96 + 100
