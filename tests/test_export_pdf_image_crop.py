# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for clip must never leak."""

from __future__ import annotations

from solidwriting.formats.pdf.paint_block import PaintCtx, paint_block
from solidwriting.layout.layout_tree import PlacedBlock, PlacedImage
from solidwriting.model.document import ImageCrop


class _RecordingDoc:

    def __init__(self) -> None:
        self.ops: list[str] = []

    def image(self, *args: object, **kwargs: object) -> None:
        self.ops.append("image")
        raise RuntimeError("image-format-unsupported")

    def __getattr__(self, name: str) -> object:
        if name.startswith("__"):
            raise AttributeError(name)

        def record(*args: object, **kwargs: object) -> _RecordingDoc:
            self.ops.append(name)
            return self

        return record


class _Warn:

    def __init__(self) -> None:
        self.code: str | None = None

    def __call__(self, code: str, detail: str | None = None) -> None:
        self.code = code


def cropped_image_block() -> PlacedBlock:
    return PlacedBlock(
        block_id="img0",
        x=100,
        y=100,
        first_line_index=0,
        lines=(),
        image=PlacedImage(
            src="data:image/svg+xml,<svg/>",
            width=150,
            height=110,
            crop=ImageCrop(left=0.25, top=0.2, right=0.25, bottom=0.2),
        ),
    )


def test_restores_the_clip_balanced_and_warns_when_a_cropped_image_fails_to_decode() -> None:
    """
    "restores the clip (balanced save/restore) and warns when a cropped image fails to decode"
    """
    doc = _RecordingDoc()
    warn = _Warn()
    ctx = PaintCtx(
        doc=doc,  
        font=lambda family, bold, italic: "Arimo-Regular.ttf",
        image=lambda src: bytes([1, 2, 3, 4]),  # not a valid PNG/JPEG → draw_image raises
        warn=warn,
    )

    paint_block(ctx, cropped_image_block())  # no exception is raised

    # The failed decode was reported…
    assert warn.code == "image-format-unsupported"
    # …the image draw was attempted…
    assert "image" in doc.ops
    # …and every save was matched by a restore (the clip did NOT leak).
    assert doc.ops.count("save") == doc.ops.count("restore")
    # The restore happens AFTER the throwing image draw (finally), before the placeholder.
    assert doc.ops.index("restore") > doc.ops.index("image")
    # A placeholder box is still drawn (rect + fill) after the clip is restored.
    assert "fill" in doc.ops
