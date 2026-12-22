# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Check rendering invariants on a representative shape fixture."""

from __future__ import annotations

from typing import Any

import pytest
from qt_fixture import load_fixture_tree

from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.ui.record_ctx import RecordingPaintSurface
from solidwriting.ui.renderer import PaintInputs, paint_page


class _Bitmap:
    """A complete bitmap with a fixed natural size for the image seam."""

    complete = True
    natural_width = 200.0
    natural_height = 120.0


@pytest.fixture(autouse=True)
def deterministic_measure():
    """Use deterministic layout measurements and restore the previous context."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


def _paint_fixture(*, with_images: bool = False) -> list[list[list[Any]]]:
    tree = load_fixture_tree("11_shape_image")
    inputs = PaintInputs(
        scale=1.0,
        image_resolver=(lambda src: _Bitmap()) if with_images else None,
    )
    pages = []
    for page in tree.pages:
        canvas = RecordingPaintSurface()
        paint_page(canvas, page, inputs)
        pages.append(canvas.ops)
    return pages



def test_shape_fixture_paint_operations_are_balanced() -> None:
    """The fixture paints its page, text and shapes with balanced canvas state."""
    pages = _paint_fixture()
    assert pages == _paint_fixture()
    assert len(pages) == 1
    operations = pages[0]
    assert operations[:3] == [
        ["call", "set_transform", 1.0, 0, 0, 1.0, 0, 0],
        ["set", "fill_style", "#fff"],
        ["call", "fill_rect", 0, 0, 816.0, 1056.0],
    ]
    calls = [op for op in operations if op[0] == "call"]
    assert any(op[1] == "fill_text" and op[2].strip() for op in calls)
    assert any(op[1] == "ellipse" for op in calls)
    assert any(op[1] == "clip" for op in calls)
    assert not any(op[1] == "draw_image" for op in calls)
    depth = 0
    for op in calls:
        if op[1] == "save":
            depth += 1
        elif op[1] == "restore":
            depth -= 1
            assert depth >= 0
    assert depth == 0


def test_resolved_images_are_drawn_at_the_block_box() -> None:
    """A complete bitmap is drawn instead of the placeholder rectangle."""
    pages = _paint_fixture(with_images=True)
    draws = [op for page in pages for op in page if op[0] == "call" and op[1] == "draw_image"]
    assert [(op[2], op[3], op[4], op[5], op[6]) for op in draws] == [
        ("<image>", 96.0, 208.0, 200.0, 120.0),
        ("<image>", 328.0, 460.0, 160.0, 120.0),
    ]
