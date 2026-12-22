# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Progressive layout keeps interaction geometry and the installed document consistent."""

from __future__ import annotations

import time
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import char_key, doc_of, place_caret
from PySide6.QtCore import QEvent, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from solidwriting.layout.geometry import caret_rect
from solidwriting.model.position import DocPosition


def _ready_editor(build: Any, qapp: Any) -> Any:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]))
    editor.window.resize(1200, 900)
    editor.window.show()
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete
    editor._cancel_progressive_pass()
    return editor


@pytest.mark.parametrize("async_reflow", [False, True])
def test_qt_progressive_partial_click_uses_painted_tree(
    build: Any, qapp: Any, monkeypatch: Any, async_reflow: bool
) -> None:
    editor = _ready_editor(build, qapp)
    full = editor.tree
    editor.tree = replace(full, pages=full.pages[:1])
    editor.view.layer.set_tree(editor.tree)
    editor._layout_complete = False
    editor._tree_partial = True
    editor._async_reflow = async_reflow
    editor._cache_tree_installed = False
    editor._pass_doc = editor.runtime.doc
    editor._layout_pass = iter([None])
    editor._last_partial_tree = 0
    with monkeypatch.context() as patch:
        patch.setattr(editor, "engine", SimpleNamespace(
            load_progress=None, pending_tree=full, last_sections=None
        ))
        patch.setattr(editor, "_rearm_progressive_step", lambda: None)
        editor._progressive_step_impl()
    editor._cancel_progressive_pass()
    caret = caret_rect(full, DocPosition("p450", 3))
    assert caret is not None
    editor.view.layer.ensure_visible(caret)
    qapp.processEvents()
    point = editor.view.layer.caret_to_container(caret)
    assert point is not None
    viewport_point = QPointF(editor.view.mapFromScene(QPointF(point[0] + 4, point[1] + 4)))
    assert editor.view.viewport().rect().contains(viewport_point.toPoint())
    for event_type, button, buttons in (
        (QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton),
        (QEvent.Type.MouseButtonRelease, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton),
    ):
        QApplication.sendEvent(editor.view.viewport(), QMouseEvent(
            event_type, viewport_point, viewport_point, button, buttons,
            Qt.KeyboardModifier.NoModifier,
        ))
    assert editor.runtime.selection.focus.block_id == "p450"


@pytest.mark.parametrize("zoom", [0.5, 1.0, 2.0])
def test_qt_progressive_zoom_frontier_uses_view_pixels(
    build: Any, qapp: Any, zoom: float
) -> None:
    editor = _ready_editor(build, qapp)
    editor._layout_complete = False
    editor.view.layer.set_zoom(zoom)
    qapp.processEvents()
    bar = editor.view.verticalScrollBar()
    bar.blockSignals(True)
    bar.setValue(bar.maximum() * 3 // 4)
    bar.blockSignals(False)
    before = bar.value()
    anchor = editor.view.layer.first_page_after(editor.view.mapToScene(0, 0).y())
    assert before > 0
    editor._hold_scroll_at_frontier()
    assert bar.value() == before
    assert editor.view.layer.first_page_after(editor.view.mapToScene(0, 0).y()) == anchor


@pytest.mark.parametrize("zoom", [0.5, 1.0, 2.0])
def test_qt_progressive_zoom_parks_at_materialized_frontier(
    build: Any, qapp: Any, zoom: float
) -> None:
    editor = _ready_editor(build, qapp)
    editor._layout_complete = False
    editor.view.layer.set_zoom(zoom)
    editor.view.layer.set_page_estimate(len(editor.tree.pages) * 2)
    qapp.processEvents()
    bar = editor.view.verticalScrollBar()
    bar.setValue(bar.maximum())
    frontier = editor.view.viewportTransform().map(
        QPointF(0, editor.view.layer.covered_bottom())
    ).y()
    assert abs(frontier - editor.view.viewport().height()) <= 1.5


def test_qt_queued_tree_install_does_not_overwrite_new_edit(build: Any, qapp: Any) -> None:
    editor = _ready_editor(build, qapp)
    full = editor.tree
    editor._layout_complete = False
    editor._async_reflow = False
    editor._install_chain_pending = True
    place_caret(editor, "p0", 0)
    editor._pending_final_tree = full
    QTimer.singleShot(0, editor._install_progressive_tree)
    QApplication.sendEvent(editor.view.viewport(), char_key("X"))
    assert editor.runtime.doc.blocks[0].runs[0].text.startswith("X")
    qapp.processEvents()
    assert editor._layout_complete is False
    assert editor._async_reflow
    assert editor._pending_final_tree is None
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete
    assert editor.tree is editor.view.layer._tree
    assert editor.runtime.doc.blocks[0].runs[0].text.startswith("X")
    expected = editor.engine.layout(editor.runtime.doc)
    assert editor.tree.pages == expected.pages
