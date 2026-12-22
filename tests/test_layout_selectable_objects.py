# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for object enumeration.

The enumerator lists every object-selectable block (image / shape /
equation / custom) in page and reading order, the order the keyboard
Tab / F6 object-focus cycle steps through."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest
from unified_libs.math.mathml import parse_mathml

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import list_selectable_objects
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    EquationBlock,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
)

# --- builders --------------------

PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
CHAR: CharStyle = CharStyle(
    font_family="Arial",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def para(block_id: str, text: str) -> Paragraph:
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def image(block_id: str) -> ImageBlock:
    return ImageBlock(
        id=block_id, revision=0, src="sw-image:test", width_px=120, height_px=80, align="center"
    )


def shape(block_id: str) -> ShapeBlock:
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120,
        height_px=80,
        align="left",
    )


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """``installMeasureHost()`` seam (Python: re-pin the deterministic shim and
    restore whatever context was installed)."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_returns_image_shape_equation_ids_in_document_order_excluding_paragraphs():
    """returns image/shape/equation ids in document order, excluding paragraphs"""
    eq = EquationBlock(
        id="eq1",
        revision=0,
        align="center",
        equation=replace(parse_mathml("<math><mn>1</mn></math>"), display=True),
    )
    d = Document(
        section=SECTION,
        blocks=(para("p0", "before"), image("img1"), shape("shp1"), eq, para("p1", "after")),
    )
    tree = layout(d)
    assert list_selectable_objects(tree) == ["img1", "shp1", "eq1"]


def test_is_empty_for_a_document_with_no_objects():
    """is empty for a document with no objects"""
    d = Document(section=SECTION, blocks=(para("p0", "just text"),))
    assert list_selectable_objects(layout(d)) == []
