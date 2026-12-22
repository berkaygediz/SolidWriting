# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Installing a complete layout must not collapse a distant viewport."""

from dataclasses import replace
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import char_key, doc_of
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from solidwriting.layout.geometry import caret_rect
from solidwriting.model.position import DocPosition, DocSelection


def test_pending_reflow_survives_stale_install_finisher(build: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor._cancel_progressive_pass()
    editor._layout_complete = False
    editor._async_reflow = True
    editor._pass_start_pending = True
    editor._finish_progressive_refreshes()
    assert not editor._layout_complete
    assert editor._pass_start_pending


def test_progressive_install_preserves_estimated_far_scroll(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents()
    full = editor.tree
    assert len(full.pages) > 5
    prefix = replace(full, pages=full.pages[:1])
    editor.view.layer.set_tree(prefix)
    editor.view.layer.set_page_estimate(len(full.pages))
    qapp.processEvents()
    bar = editor.view.verticalScrollBar()
    bar.blockSignals(True)
    bar.setValue(bar.maximum() // 2)
    bar.blockSignals(False)
    before = bar.value()
    assert before > 2000
    editor._pending_final_tree = full
    editor._async_reflow = False
    editor._scroll_intent = None
    editor._install_progressive_tree()
    assert bar.value() == before


def test_async_install_does_not_reveal_distant_old_caret(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents()
    full = editor.tree
    assert len(full.pages) > 5
    pos = DocPosition("p0", 0)
    editor.set_selection(DocSelection(anchor=pos, focus=pos))
    bar = editor.view.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    before = bar.value()
    assert before > 2000
    editor._pending_final_tree = full
    editor._async_reflow = True
    editor._scroll_intent = None
    editor._install_progressive_tree()
    assert bar.value() == before


def test_cold_edit_keeps_visible_far_page(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor.window.resize(1200, 900)
    editor.window.show()
    for _ in range(20):
        qapp.processEvents()
    editor._cancel_progressive_pass()
    editor.tree = editor.engine.layout(editor.runtime.doc)
    editor.view.layer.set_tree(editor.tree)
    caret = caret_rect(editor.tree, DocPosition("p450", 3))
    assert caret is not None
    editor.view.layer.ensure_visible(caret)
    qapp.processEvents()
    scene_point = editor.view.layer.caret_to_container(caret)
    assert scene_point is not None
    point = QPointF(editor.view.mapFromScene(QPointF(scene_point[0] + 4, scene_point[1] + 4)))
    for event_type, button, buttons in (
        (QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
        (QEvent.Type.MouseButtonRelease, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton),
    ):
        QApplication.sendEvent(editor.view.viewport(), QMouseEvent(
            event_type, point, point, button, buttons, Qt.KeyboardModifier.NoModifier
        ))
    assert editor.runtime.selection.focus.block_id == "p450"
    editor._layout_complete = False
    editor._cache_tree_installed = False
    editor._async_reflow = False
    editor._install_chain_pending = False
    before = editor.view.verticalScrollBar().value()
    QApplication.sendEvent(editor.view.viewport(), char_key("X"))
    assert abs(editor.view.verticalScrollBar().value() - before) < 100
