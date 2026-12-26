# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML-derived checks for adjacent paragraph border boxes."""

from dataclasses import replace

import pytest
from test_engine import PageMargins, doc_of, layout, must_placed, para

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.paint_style import para_decor_box
from solidwriting.model.document import CellBorder, ParaBorders


def _bordered_pair(*, right_indent: float = 0):
    edge = CellBorder(color="#000000", width_px=1, space_px=1)
    borders = ParaBorders(top=edge, bottom=edge, left=edge, right=edge)
    first = para("first", {"borders": borders})
    second = para("second", {"borders": borders, "indent_right_px": right_indent})
    return first, second


def _bottomless_group_fixture():
    edge = CellBorder(color="#000000", width_px=0.5, space_px=1.33)
    borders = ParaBorders(top=edge, right=edge, left=edge)
    style = {
        "space_before_px": 4.0,
        "space_after_px": 4.0,
        "borders": borders,
        "shading": "#e6e6e6",
    }
    fillers = tuple(para(f"filler {index}") for index in range(6))
    group = tuple(para(f"group paragraph {index}", style) for index in range(3))
    document = doc_of(
        *fillers,
        *group,
        page_height_px=200.0,
        margin_px=PageMargins(top=0, right=0, bottom=0, left=0),
    )
    return document, fillers, group


def _shaded_horizontal_keep_group_fixture():
    edge = CellBorder(color="#000000", width_px=0.67, space_px=4.0)
    borders = ParaBorders(top=edge, bottom=edge)
    style = {
        "space_before_px": 0.0,
        "space_after_px": 0.0,
        "indent_left_px": 28.8,
        "indent_right_px": 28.8,
        "borders": borders,
        "shading": "#d9d9d9",
        "keep_lines_together": True,
    }
    group = tuple(
        para(
            f"code line {index}",
            style,
            {"font_family": "Courier New", "font_size_px": 12.0},
        )
        for index in range(3)
    )
    return group


def test_word_border_group_matching_paragraphs_share_spacing() -> None:
    first, second = _bordered_pair()
    tree = layout(doc_of(first, second))
    first_box = must_placed(tree, first.id).pb
    second_box = must_placed(tree, second.id).pb
    # OOXML joins matching boxes with no internal top/bottom padding when
    # there is no between border or paragraph spacing.
    assert second_box.y == pytest.approx(first_box.y + first_box.lines[0].height)


def test_word_border_group_matching_paragraphs_suppress_inner_edges() -> None:
    first, second = _bordered_pair()
    tree = layout(doc_of(first, second))
    first_decor = must_placed(tree, first.id).pb.para_decor
    second_decor = must_placed(tree, second.id).pb.para_decor
    assert first_decor is not None and first_decor.borders is not None
    assert second_decor is not None and second_decor.borders is not None
    assert first_decor.borders.bottom is None
    assert second_decor.borders.top is None


def test_word_border_group_different_right_indent_separates_boxes() -> None:
    first, second = _bordered_pair(right_indent=12)
    tree = layout(doc_of(first, second))
    first_box = must_placed(tree, first.id).pb
    second_box = must_placed(tree, second.id).pb
    assert second_box.y > first_box.y + first_box.lines[0].height
    assert first_box.para_decor is not None
    assert second_box.para_decor is not None
    assert first_box.para_decor.borders is not None
    assert second_box.para_decor.borders is not None
    assert first_box.para_decor.borders.bottom is not None
    assert second_box.para_decor.borders.top is not None


def test_word_border_group_warm_edit_insert_and_undo_match_fresh() -> None:
    first, second = _bordered_pair()
    third = replace(second, id="third")
    doc = doc_of(first, second, third)
    engine = create_layout_engine()
    original = engine.layout(doc)
    original_first = must_placed(original, first.id).pb
    changed = replace(
        third, revision=third.revision + 1,
        style=replace(third.style, indent_right_px=12),
    )
    inserted = para("unbordered")
    for edited in (
        replace(doc, blocks=(first, second, changed)),
        replace(doc, blocks=(first, inserted, second, third)),
        doc,
    ):
        warm = engine.layout(edited)
        fresh = layout(edited)
        for block in edited.blocks:
            actual = must_placed(warm, block.id).pb
            expected = must_placed(fresh, block.id).pb
            assert (actual.y, actual.para_decor) == (expected.y, expected.para_decor)
    assert must_placed(original, first.id).pb == original_first


def test_word_border_group_progressive_matches_fresh() -> None:
    first, second = _bordered_pair()
    doc = doc_of(first, second, replace(second, id="third"))
    tree = None
    for result in create_layout_engine().layout_progressive(doc, slice_s=1e-9):
        if result is not None:
            tree = result
    assert tree is not None
    fresh = layout(doc)
    for block in doc.blocks:
        actual = must_placed(tree, block.id).pb
        expected = must_placed(fresh, block.id).pb
        assert (actual.y, actual.para_decor) == (expected.y, expected.para_decor)


def test_word_border_group_paint_geometry_meets_without_gap() -> None:
    first, second = _bordered_pair()
    tree = layout(doc_of(first, second))
    a, b = (must_placed(tree, block.id).pb for block in (first, second))
    assert a.para_decor is not None and b.para_decor is not None
    a_box = para_decor_box(a.x, a.y, a.para_decor)
    b_box = para_decor_box(b.x, b.y, b.para_decor)
    assert a_box.y + a_box.height == pytest.approx(b_box.y)
    assert (a_box.x, a_box.width) == (b_box.x, b_box.width)


def test_centered_paragraph_border_reserves_half_its_width_outside_the_gap() -> None:
    edge = CellBorder(color="#000000", width_px=4.0, space_px=8.0)
    borders = ParaBorders(top=edge, bottom=edge, left=edge, right=edge)
    boxed = para("boxed", {"borders": borders})
    before = para("before")
    after = para("after")

    tree = layout(doc_of(before, boxed, after))
    before_pb = must_placed(tree, before.id).pb
    boxed_pb = must_placed(tree, boxed.id).pb
    after_pb = must_placed(tree, after.id).pb
    assert boxed_pb.para_decor is not None

    before_bottom = before_pb.y + sum(line.height for line in before_pb.lines)
    boxed_bottom = boxed_pb.y + sum(line.height for line in boxed_pb.lines)
    decor_box = para_decor_box(boxed_pb.x, boxed_pb.y, boxed_pb.para_decor)

    # The decoration-box edge sits one gap outside the text; the centred rule
    # adds only half its width beyond that edge.
    assert decor_box.y == pytest.approx(boxed_pb.y - edge.space_px)
    assert decor_box.y - edge.width_px / 2 == pytest.approx(before_bottom)
    assert boxed_pb.y - before_bottom == pytest.approx(edge.space_px + edge.width_px / 2)
    assert after_pb.y - boxed_bottom == pytest.approx(edge.space_px + edge.width_px / 2)


def test_word_border_group_forced_break_keeps_outer_edges() -> None:
    first, second = _bordered_pair()
    second = replace(second, style=replace(second.style, page_break_before=True))
    tree = layout(doc_of(first, second))
    assert len(tree.pages) == 2
    a, b = (must_placed(tree, block.id).pb.para_decor for block in (first, second))
    assert a is not None and a.borders is not None and a.borders.bottom is not None
    assert b is not None and b.borders is not None and b.borders.top is not None


def test_word_border_group_between_border_keeps_separate_fallback() -> None:
    first, second = _bordered_pair()
    assert first.style.borders is not None
    between = CellBorder(color="#ff0000", width_px=1, space_px=1)
    borders = replace(first.style.borders, between=between)
    first = replace(first, style=replace(first.style, borders=borders))
    second = replace(second, style=replace(second.style, borders=borders))
    tree = layout(doc_of(first, second))
    a, b = (must_placed(tree, block.id).pb.para_decor for block in (first, second))
    assert a is not None and a.borders is not None and a.borders.bottom is not None
    assert b is not None and b.borders is not None and b.borders.top is not None


def test_word_border_group_opposing_directions_keep_separate_boxes() -> None:
    first, second = _bordered_pair()
    first = replace(first, style=replace(first.style, indent_left_px=10))
    second = replace(
        second, style=replace(second.style, indent_left_px=10, direction="rtl")
    )
    tree = layout(doc_of(first, second))
    a, b = (must_placed(tree, block.id).pb.para_decor for block in (first, second))
    assert a is not None and a.borders is not None and a.borders.bottom is not None
    assert b is not None and b.borders is not None and b.borders.top is not None


def test_word_border_group_long_progressive_pages_match_fresh() -> None:
    first, second = _bordered_pair()
    blocks = (first,) + tuple(replace(second, id=f"border-{i}") for i in range(100))
    doc = doc_of(*blocks)
    tree = None
    for result in create_layout_engine().layout_progressive(doc, slice_s=1e-9):
        if result is not None:
            tree = result
    assert tree is not None
    fresh = layout(doc)
    assert len(tree.pages) == len(fresh.pages) > 1
    for block in blocks:
        actual = must_placed(tree, block.id).pb
        expected = must_placed(fresh, block.id).pb
        assert (actual.y, actual.para_decor) == (expected.y, expected.para_decor)


def test_bottomless_border_pair_uses_painted_pad_at_page_bottom() -> None:
    document, _, group = _bottomless_group_fixture()
    tree = layout(document)

    assert len(tree.pages) == 1
    placed = [must_placed(tree, block.id) for block in group]
    assert all(item.page == 0 for item in placed)
    # The first box starts half a stroke higher than the old full-width
    # reserve: gap 1.33 + half of the 0.5px rule.
    assert [item.pb.y for item in placed] == pytest.approx([125.58, 149.58, 173.58])

    first_decor = placed[0].pb.para_decor
    middle_decor = placed[1].pb.para_decor
    last_decor = placed[2].pb.para_decor
    assert first_decor is not None and first_decor.borders is not None
    assert middle_decor is not None and middle_decor.borders is not None
    assert last_decor is not None
    assert first_decor.borders.bottom is None
    assert middle_decor.borders.top is None
    assert middle_decor.borders.bottom is None
    assert middle_decor.top_pad == 0.0
    # The shared edges collapse, but OOXML paints the group shading across the
    # collapsed paragraph margin: each box reaches the next box's top edge.
    for upper, lower in zip(placed, placed[1:], strict=False):
        assert upper.pb.para_decor is not None
        upper_box = para_decor_box(upper.pb.x, upper.pb.y, upper.pb.para_decor)
        assert upper_box.y + upper_box.height == pytest.approx(lower.pb.y)

    last_box = para_decor_box(placed[2].pb.x, placed[2].pb.y, last_decor)
    assert last_box.y + last_box.height <= tree.pages[0].content_bottom_px


def test_standalone_bottomless_border_keeps_generic_reserve() -> None:
    document, _, group = _bottomless_group_fixture()
    standalone = group[0]
    following = para("following")
    tree = layout(doc_of(standalone, following))
    bordered = must_placed(tree, standalone.id).pb
    next_box = must_placed(tree, following.id).pb

    assert bordered.para_decor is not None
    assert bordered.para_decor.pad == pytest.approx(1.33)
    assert next_box.y == pytest.approx(
        bordered.y
        + sum(line.height for line in bordered.lines)
        + standalone.style.space_after_px
        + 4.0
    )


def test_bottomless_border_group_warm_edit_matches_fresh() -> None:
    document, fillers, group = _bottomless_group_fixture()
    engine = create_layout_engine()
    engine.layout(document)

    changed_filler = replace(
        fillers[-1],
        revision=fillers[-1].revision + 1,
        runs=(replace(fillers[-1].runs[0], text="filler X"),),
    )
    edited = replace(document, blocks=(*fillers[:-1], changed_filler, *group))
    warm = engine.layout(edited)
    fresh = layout(edited)

    assert len(warm.pages) == len(fresh.pages) == 1
    for block in edited.blocks:
        actual = must_placed(warm, block.id)
        expected = must_placed(fresh, block.id)
        assert actual.page == expected.page
        assert (actual.pb.y, actual.pb.para_decor) == (
            expected.pb.y,
            expected.pb.para_decor,
        )


def test_word_border_group_shaded_horizontal_keep_lines_together_shares_box() -> None:
    group = _shaded_horizontal_keep_group_fixture()
    tree = layout(doc_of(*group))
    placed = [must_placed(tree, block.id).pb for block in group]

    for previous, current in zip(placed, placed[1:], strict=False):
        assert current.y == pytest.approx(
            previous.y + sum(line.height for line in previous.lines)
        )

    first, middle, last = (block.para_decor for block in placed)
    assert first is not None and first.borders is not None
    assert middle is not None and middle.borders is not None
    assert last is not None and last.borders is not None
    assert first.borders.top is not None and first.borders.bottom is None
    assert middle.borders.top is None and middle.borders.bottom is None
    assert last.borders.top is None and last.borders.bottom is not None

    boxes = [
        para_decor_box(block.x, block.y, block.para_decor)
        for block in placed
        if block.para_decor is not None
    ]
    assert boxes[0].y + boxes[0].height == pytest.approx(boxes[1].y)
    assert boxes[1].y + boxes[1].height == pytest.approx(boxes[2].y)


def test_word_border_group_shaded_horizontal_warm_progressive_match_fresh() -> None:
    group = _shaded_horizontal_keep_group_fixture()
    before = para("before the code")
    document = doc_of(before, *group)
    engine = create_layout_engine()
    engine.layout(document)

    edited_before = replace(
        before,
        revision=before.revision + 1,
        runs=(replace(before.runs[0], text="updated before the code"),),
    )
    edited = replace(document, blocks=(edited_before, *group))
    warm = engine.layout(edited)
    progressive = None
    for result in create_layout_engine().layout_progressive(edited, slice_s=1e-9):
        if result is not None:
            progressive = result
    assert progressive is not None
    fresh = layout(edited)

    for block in edited.blocks:
        expected = must_placed(fresh, block.id)
        for actual_tree in (warm, progressive):
            actual = must_placed(actual_tree, block.id)
            assert actual.page == expected.page
            assert (actual.pb.y, actual.pb.para_decor) == (
                expected.pb.y,
                expected.pb.para_decor,
            )


def test_word_border_group_shaded_horizontal_page_break_keeps_outer_edges() -> None:
    first, second, _ = _shaded_horizontal_keep_group_fixture()
    second = replace(second, style=replace(second.style, page_break_before=True))
    tree = layout(doc_of(first, second))

    assert len(tree.pages) == 2
    first_decor = must_placed(tree, first.id).pb.para_decor
    second_decor = must_placed(tree, second.id).pb.para_decor
    assert first_decor is not None and first_decor.borders is not None
    assert second_decor is not None and second_decor.borders is not None
    assert first_decor.borders.bottom is not None
    assert second_decor.borders.top is not None
