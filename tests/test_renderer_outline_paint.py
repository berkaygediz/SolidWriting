# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Run outlines (``w:outline``) paint their glyph edges, not filled ink.

The outline branch in ``paint_block`` swaps the whole-run fill for the
PaintSurface's ``stroke_text`` (Qt canvas paints the outline of each glyph
through a ``QTextCharFormat``, the PDF host emits reportlab stroke render
mode). Runs without ``CharStyle.outline`` keep the historical filled path.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from solidwriting.layout.engine import create_layout_engine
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
from solidwriting.ui.record_ctx import RecordingPaintSurface
from solidwriting.ui.renderer import PaintInputs, paint_page


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


def _paragraph(name: str, outline: bool | None) -> Paragraph:
    return Paragraph(
        id=name,
        revision=0,
        runs=(
            Run(
                text=name,
                style=CharStyle(
                    font_family="Georgia, serif",
                    font_size_px=14,
                    bold=False,
                    italic=False,
                    underline=False,
                    strikethrough=False,
                    color="#000000",
                    outline=outline,
                ),
            ),
        ),
        style=ParaStyle(
            align="left",
            line_height=1.2,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        ),
    )


def _doc() -> Document:
    section = SectionProps(
        page_width_px=400,
        page_height_px=500,
        margin_px=PageMargins(top=30, right=30, bottom=30, left=30),
    )
    return Document(
        section=section,
        blocks=(_paragraph("plain", None), _paragraph("outline", True)),
    )


def _ops():  # noqa: ANN202 - private test helper mirroring the suite's style
    tree = create_layout_engine().layout(_doc())
    assert tree.pages
    ctx = RecordingPaintSurface()
    paint_page(ctx, tree.pages[0], PaintInputs())
    return ctx.ops


def test_outline_run_paints_stroke_text() -> None:
    calls = [op for op in _ops() if op[0] == "call"]
    stroke_calls = [op for op in calls if op[1] == "stroke_text"]
    assert any(op[2] == "outline" for op in stroke_calls)
    assert not any(op[2] == "plain" for op in stroke_calls)


def test_plain_run_keeps_fill_text() -> None:
    calls = [op for op in _ops() if op[0] == "call"]
    fill_calls = [op for op in calls if op[1] == "fill_text"]
    assert any(op[2] == "plain" for op in fill_calls)
    assert not any(op[2] == "outline" for op in fill_calls)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "--no-header"]))
