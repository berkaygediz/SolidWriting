# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for shape ribbon actions and outline controls."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from PySide6.QtWidgets import QAbstractButton, QComboBox, QWidget

from solidwriting.model.ops import locate_shape
from solidwriting.ui.ribbon_tab_insert import SHAPE_DASHES, SHAPE_STROKE_WIDTHS


def _shapes(editor: Any) -> list[str]:
    doc = editor.runtime.doc
    return [
        block.id
        for block in doc.blocks
        if locate_shape(doc, block.id) is not None
    ]


def _insert_shape(editor: Any, item_id: str, name: str) -> str:
    from solidwriting.model.ops import locate_shape as locate

    before = set(_shapes(editor))
    editor._ribbon_ctl._insert_shape(item_id, name)  # noqa: SLF001
    fresh = [shape_id for shape_id in _shapes(editor) if shape_id not in before]
    assert len(fresh) == 1, f"expected one fresh shape, got {fresh}"
    assert locate(editor.runtime.doc, fresh[0]) is not None
    return fresh[0]


def _open_outline_popover(editor: Any) -> Any:
    anchor = QWidget()
    anchor.resize(24, 24)
    editor._ribbon_ctl.shape_outline_popover(anchor)  # noqa: SLF001
    pop = editor._ribbon_ctl.active_pop  # noqa: SLF001
    assert pop is not None
    return pop


def _combo_boxes(pop: Any) -> tuple[QComboBox, QComboBox]:
    combos = pop.findChildren(QComboBox)
    width_combo = next(
        combo
        for combo in combos
        if isinstance(combo.itemData(0), (int, float))
    )
    dash_combo = next(combo for combo in combos if combo is not width_combo)
    return width_combo, dash_combo


def test_ui_shape_text_ribbon_action(build: Any) -> None:
    editor = build()
    shape_id = _insert_shape(editor, "rect", "Rectangle")
    editor._ribbon_ctl._add_or_edit_shape_text()  # noqa: SLF001
    assert editor._active_shape_text == shape_id  # noqa: SLF001
    shape = locate_shape(editor.runtime.doc, shape_id)
    assert shape is not None
    assert shape.block.text is not None
    paragraph_id = shape.block.text.blocks[0].id
    assert editor.runtime.selection is not None
    assert editor.runtime.selection.focus.block_id == paragraph_id


def test_ui_shape_insert_with_object_selected(build: Any) -> None:
    editor = build()
    first_shape = _insert_shape(editor, "rect", "Rectangle")
    assert editor.runtime.selection is None
    editor._ribbon_ctl._insert_shape("ellipse", "Ellipse")  # noqa: SLF001
    shape_ids = _shapes(editor)
    assert len(shape_ids) == 2
    assert first_shape in shape_ids
    assert all(locate_shape(editor.runtime.doc, item) is not None for item in shape_ids)
    assert editor._ribbon_ctl.selected_object() in shape_ids  # noqa: SLF001


def test_ui_shape_outline_width_dash_roundtrip(build: Any) -> None:
    editor = build()
    shape_id = _insert_shape(editor, "rect", "Rectangle")
    pop = _open_outline_popover(editor)
    width_combo, dash_combo = _combo_boxes(pop)
    target_width = 3.0 if 3.0 in SHAPE_STROKE_WIDTHS else SHAPE_STROKE_WIDTHS[-1]
    width_index = next(
        index
        for index in range(width_combo.count())
        if abs(float(width_combo.itemData(index)) - target_width) < 1e-6
    )
    width_combo.setCurrentIndex(width_index)
    dash_value, _dash_name = next(
        (dash, name) for dash, name in SHAPE_DASHES if dash != "solid"
    )
    dash_index = next(
        index
        for index in range(dash_combo.count())
        if dash_combo.itemData(index) == dash_value
    )
    dash_combo.setCurrentIndex(dash_index)
    swatches = pop.findChild(QWidget, "sw-swatches")
    assert swatches is not None
    chip = next(
        button
        for button in swatches.findChildren(QAbstractButton)
        if button.accessibleName().lower() == "#c00000"
    )
    chip.click()
    shape = locate_shape(editor.runtime.doc, shape_id)
    assert shape is not None
    stroke = shape.block.stroke
    assert stroke.color == "#c00000"
    assert stroke.width_pt == target_width
    assert stroke.dash == dash_value
