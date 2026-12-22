# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the shape-scoped a11y name/announce helpers."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from solidwriting.model.document import (
    CharStyle,
    Paragraph,
    ParaStyle,
    Run,
    ShapeBlock,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapePath,
    ShapePreset,
    ShapeTextBody,
)
from solidwriting.model.shape_announce import (
    describe_shape_moved,
    describe_shape_rotated,
    describe_shape_selected,
    shape_accessible_name,
    shape_geometry_label,
    shape_text,
)

CHAR = CharStyle(
    font_family="Arial",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)

PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(text: str) -> Paragraph:
    return Paragraph(
        id="p",
        revision=0,
        runs=(Run(text=text, style=CHAR),) if text else (),
        style=PARA,
    )


def shape(**patch: Any) -> ShapeBlock:
    base = ShapeBlock(
        id="s",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=180,
        height_px=120,
        align="left",
    )
    return replace(base, **patch) if patch else base


def with_preset(preset: ShapePreset) -> ShapeBlock:
    return shape(geometry=ShapeGeometry(preset=preset))


def with_text(text: str) -> ShapeBlock:
    return shape(text=ShapeTextBody(blocks=(para(text),)))


def grp(n: int) -> ShapeBlock:
    children = tuple(ShapeGroupChild(x_px=0, y_px=0, shape=shape()) for _ in range(n))
    return shape(
        group=ShapeGroup(
            children=children,
            child_offset_x_px=0,
            child_offset_y_px=0,
            child_extent_x_px=100,
            child_extent_y_px=100,
        )
    )




def test_maps_presets_to_friendly_names() -> None:
    """
    "maps presets to friendly names"
    """
    assert shape_geometry_label(with_preset("rect")) == "Rectangle"
    assert shape_geometry_label(with_preset("roundRect")) == "Rounded rectangle"
    assert shape_geometry_label(with_preset("rightArrow")) == "Right arrow"
    assert shape_geometry_label(with_preset("line")) == "Line"


def test_reports_a_group_by_its_member_count_singular_plural() -> None:
    """
    "reports a group by its member count (singular/plural)"
    """
    assert shape_geometry_label(grp(1)) == "Group of 1 shape"
    assert shape_geometry_label(grp(3)) == "Group of 3 shapes"


def test_calls_a_freeform_custom_geometry_a_generic_shape() -> None:
    """
    "calls a freeform custom geometry a generic Shape"
    """
    custom = shape(
        geometry=ShapeGeometry(preset="rect", custom=ShapePath(segments=()))
    )
    assert shape_geometry_label(custom) == "Shape"




def test_is_empty_for_a_text_less_shape() -> None:
    """
    "is empty for a text-less shape"
    """
    assert shape_text(shape()) == ""


def test_flattens_paragraphs_and_collapses_whitespace() -> None:
    """
    "flattens paragraphs and collapses whitespace"
    """
    s = shape(text=ShapeTextBody(blocks=(para("Hello"), para("  world  "))))
    assert shape_text(s) == "Hello world"


def test_treats_a_whitespace_only_body_as_empty() -> None:
    """
    "treats a whitespace-only body as empty"
    """
    assert shape_text(shape(text=ShapeTextBody(blocks=(para("   "),)))) == ""




def test_is_just_the_label_with_no_text() -> None:
    """
    "is just the label with no text"
    """
    assert shape_accessible_name(shape()) == "Rectangle"


def test_appends_the_text_when_present() -> None:
    """
    "appends the text when present"
    """
    assert shape_accessible_name(with_text("Title")) == "Rectangle: Title"


def test_truncates_a_long_text_body() -> None:
    """
    "truncates a long text body"
    """
    long = "a" * 200
    name = shape_accessible_name(with_text(long))
    assert name.startswith("Rectangle: ")
    assert name.endswith("…")
    assert len(name) < len(long)




def test_announces_selection_with_the_accessible_name() -> None:
    """
    "announces selection with the accessible name"
    """
    assert describe_shape_selected(with_text("Note")) == "Rectangle: Note, selected"


def test_announces_a_move_with_rounded_offsets() -> None:
    """
    "announces a move with rounded offsets"
    """
    assert describe_shape_moved(shape(), 120.4, 79.6) == "Rectangle moved to 120, 80 pixels"


def test_announces_a_rotation_and_rotation_removal_at_0() -> None:
    """
    "announces a rotation, and rotation removal at 0"
    """
    assert describe_shape_rotated(shape(), 45) == "Rectangle rotated to 45 degrees"
    assert describe_shape_rotated(shape(), 0) == "Rectangle, rotation removed"
