# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Display math paints in the automatic text ink, like OOXML.

A display equation block carries no run colour, so the painter supplies one.
OOXML draws such math in the paragraph's automatic ink (black); the editor's
default ink is a softer grey, which would be visible against the rest of the
text.
"""

from __future__ import annotations

from unified_libs.math.layout.math_box import MathBox, PlacedGlyph

from solidwriting.formats.pdf.paint_block import PaintCtx, paint_block
from solidwriting.layout.layout_tree import PlacedBlock, PlacedEquation


class _RecordingDoc:

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    def __getattr__(self, name: str) -> object:
        if name.startswith("__"):
            raise AttributeError(name)

        def record(*args: object, **kwargs: object) -> _RecordingDoc:
            self.calls.append((name, args))
            return self

        return record


def _equation_block() -> PlacedBlock:
    box = MathBox(
        width=12.0,
        ascent=10.0,
        descent=4.0,
        glyphs=(
            PlacedGlyph(
                x=0.0, y=0.0, text="\U0001d465", size_px=13.333, italic=True, bold=False
            ),
        ),
        rules=(),
        italic_correction=0.0,
    )
    return PlacedBlock(
        block_id="eq",
        x=40.0,
        y=100.0,
        first_line_index=0,
        lines=(),
        equation=PlacedEquation(box=box, width=12.0, height=14.0, baseline=10.0),
    )


def _paint() -> _RecordingDoc:
    doc = _RecordingDoc()
    ctx = PaintCtx(
        doc=doc,
        font=lambda family, bold, italic: "F",
        image=lambda src: None,
        warn=lambda code, detail=None: None,
    )
    paint_block(ctx, _equation_block())
    return doc


def test_display_math_paints_in_black_not_the_editor_ink() -> None:
    """
    "paints a display equation with the black text ink, not the editor grey"
    """
    doc = _paint()
    colours = [args[0] for name, args in doc.calls if name == "fill_color"]
    assert colours == ["#000000"]
