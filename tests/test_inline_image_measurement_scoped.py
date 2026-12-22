# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Layout measurement and caret geometry for inline images."""

from collections.abc import Iterator
from dataclasses import replace

import pytest

import solidwriting.layout.metrics as metrics
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import caret_rect, hit_test
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    InlineImage,
    PageMargins,
    Paragraph,
    Run,
    SectionProps,
    TabStop,
)
from solidwriting.model.position import DocPosition


@pytest.fixture(autouse=True)
def deterministic_measurement() -> Iterator[None]:
    previous = metrics._injected_ctx
    metrics.set_measure_context(None)
    try:
        yield
    finally:
        metrics.set_measure_context(previous)


def _image(width: float, height: float, **style: object) -> Run:
    image = InlineImage(src="image", width_px=width, height_px=height)
    return Run(
        text="\ufffc",
        style=replace(DEFAULT_CHAR_STYLE, inline_image=image, **style),
    )


def _document(*runs: Run, width: float = 200, style=DEFAULT_PARA_STYLE) -> Document:
    paragraph = Paragraph(id="p", revision=0, style=style, runs=runs)
    section = SectionProps(
        page_width_px=width + 40,
        page_height_px=1000,
        margin_px=PageMargins(top=20, right=20, bottom=20, left=20),
    )
    return Document(section=section, blocks=(paragraph,))


def test_inline_image_measurement_width_height_and_caret() -> None:
    doc = _document(
        Run(text="A", style=DEFAULT_CHAR_STYLE),
        _image(3, 70, width_scale_pct=200),
        Run(text="B", style=DEFAULT_CHAR_STYLE),
    )
    tree = create_layout_engine().layout(doc)
    block = tree.pages[0].blocks[0]
    line = block.lines[0]
    image = next(f for f in line.fragments if f.style.inline_image is not None)
    assert image.width == pytest.approx(3)
    assert line.ascent >= 70
    before = caret_rect(tree, DocPosition("p", 1))
    after = caret_rect(tree, DocPosition("p", 2))
    assert before is not None and after is not None
    assert after.x - before.x == pytest.approx(3)
    y = block.y + line.y + line.height / 2
    assert hit_test(tree, 0, block.x + image.x + 0.3, y) == DocPosition("p", 1)
    assert hit_test(tree, 0, block.x + image.x + 2.7, y) == DocPosition("p", 2)


def test_inline_image_only_line_ignores_proportional_line_spacing() -> None:
    style = replace(DEFAULT_PARA_STYLE, line_height=1.5)
    doc = _document(_image(40, 70), style=style)
    line = create_layout_engine().layout(doc).pages[0].blocks[0].lines[0]
    assert line.height == pytest.approx(70)
    assert line.ascent == pytest.approx(70)


def test_inline_image_measurement_wraps_and_overflows_without_scaling() -> None:
    doc = _document(
        Run(text="A", style=DEFAULT_CHAR_STYLE),
        _image(150, 75),
        Run(text="B", style=DEFAULT_CHAR_STYLE),
        width=100,
    )
    block = create_layout_engine().layout(doc).pages[0].blocks[0]
    assert len(block.lines) == 3
    image_line = block.lines[1]
    image = image_line.fragments[0]
    assert image.text == "\ufffc"
    assert image.width == pytest.approx(150)
    assert image_line.ascent >= 75
    assert block.lines[2].fragments[0].text == "B"


def test_inline_image_measurement_wraps_atomically_when_it_fits_next_line() -> None:
    doc = _document(
        Run(text="AAAA", style=DEFAULT_CHAR_STYLE),
        _image(80, 45),
        width=100,
    )
    block = create_layout_engine().layout(doc).pages[0].blocks[0]
    assert len(block.lines) == 2
    assert block.lines[1].fragments[0].width == pytest.approx(80)
    assert block.lines[1].fragments[0].start_offset == 4
    assert block.lines[1].fragments[0].end_offset == 5


def test_inline_image_measurement_respects_exact_line_rule() -> None:
    style = replace(DEFAULT_PARA_STYLE, line_rule="exact", line_height_px=25)
    doc = _document(_image(40, 70), style=style)
    line = create_layout_engine().layout(doc).pages[0].blocks[0].lines[0]
    assert line.height == pytest.approx(25)
    assert line.fragments[0].width == pytest.approx(40)


def test_inline_image_measurement_hidden_has_no_fragment() -> None:
    visible = Run(text="AB", style=DEFAULT_CHAR_STYLE)
    doc = _document(
        Run(text="A", style=DEFAULT_CHAR_STYLE),
        _image(90, 100, hidden=True),
        Run(text="B", style=DEFAULT_CHAR_STYLE),
    )
    tree = create_layout_engine().layout(doc)
    reference = create_layout_engine().layout(_document(visible))
    line = tree.pages[0].blocks[0].lines[0]
    ref_line = reference.pages[0].blocks[0].lines[0]
    assert all(f.style.inline_image is None for f in line.fragments)
    assert line.height == pytest.approx(ref_line.height)


def test_inline_image_measurement_right_tab_uses_image_width() -> None:
    style = replace(
        DEFAULT_PARA_STYLE, tab_stops=(TabStop(pos_px=150, align="right"),)
    )
    doc = _document(Run(text="\t", style=DEFAULT_CHAR_STYLE), _image(40, 30), style=style)
    line = create_layout_engine().layout(doc).pages[0].blocks[0].lines[0]
    image = next(f for f in line.fragments if f.style.inline_image is not None)
    assert image.x == pytest.approx(110)
    assert image.width == pytest.approx(40)


def test_inline_image_measurement_incremental_matches_fresh_after_resize() -> None:
    doc = _document(
        Run(text="before ", style=DEFAULT_CHAR_STYLE),
        _image(30, 40),
        Run(text=" after", style=DEFAULT_CHAR_STYLE),
        width=100,
    )
    engine = create_layout_engine()
    engine.layout(doc)
    paragraph = doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    changed = replace(
        paragraph,
        revision=1,
        runs=(paragraph.runs[0], _image(120, 90), paragraph.runs[2]),
    )
    updated = replace(doc, blocks=(changed,))
    incremental = engine.layout(updated, dirty_block_ids=("p",), dirty_block_indices=(0,))
    assert incremental == create_layout_engine().layout(updated)
