# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Japanese/Chinese ruby (``w:ruby``) paints visually: annotations + base text.

The island Run carries no glyph text (text stays ""); layout reserves the
advance of the base text and the paint path draws the annotation (rt) above
the base line with the annotation size from ``w:hps`` (half-points) or half
the base size. Base + annotation advances are independent of UTF-16 offsets,
which are unaffected.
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

_RUBY = (
    "<w:ruby>"
    '<w:rubyPr><w:rubyAlign w:val="center"/><w:hps w:val="10"/></w:rubyPr>'
    "<w:rubyBase><w:r><w:t>日</w:t></w:r></w:rubyBase>"
    "<w:rt><w:r><w:t>にち</w:t></w:r></w:rt>"
    "</w:ruby>"
)


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


def _ruby_paragraph() -> Paragraph:
    base_style = CharStyle(
        font_family="Georgia, serif",
        font_size_px=14,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
        ruby_xml=_RUBY,
    )
    plain = CharStyle(
        font_family="Georgia, serif",
        font_size_px=14,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    return Paragraph(
        id="ruby",
        revision=0,
        runs=(
            Run(text="before ", style=plain),
            Run(text="", style=base_style),
            Run(text=" after", style=plain),
        ),
        style=ParaStyle(
            align="left",
            line_height=1.0,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        ),
    )


def _plain_paragraph() -> Paragraph:
    plain = CharStyle(
        font_family="Georgia, serif",
        font_size_px=14,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    return Paragraph(
        id="plain",
        revision=0,
        runs=(Run(text="before  after", style=plain),),
        style=ParaStyle(
            align="left",
            line_height=1.0,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        ),
    )


def _doc(para: Paragraph) -> Document:
    section = SectionProps(
        page_width_px=400,
        page_height_px=500,
        margin_px=PageMargins(top=30, right=30, bottom=30, left=30),
    )
    return Document(section=section, blocks=(para,))


def _ops() -> list[list]:
    tree = create_layout_engine().layout(_doc(_ruby_paragraph()))
    assert tree.pages
    ctx = RecordingPaintSurface()
    paint_page(ctx, tree.pages[0], PaintInputs())
    return ctx.ops


def test_ruby_paints_annotation_and_base_text() -> None:
    calls = [op for op in _ops() if op[0] == "call"]
    fills = {op[2]: op for op in calls if op[1] == "fill_text"}
    assert "にち" in fills  # annotation drawn
    assert "日" in fills  # base text drawn through the whole-run seam
    assert fills["にち"][4] < fills["日"][4]  # annotation sits above the base line


def test_ruby_annotation_uses_the_hps_font_size() -> None:
    fonts = [op[2] for op in _ops() if op[0] == "set" and op[1] == "font"]
    # w:hps w:val="10" -> 10 half-points = 6.6667px annotation (base 14px).
    assert any("6.6667px" in f for f in fonts)


def test_ruby_line_grows_above_the_base_line() -> None:
    ruby_tree = create_layout_engine().layout(_doc(_ruby_paragraph()))
    plain_tree = create_layout_engine().layout(_doc(_plain_paragraph()))
    ruby_line = ruby_tree.pages[0].blocks[0].lines[0]
    plain_line = plain_tree.pages[0].blocks[0].lines[0]
    assert ruby_line.height > plain_line.height
    assert ruby_line.ascent > plain_line.ascent


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "--no-header"]))
