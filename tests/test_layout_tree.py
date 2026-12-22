# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Structural smoke tests for solidwriting.layout.layout_tree."""

from __future__ import annotations

import dataclasses

import pytest
from unified_libs.math.layout import empty_box

from solidwriting.layout.layout_tree import (
    InlineFragment,
    LayoutTree,
    LineBox,
    LineLeader,
    Page,
    PlacedBlock,
    PlacedImage,
    TabArrow,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import PageMargins

STYLE = DEFAULT_CHAR_STYLE
MARGINS = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)


def _fragment(**kw: object) -> InlineFragment:
    """A minimal placed fragment."""
    return InlineFragment(
        block_id="p1",
        start_offset=0,
        end_offset=5,
        text="hello",
        style=STYLE,
        x=12.0,
        width=40.0,
        **kw,  # type: ignore[arg-type]
    )


def test_inline_fragment_round_trip_with_optional_fields():
    frag = _fragment(
        word_spacing_px=0.5,
        offset_map=(0, 1, 2),
        level=1,
        equation=empty_box(),
    )
    assert frag.block_id == "p1"
    assert (frag.start_offset, frag.end_offset) == (0, 5)
    assert frag.text == "hello"
    assert (frag.x, frag.width) == (12.0, 40.0)
    assert frag.word_spacing_px == 0.5
    assert frag.offset_map == (0, 1, 2)
    assert frag.level == 1
    assert frag.equation == empty_box()


def test_inline_fragment_optionals_default_to_none():
    frag = _fragment()
    assert frag.word_spacing_px is None
    assert frag.offset_map is None
    assert frag.level is None
    assert frag.equation is None


def test_records_are_frozen():
    frag = _fragment()
    line = LineBox(y=0.0, height=21.0, ascent=17.0, fragments=(frag,))
    with pytest.raises(dataclasses.FrozenInstanceError):
        frag.x = 1.0  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        line.fragments = ()  # type: ignore[misc]


def test_line_box_array_fields_are_tuples():
    frag = _fragment()
    leader = LineLeader(x1=10.0, x2=40.0, kind="dot", color="#000000", font_size_px=16.0)
    arrow = TabArrow(x1=10.0, x2=40.0)
    line = LineBox(
        y=0.0,
        height=21.0,
        ascent=17.0,
        fragments=(frag,),
        leaders=(leader,),
        tab_arrows=(arrow,),
    )
    assert isinstance(line.fragments, tuple)
    assert line.fragments == (frag,)
    assert line.leaders == (leader,)
    assert line.tab_arrows == (arrow,)

    plain = LineBox(y=21.0, height=21.0, ascent=17.0, fragments=())
    assert plain.empty_offset is None
    assert plain.leaders is None
    assert plain.tab_arrows is None
    assert plain.paragraph_end is None
    assert plain.line_break is None


def test_placed_block_and_page_round_trip():
    frag = _fragment()
    line = LineBox(y=0.0, height=21.0, ascent=17.0, fragments=(frag,))
    image = PlacedImage(src="sw-image:image-1", width=100.0, height=80.0)
    block = PlacedBlock(
        block_id="p1",
        x=96.0,
        y=96.0,
        first_line_index=0,
        lines=(line,),
        image=image,
    )
    assert block.lines == (line,)
    assert block.image == image
    assert block.marker is None
    assert block.toc is None
    assert block.table is None
    assert block.equation is None
    assert block.custom is None
    assert block.shape is None
    assert block.para_decor is None
    assert block.first_line_index == 0

    page = Page(
        index=0,
        number=1,
        blocks=(block,),
        width_px=816.0,
        height_px=1056.0,
        margin_px=MARGINS,
        content_top_px=96.0,
        content_bottom_px=960.0,
    )
    assert page.blocks == (block,)
    assert page.margin_px == MARGINS
    assert page.page_color_hex is None
    assert page.page_borders is None
    assert page.column_separators_x is None
    assert page.footnote_rule_y is None
    assert page.endnote_rule_y is None
    assert page.line_numbers is None
    assert page.header is None
    assert page.footer is None
    assert page.header_source is None
    assert page.footer_source is None


def test_layout_tree_round_trip():
    frag = _fragment()
    line = LineBox(y=0.0, height=21.0, ascent=17.0, fragments=(frag,))
    block = PlacedBlock(block_id="p1", x=96.0, y=96.0, first_line_index=0, lines=(line,))
    page = Page(
        index=0,
        number=1,
        blocks=(block,),
        width_px=816.0,
        height_px=1056.0,
        margin_px=MARGINS,
        content_top_px=96.0,
        content_bottom_px=960.0,
    )
    tree = LayoutTree(
        pages=(page,),
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=MARGINS,
    )
    assert isinstance(tree.pages, tuple)
    assert tree.pages == (page,)
    assert tree.pages[0].blocks == (block,)
    assert tree.pages[0].blocks[0].lines[0].fragments == (frag,)
    assert (tree.page_width_px, tree.page_height_px) == (816.0, 1056.0)
    assert tree.margin_px == MARGINS
