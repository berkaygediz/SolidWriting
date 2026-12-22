# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table resizing must not jump the mounted editor's viewport."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of, send
from PySide6.QtCore import QEvent, QEventLoop, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from solidwriting.layout.geometry import caret_rect, hit_test_table_corner
from solidwriting.model.document import (
    TableBlock,
    TablePreferredWidth,
    TableRow,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.sample_doc import cell


def _mouse_event(
    event_type: QEvent.Type,
    x: float,
    y: float,
    button: Any = Qt.MouseButton.NoButton,
    buttons: Any = Qt.MouseButton.NoButton,
) -> QMouseEvent:
    point = QPointF(x, y)
    return QMouseEvent(
        event_type,
        point,
        point,
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )


def _table_document() -> tuple[Any, TableBlock, str]:
    body = doc_of(*(["before"] * 20 + ["after"] * 190))
    table = TableBlock(
        id="scroll-anchor-table",
        revision=0,
        rows=tuple(
            TableRow(cells=(cell(f"left {index}"), cell(f"right {index}")))
            for index in range(3)
        ),
        col_fractions=(0.5, 0.5),
        width_mode="fixed",
        preferred_width=TablePreferredWidth(type="px", value=624.0),
    )
    blocks = body.blocks
    doc = replace(body, blocks=blocks[:20] + (table,) + blocks[20:])
    return doc, table, blocks[18].id


def _viewport_point(editor: Any, page_index: int, x: float, y: float) -> QPointF:
    page = editor.view.surfaces[page_index]
    scene_point = page.mapToScene(QPointF(x, y))
    point = editor.view.mapFromScene(scene_point)
    return QPointF(point.x(), point.y())


def _placed_block(editor: Any, block_id: str) -> tuple[int, Any]:
    for page_index, page in enumerate(editor.tree.pages):
        for placed in page.blocks:
            if placed.block_id == block_id:
                return page_index, placed
    raise AssertionError(f"{block_id} was not laid out")


def _caret_viewport_point(editor: Any, block_id: str) -> tuple[float, float]:
    caret = caret_rect(editor.tree, DocPosition(block_id=block_id, offset=0))
    assert caret is not None, f"no caret geometry for {block_id}"
    point = editor.view.layer.caret_to_container(caret)
    assert point is not None, f"no scene point for {block_id}"
    viewport_point = editor.view.mapFromScene(QPointF(*point))
    return float(viewport_point.x()), float(viewport_point.y())


def test_mounted_table_corner_resize_keeps_scroll_offset(
    build: Any, qapp: Any
) -> None:
    """A page-count change during a real corner drag preserves the viewport."""
    doc, table, anchor_block_id = _table_document()
    editor = build(doc=doc)
    editor.window.resize(1200, 1000)
    editor.window.show()
    for _ in range(12):
        qapp.processEvents(QEventLoop.AllEvents, 20)

    pages_before = len(editor.tree.pages)
    assert pages_before > 1
    scrollbar = editor.view.verticalScrollBar()
    assert scrollbar.maximum() > 300
    scrollbar.setValue(300)
    qapp.processEvents(QEventLoop.AllEvents, 20)
    scroll_before = scrollbar.value()
    anchor_before = _caret_viewport_point(editor, anchor_block_id)
    assert 0 <= anchor_before[1] < editor.view.viewport().height()

    page_index, placed_block = _placed_block(editor, table.id)
    placed_table = placed_block.table
    assert placed_table is not None
    assert page_index == 0
    right = placed_table.x + sum(placed_table.col_widths)
    corner_x = right - 8.0
    corner_y = placed_table.y + placed_table.height - 8.0
    hit = hit_test_table_corner(editor.tree, page_index, corner_x, corner_y)
    assert hit is not None and hit.corner == "end"

    start = _viewport_point(editor, page_index, corner_x, corner_y)
    end = _viewport_point(
        editor,
        page_index,
        corner_x,
        editor.tree.pages[page_index].height_px - 8.0,
    )
    assert editor.view.viewport().rect().contains(start.toPoint())
    assert editor.view.viewport().rect().contains(end.toPoint())

    send(
        editor,
        _mouse_event(QEvent.Type.MouseMove, start.x(), start.y()),
    )
    send(
        editor,
        _mouse_event(
            QEvent.Type.MouseButtonPress,
            start.x(),
            start.y(),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        ),
    )
    send(
        editor,
        _mouse_event(
            QEvent.Type.MouseMove,
            end.x(),
            end.y(),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        ),
    )
    send(
        editor,
        _mouse_event(
            QEvent.Type.MouseButtonRelease,
            end.x(),
            end.y(),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        ),
    )
    for _ in range(12):
        qapp.processEvents(QEventLoop.AllEvents, 20)

    assert len(editor.tree.pages) > pages_before, "the resize must change the scene extent"
    assert scrollbar.value() == scroll_before
    anchor_after = _caret_viewport_point(editor, anchor_block_id)
    assert anchor_after == pytest.approx(anchor_before, abs=1.0)


def test_far_table_resize_does_not_reveal_old_caret(build: Any, qapp: Any) -> None:
    """A table drag on a later page must not chase a caret left on page one."""
    doc, table, _ = _table_document()
    blocks = tuple(block for block in doc.blocks if block.id != table.id)
    doc = replace(doc, blocks=blocks[:170] + (table,) + blocks[170:])
    editor = build(doc=doc)
    editor.window.resize(1200, 1000)
    editor.window.show()
    for _ in range(12):
        qapp.processEvents(QEventLoop.AllEvents, 20)
    pos = DocPosition(block_id=blocks[0].id, offset=0)
    editor.set_selection(DocSelection(anchor=pos, focus=pos))
    page_index, placed = _placed_block(editor, table.id)
    assert page_index > 1
    table_rect = placed.table
    assert table_rect is not None
    x = table_rect.x + sum(table_rect.col_widths) - 8
    y = table_rect.y + table_rect.height - 8
    assert hit_test_table_corner(editor.tree, page_index, x, y) is not None
    bar = editor.view.verticalScrollBar()
    _, page_top, _, _ = editor.view.layer.page_geometry(page_index)
    bar.setValue(round(page_top + y - 350))
    qapp.processEvents(QEventLoop.AllEvents, 20)
    start = _viewport_point(editor, page_index, x, y)
    end = QPointF(start.x(), start.y() + 100)
    assert editor.view.viewport().rect().contains(start.toPoint())
    assert editor.view.viewport().rect().contains(end.toPoint())
    before = bar.value()
    send(editor, _mouse_event(QEvent.Type.MouseMove, start.x(), start.y()))
    send(editor, _mouse_event(QEvent.Type.MouseButtonPress, start.x(), start.y(),
                              Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
    send(editor, _mouse_event(QEvent.Type.MouseMove, end.x(), end.y(),
                              Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
    send(editor, _mouse_event(QEvent.Type.MouseButtonRelease, end.x(), end.y(),
                              Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))
    for _ in range(12):
        qapp.processEvents(QEventLoop.AllEvents, 20)
    assert abs(bar.value() - before) < 100
    _, resized = _placed_block(editor, table.id)
    assert resized.table is not None
    assert resized.table.height != pytest.approx(table_rect.height)
