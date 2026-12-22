# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for shape text box caret.

The caret must reach a drawing shape's text box body. The box's nested
paragraphs are laid out in the shape's LOCAL frame; a ShapeScope index shifts
them to absolute page coords so hitTest / caretRect work through the SAME
geometry queries - while the box stays INVISIBLE to unscoped body queries."""

from __future__ import annotations

from collections.abc import Iterator
from typing import NamedTuple

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import ShapeScope, caret_rect, hit_test
from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeTextBody,
)
from solidwriting.model.position import DocPosition

# --- builders -----------------------

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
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

_id = 0


def fresh() -> str:
    global _id
    out = f"t{_id}"
    _id += 1
    return out


def para(text: str) -> Paragraph:
    return Paragraph(id=fresh(), revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def box(paras: tuple[Paragraph, ...]) -> ShapeBlock:
    return ShapeBlock(
        id="shp",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=300,
        height_px=120,
        align="left",
        text=ShapeTextBody(blocks=paras),
    )


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


class Placed(NamedTuple):

    page: int
    pb: PlacedBlock


def placed_shape(tree: LayoutTree) -> Placed:
    for pg in tree.pages:
        for pb in pg.blocks:
            if pb.block_id == "shp" and pb.shape is not None and pb.shape.text is not None:
                return Placed(page=pg.index, pb=pb)
    raise RuntimeError("shape not placed with text")


def doc(blocks: tuple[Paragraph | ShapeBlock, ...]) -> Document:
    return Document(section=SECTION, blocks=blocks)  # type: ignore[arg-type]


def pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """
    Re-pin the measure seam to the deterministic shim for every test here and
    restore whatever context was installed (Python shares one process across
    test modules).
    """
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_hit_tests_a_point_inside_the_box_scoped_into_one_of_the_box_paragraphs():
    """
    "hit-tests a point inside the box (scoped) into one of the box paragraphs"
    """
    p0 = para("First line")
    p1 = para("Second line")
    tree = layout(doc((para("body"), box((p0, p1)))))
    placed = placed_shape(tree)
    t = placed.pb.shape.text  # type: ignore[union-attr]
    # A point inside the box, over the first text line.
    x = placed.pb.x + t.offset_x + 4
    y = placed.pb.y + t.offset_y + 4
    hit = hit_test(tree, placed.page, x, y, ShapeScope(shape="shp", page_index=placed.page))
    assert hit is not None
    assert hit.block_id in (p0.id, p1.id)


def test_caret_rect_scoped_lands_inside_the_box_unscoped_it_is_invisible():
    """
    "caretRect (scoped) lands inside the box; unscoped it is invisible"
    """
    p0 = para("Boxed")
    tree = layout(doc((para("body"), box((p0,)))))
    placed = placed_shape(tree)
    scoped = caret_rect(
        tree, pos(p0.id, 0), ShapeScope(shape="shp", page_index=placed.page)
    )
    assert scoped is not None
    # Caret sits within the shape's box, in absolute page coords.
    assert scoped.page_index == placed.page
    assert scoped.x >= placed.pb.x
    assert scoped.x <= placed.pb.x + placed.pb.shape.width  # type: ignore[union-attr]
    assert scoped.y >= placed.pb.y
    assert scoped.y <= placed.pb.y + placed.pb.shape.height  # type: ignore[union-attr]
    # The box paragraph is a CLOSED sub-flow: an UNSCOPED query can't see it.
    assert caret_rect(tree, pos(p0.id, 0)) is None


def test_places_a_caret_at_offset_0_of_an_empty_text_body_insert_text_box():
    """
    "places a caret at offset 0 of an empty text body (Insert Text Box)"
    """
    empty = para("")  # one empty paragraph, as the authoring gestures seed
    tree = layout(doc((para("body"), box((empty,)))))
    placed = placed_shape(tree)
    scoped = caret_rect(
        tree, pos(empty.id, 0), ShapeScope(shape="shp", page_index=placed.page)
    )
    assert scoped is not None
    assert scoped.page_index == placed.page
    assert scoped.x >= placed.pb.x
    assert scoped.y >= placed.pb.y
