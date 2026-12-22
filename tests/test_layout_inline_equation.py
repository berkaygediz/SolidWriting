# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for inline equations.

Inline equations: a single-U+FFFC run carrying CharStyle.equation lays out as a
fragment with a math box (growing the line), reserves EXACTLY the box width
(regression #16), and survives a .docx round-trip."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest
from unified_libs.math.layout.equation_layout import equation_box
from unified_libs.math.mathml import parse_mathml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.layout.clones import MATH_FONT_FAMILY, char_style_to_font
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import InlineFragment, LayoutTree
from solidwriting.layout.metrics import (
    MeasureContext,
    TextMetrics,
    _injected_ctx,
    deterministic_context,
    font_metrics,
    measure_text_width,
    set_measure_context,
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

# --- builders ------------------------

CHAR: CharStyle = CharStyle(
    font_family="Times New Roman",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=8,
    indent_first_line_px=0,
    indent_left_px=0,
)
FRAC = "<math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>"
SUB = "<math><msub><mi>y</mi><mn>0</mn></msub></math>"
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def inline_run(xml: str) -> Run:
    return Run(
        text="￼",
        style=replace(CHAR, equation=replace(parse_mathml(xml), display=False)),
    )


def doc_with_inline() -> Document:
    para = Paragraph(
        id="p1",
        revision=0,
        style=PARA,
        runs=(
            Run(text="x = ", style=CHAR),
            inline_run(FRAC),
            Run(text=" done", style=CHAR),
        ),
    )
    return Document(section=SECTION, blocks=(para,))


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def single_line_height(paragraph: Paragraph) -> float:
    tree = layout(Document(section=SECTION, blocks=(paragraph,)))
    return tree.pages[0].blocks[0].lines[0].height


def all_fragments(tree: LayoutTree) -> list[InlineFragment]:
    return [f for pg in tree.pages for b in pg.blocks for ln in b.lines for f in ln.fragments]


def close(expected: float, digits: int = 5) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """seam (Python: re-pin the deterministic shim and restore the prior context)."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


class _RealSentinelContext:
    """Deterministic widths with a one-em U+FFFC, as a real font measures it."""

    def __init__(self) -> None:
        self._inner: MeasureContext = deterministic_context()

    @property
    def font(self) -> str:
        return self._inner.font

    @font.setter
    def font(self, value: str) -> None:
        self._inner.font = value

    def measure_text(self, text: str) -> TextMetrics:
        # The shim gives every UTF-16 unit 0.5em; two units make the sentinel 1em.
        return self._inner.measure_text("xx" if text == "\ufffc" else text)


# ---------------------------------------------------------------------------


def test_an_over_wide_inline_equation_scales_down_to_the_text_column():
    """An over wide inline equation scales down to the text column."""
    wide_eq = replace(parse_mathml(f"<math><mn>{'1' * 100}</mn></math>"), display=False)
    natural = equation_box(wide_eq, MATH_FONT_FAMILY, CHAR.font_size_px)
    prefix_w = measure_text_width("x = ", char_style_to_font(CHAR))
    content_w = 816 - 96 - 96  # SECTION page width minus its margins
    assert natural.width + prefix_w > content_w, "guard: the formula is over-wide"
    para = Paragraph(
        id="pw",
        revision=0,
        style=PARA,
        runs=(
            Run(text="x = ", style=CHAR),
            Run(text="\uFFFC", style=replace(CHAR, equation=wide_eq)),
        ),
    )
    tree = layout(Document(section=SECTION, blocks=(para,)))
    eq_frag = next(
        (f for f in all_fragments(tree) if f.equation is not None), None
    )
    assert eq_frag is not None and eq_frag.equation is not None
    # The atomic formula starts its own line (inline preparation never splits it) and is
    # scaled to fill the column exactly - no tail reaches the margin.
    assert eq_frag.x == close(0.0)
    assert eq_frag.width == close(content_w)
    assert eq_frag.width <= content_w + 1e-6
    assert eq_frag.equation.width == close(eq_frag.width)
    # Uniform scale: every glyph shrinks by exactly the box's own factor.
    factor = eq_frag.equation.width / natural.width
    assert factor < 1.0
    assert eq_frag.equation.glyphs[0].size_px == close(natural.glyphs[0].size_px * factor)
    assert eq_frag.equation.glyphs[-1].x == close(natural.glyphs[-1].x * factor)


def test_lays_out_as_a_fragment_carrying_a_typeset_math_box():
    """lays out as a fragment carrying a typeset math box"""
    tree = layout(doc_with_inline())
    frags = all_fragments(tree)
    eq_frag = next((f for f in frags if f.equation is not None), None)
    assert eq_frag is not None
    assert eq_frag.equation is not None
    assert len(eq_frag.equation.glyphs) > 0  # "1" and "2"
    assert len(eq_frag.equation.rules) >= 1  # fraction bar
    assert eq_frag.width > 0
    # The line grew taller than a plain 16px text line to fit the stacked fraction.
    line = tree.pages[0].blocks[0].lines[0]
    assert line.height > 16


def test_small_inline_math_subscript_stays_inside_the_text_line_height():
    """A subscript below the text ascent adds no descent to the line either."""
    plain = Paragraph(
        id="plain",
        revision=0,
        style=PARA,
        runs=(Run(text="x = y done", style=CHAR),),
    )
    small = Paragraph(
        id="small",
        revision=0,
        style=PARA,
        runs=(
            Run(text="x = ", style=CHAR),
            inline_run(SUB),
            Run(text=" done", style=CHAR),
        ),
    )
    box = equation_box(
        replace(parse_mathml(SUB), display=False),
        MATH_FONT_FAMILY,
        CHAR.font_size_px,
    )
    metrics = font_metrics(char_style_to_font(CHAR))
    assert box.ascent <= metrics.ascent
    assert box.descent > metrics.descent

    assert single_line_height(small) == close(single_line_height(plain))


def test_tall_inline_math_still_expands_the_text_line_height():
    """Math that rises above the text ascent still adds its full descent."""
    plain = Paragraph(
        id="plain",
        revision=0,
        style=PARA,
        runs=(Run(text="x = y done", style=CHAR),),
    )
    tall = Paragraph(
        id="tall",
        revision=0,
        style=PARA,
        runs=(
            Run(text="x = ", style=CHAR),
            inline_run(FRAC),
            Run(text=" done", style=CHAR),
        ),
    )
    box = equation_box(
        replace(parse_mathml(FRAC), display=False),
        MATH_FONT_FAMILY,
        CHAR.font_size_px,
    )
    metrics = font_metrics(char_style_to_font(CHAR))
    assert box.ascent > metrics.ascent

    assert single_line_height(tall) > single_line_height(plain)


def test_vector_accent_rides_the_base_ink_top_not_the_font_ascent() -> None:
    """A combining vector accent sits on the base glyph's ink, not its em box."""
    accent = replace(
        parse_mathml('<math><mover accent="true"><mi>MT</mi><mo>\u20d7</mo></mover></math>'),
        display=False,
    )
    box = equation_box(accent, MATH_FONT_FAMILY, CHAR.font_size_px)
    metrics = font_metrics(char_style_to_font(CHAR))
    assert metrics.ascent < box.ascent < 17.0
    arrow = next(g for g in box.glyphs if g.text == "\u20d7")
    assert arrow.y == pytest.approx(-6.6827, abs=1e-3)


def test_reserves_exactly_the_math_box_width_not_the_u_fffc_sentinel_width_16():
    """reserves exactly the math box width, not the U+FFFC sentinel width"""
    # The U+FFFC placeholder glyph measures ~1em wide, but a simple fraction is
    # narrower. The reserved/occupied fragment width must equal equation_box(...).width
    # EXACTLY - the old additive `max(0, box.width - sentinelW)` over-reserved to the
    # sentinel width whenever the box was narrower, wrapping early and hit-testing wide.
    # Install a context that measures the sentinel like a real font so this case is
    # reproducible without a platform font engine.
    set_measure_context(_RealSentinelContext())
    box = equation_box(
        replace(parse_mathml(FRAC), display=False), MATH_FONT_FAMILY, CHAR.font_size_px,
        compact_fraction=True,
    )
    sentinel_w = measure_text_width("￼", char_style_to_font(CHAR))

    tree = layout(doc_with_inline())
    frags = all_fragments(tree)
    eq_frag = next((f for f in frags if f.equation is not None), None)
    assert eq_frag is not None
    assert eq_frag.equation is not None
    # The carried box matches the reserved width - paint and hit-test agree.
    assert eq_frag.width == close(box.width)
    assert eq_frag.equation.width == close(eq_frag.width)

    # Guard that the regression is reproducible: the box really is narrower than
    # the one-em sentinel, so the old additive reservation would have used the
    # sentinel width and failed the exact-width assertions above.
    assert box.width < sentinel_w


def test_round_trips_through_docx_as_inline_m_o_math():
    """round-trips through .docx as inline m:oMath"""
    bytes_ = run_export(doc_with_inline(), "docx").bytes
    _ = bytes_.decode("utf-8", errors="replace")
    back = run_import(bytes_).doc
    p = next(b for b in back.blocks if isinstance(b, Paragraph))
    eq_run = next((r for r in p.runs if r.style.equation is not None), None)
    assert eq_run is not None
    equation = eq_run.style.equation
    assert equation is not None
    # The parsed root holds a fraction node.
    assert any(n.type == "frac" for n in equation.root.children)
    # Surrounding text is preserved.
    assert "x = " in "".join(
        "[eq]" if r.style.equation else r.text for r in p.runs
    )
