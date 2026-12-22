# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for w:caps / w:smallCaps layout transforms.

Case transforms are baked into the runs the engine
measures and paints - letters render UPPERCASED (caps) and the originally-
lowercase letters render smaller (smallCaps), while the model offsets stay 1:1
so the caret/measurement land on the transformed glyphs. The deterministic
canvas stub measures width = len x 1/2 size, so a reduced-size fragment is
both narrower and carries a smaller font_size_px."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import InlineFragment, PlacedBlock
from solidwriting.layout.prepare_cache import SMALL_CAPS_SCALE
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

# --- builders --------------------------------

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


def para(runs: Sequence[tuple[str, dict[str, object]]]) -> Paragraph:
    return Paragraph(
        id="p1",
        revision=0,
        runs=tuple(
            Run(text=text, style=replace(CHAR, **style))  # type: ignore[arg-type]
            for text, style in runs
        ),
        style=replace(PARA),
    )


def frags_of(p: Paragraph) -> tuple[InlineFragment, ...]:
    doc: Document = Document(section=SECTION, blocks=(p,))
    tree = create_layout_engine().layout(doc)
    pb: PlacedBlock | None = None
    for pg in tree.pages:
        for b in pg.blocks:
            if b.block_id == p.id:
                pb = b
    assert pb is not None, f"paragraph {p.id!r} is not placed"
    return tuple(f for line in pb.lines for f in line.fragments)


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


# ---------------------------------------------------------------------------


def test_caps_uppercases_the_painted_glyphs_while_preserving_model_offsets():
    """
    "caps uppercases the painted glyphs while preserving model offsets"
    """
    frags = frags_of(para((("Hello", {"caps": True}),)))
    assert len(frags) == 1
    f = frags[0]
    assert f.text == "HELLO"  # painters draw the uppercased glyphs
    assert f.style.font_size_px == 16  # caps does NOT shrink anything
    assert f.style.caps is None  # flag baked away on the display run
    # Offset-transparent: the model run "Hello" is 5 UTF-16 units, so the
    # fragment still spans offsets 0..5 (caret/measurement stay aligned).
    assert f.start_offset == 0

    assert f.end_offset == 5


def test_small_caps_uppercases_all_letters_and_shrinks_the_originally_lowercase_ones():
    """
    "smallCaps uppercases all letters and shrinks the originally-lowercase ones"
    """
    frags = frags_of(para((("Ab", {"small_caps": True}),)))
    # "A" (already upper) keeps full size; "b" (lowercase) is uppercased + reduced.
    full = next((f for f in frags if f.text == "A"), None)
    small = next((f for f in frags if f.text == "B"), None)
    assert full is not None
    assert small is not None
    assert full.style.font_size_px == 16
    assert small.style.font_size_px == close(16 * SMALL_CAPS_SCALE, 2)
    # Narrower because measured at the reduced size (stub: width = len x 1/2 size).
    assert small.width < full.width
    # Offsets remain 1:1 with the model "Ab": "A" -> 0..1, "B" -> 1..2.
    assert full.start_offset == 0
    assert full.end_offset == 1
    assert small.start_offset == 1
    assert small.end_offset == 2
    assert small.style.small_caps is None


def test_keeps_a_combining_mark_attached_to_its_reduced_small_caps_base_glyph():
    """
    "keeps a combining mark attached to its reduced small-caps base glyph"
    """
    # Decomposed base+mark built from char codes (source stays ASCII): "a" + the
    # combining diaeresis U+0308, then "b". All reduce into ONE fragment; the mark
    # must ride with its uppercased base ("A" + U+0308 + "B"), never split off into
    # a separate full-size fragment (which would mis-shape the accent).
    mark = "\u0308"
    text = "a" + mark + "b"
    expected = text.upper()  # "A" + U+0308 + "B"
    frags = frags_of(para(((text, {"small_caps": True}),)))
    reduced = next((fr for fr in frags if fr.text == expected), None)
    assert reduced is not None
    assert reduced.style.font_size_px == close(16 * SMALL_CAPS_SCALE, 2)
    assert reduced.start_offset == 0
    # UTF-16: a, U+0308, b -> 3 UTF-16 units preserved.
    assert reduced.end_offset == 3


def test_leaves_runs_without_case_flags_untouched():
    """
    "leaves runs without case flags untouched"
    """
    frags = frags_of(para((("Plain", {}),)))
    assert len(frags) == 1
    assert frags[0].text == "Plain"
