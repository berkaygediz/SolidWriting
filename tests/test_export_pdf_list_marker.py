# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for vector bullets.

No Qt, no I/O (no font is read: the vector paths never select one, and the
numbered marker's ``ctx.font`` is the suite's stub)."""

from __future__ import annotations

from solidwriting.formats.pdf.paint_block import PaintCtx, paint_block
from solidwriting.layout.layout_tree import BlockMarker, LineBox, PlacedBlock
from solidwriting.model.document import CharStyle

CHAR = CharStyle(
    font_family="Calibri, sans-serif",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)


class _RecordingDoc:

    def __init__(self) -> None:
        self.ops: list[str] = []

    def __getattr__(self, name: str) -> object:
        if name.startswith("__"):
            raise AttributeError(name)

        def record(*args: object, **kwargs: object) -> _RecordingDoc:
            self.ops.append(name)
            return self

        return record


def marker_block(text: str) -> PlacedBlock:
    return PlacedBlock(
        block_id="b",
        x=50,
        y=100,
        first_line_index=0,
        lines=(LineBox(y=0, height=20, ascent=16, fragments=()),),
        marker=BlockMarker(text=text, style=CHAR, x=40),
    )


def paint(text: str) -> list[str]:
    doc = _RecordingDoc()
    ctx = PaintCtx(
        doc=doc,  
        font=lambda family, bold, italic: "F",
        image=lambda src: None,
        warn=lambda code, detail=None: None,
    )
    paint_block(ctx, marker_block(text))
    return doc.ops


def test_draws_a_filled_circle_not_glyph_text() -> None:
    """
    "draws • as a filled circle, not glyph text"
    """
    ops = paint("•")
    assert "circle" in ops
    assert "fill" in ops
    assert "text" not in ops


def test_draws_u25e6_missing_from_the_font_subset_as_a_stroked_ring_not_tofu() -> None:
    """
    "draws ◦ (U+25E6, missing from the font subset) as a stroked ring, not tofu"
    """
    ops = paint("◦")
    assert "circle" in ops
    assert "stroke" in ops
    assert "text" not in ops


def test_draws_u25aa_missing_from_the_font_subset_as_a_filled_square_not_tofu() -> None:
    """
    "draws ▪ (U+25AA, missing from the font subset) as a filled square, not tofu"
    """
    ops = paint("▪")
    assert "rect" in ops
    assert "fill" in ops
    assert "text" not in ops


def test_still_paints_a_numbered_marker_as_glyph_text_no_vector_shape() -> None:
    """
    "still paints a numbered marker as glyph text (no vector shape)"
    """
    ops = paint("1.")
    assert "text" in ops
    assert "circle" not in ops
