# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for rotated shape text.

No Qt, no I/O (no font is read - the shape paints no text)."""

from __future__ import annotations

from solidwriting.formats.pdf.paint_block import PaintCtx, paint_block
from solidwriting.layout.layout_tree import PlacedBlock, PlacedShape, ShapeText


class _RecordingDoc:

    def __init__(self) -> None:
        self.ops: list[str] = []
        self.rotations: list[tuple[object, object]] = []

    def __getattr__(self, name: str) -> object:
        if name.startswith("__"):
            raise AttributeError(name)

        def record(*args: object, **kwargs: object) -> _RecordingDoc:
            self.ops.append(name)
            if name == "rotate":
                origin = kwargs.get("origin", args[1] if len(args) > 1 else None)
                self.rotations.append((args[0] if args else None, origin))
            return self

        return record


def rotated_text_shape() -> PlacedBlock:
    body = PlacedBlock(block_id="t0", x=0, y=0, first_line_index=0, lines=())
    return PlacedBlock(
        block_id="sh0",
        x=100,
        y=200,
        first_line_index=0,
        lines=(),
        shape=PlacedShape(
            preset="rect",
            width=160,
            height=80,
            rotation=30,
            text=ShapeText(blocks=(body,), offset_x=6, offset_y=6),
        ),
    )


def test_rotates_geometry_and_text_body_by_the_same_angle_about_the_box_centre() -> None:
    """
    "rotates both the geometry and the text body by the same angle about the box centre"
    """
    doc = _RecordingDoc()
    ctx = PaintCtx(
        doc=doc,  
        font=lambda family, bold, italic: "Arimo-Regular.ttf",
        image=lambda src: b"",
        warn=lambda code, detail=None: None,
    )

    paint_block(ctx, rotated_text_shape())

    # Two rotations: one for the fill/stroke geometry, one for the text body - both
    # 30° about the box centre (100 + 160/2, 200 + 80/2).
    assert len(doc.rotations) == 2
    for angle, origin in doc.rotations:
        assert angle == 30
        assert origin == (180, 240)
    # The text clip never leaks: every save is matched by a restore.
    assert doc.ops.count("save") == doc.ops.count("restore")
