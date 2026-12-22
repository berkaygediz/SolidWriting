# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pointer-driven image movement across a page boundary."""

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of, send
from PySide6.QtCore import QEventLoop
from test_object_host import (
    _client,
    _drop_image_anchor,
    _image_of,
    _insert_image,
    _move,
    _press,
    _release,
)

from solidwriting.editor.commands import anchor_image_at
from solidwriting.layout.geometry import object_rect


def test_pointer_image_drag_crosses_page_with_undo(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*(["word " * 80] * 60)))
    image_id = _insert_image(editor, "sw-image:pw", 200.0, 100.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    editor.runtime.dispatch(anchor_image_at(image_id, 120.0, 900.0))
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    editor.view.verticalScrollBar().setValue(650)
    qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)

    source = object_rect(editor.tree, image_id)
    assert source is not None and source.page_index == 0
    original_anchor = _image_of(editor, image_id).anchor
    start = _client(editor, image_id, 50, 50)
    target = editor.view.mapFromScene(editor.view.surfaces[1].mapToScene(170, 100))
    assert editor.view.viewport().rect().contains(start)
    assert editor.view.viewport().rect().contains(target)
    editor.select_object(None)
    assert send(editor, _press(start.x(), start.y()))
    assert editor.selected_object_id() == image_id
    send(editor, _move(target.x(), target.y()))
    editor.object_frame._flush_move_preview()
    assert _image_of(editor, image_id).anchor == original_anchor
    assert editor.object_frame_view._move_ghost.parentItem() is editor.view.surfaces[1]
    assert editor.object_frame_view._move_ghost.isVisible()
    send(editor, _release(target.x(), target.y()))
    landed = object_rect(editor.tree, image_id)
    assert landed is not None and landed.page_index == 1
    assert abs(landed.y - 50) <= 2

    editor.runtime.undo()
    restored = object_rect(editor.tree, image_id)
    assert restored is not None and restored.page_index == 0
    assert restored.y == source.y
