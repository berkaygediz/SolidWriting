# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for right-clicking an unselected image or shape."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build

from solidwriting.input import PagePoint
from solidwriting.layout.geometry import object_rect
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageAnchor,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.format_context_menu import context_menu_entries

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
_ANCHOR = ImageAnchor(
    behind=False,
    offset_x_px=0.0,
    offset_y_px=0.0,
    rel_from_h="margin",
    rel_from_v="paragraph",
)


def _para(block_id: str, text: str) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=_CHAR),),
        style=_PARA,
    )


def _image(block_id: str) -> ImageBlock:
    return ImageBlock(
        id=block_id,
        revision=0,
        src="sw-image:x",
        width_px=120,
        height_px=80,
        align="left",
        anchor=_ANCHOR,
    )


def _shape(block_id: str) -> ShapeBlock:
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=100,
        height_px=60,
        align="left",
        anchor=_ANCHOR,
    )


def _document(*objects: Any) -> Document:
    return Document(
        section=_SECTION,
        blocks=(_para("p0", "hello world"), *objects),
    )


def _labels(entries: list[Any]) -> list[str]:
    return [label for entry in entries if (label := getattr(entry, "label", None))]


def _point_over(editor: Any, block_id: str) -> PagePoint:
    rect = object_rect(editor.tree, block_id)
    assert rect is not None, f"no laid-out rect for {block_id}"
    return PagePoint(
        page_index=rect.page_index,
        x=rect.x + rect.width / 2,
        y=rect.y + rect.height / 2,
        inside=True,
    )


def test_ui_context_menu_unselected_object_image(build: Any) -> None:
    editor = build(doc=_document(_image("im0")))
    editor.set_selection(
        DocSelection(DocPosition("p0", 0), DocPosition("p0", 0))
    )
    assert editor.selected_object_id() is None
    entries = context_menu_entries(editor, at=_point_over(editor, "im0"))
    assert "Wrap Text" in _labels(entries)
    assert editor.selected_object_id() == "im0"


def test_ui_context_menu_unselected_object_shape(build: Any) -> None:
    editor = build(doc=_document(_shape("shp0")))
    assert editor.selected_object_id() is None
    entries = context_menu_entries(editor, at=_point_over(editor, "shp0"))
    assert "Wrap Text" in _labels(entries)
    assert editor.selected_object_id() == "shp0"


def test_ui_context_menu_plain_text_has_no_object_rows(build: Any) -> None:
    editor = build(doc=_document(_image("im0")))
    point = PagePoint(page_index=0, x=200.0, y=300.0, inside=True)
    labels = _labels(context_menu_entries(editor, at=point))
    assert "Wrap Text" not in labels
