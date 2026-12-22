# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Keyboard paste keeps the resulting caret in the visible viewport."""

from __future__ import annotations

import time
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import clipboard_guard, doc_of, place_caret
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest


def test_real_ctrl_v_paste_at_end_reveals_caret(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(900)]), ribbon=False)
    editor.window.resize(1200, 900)
    editor.window.show()
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete
    place_caret(editor, "p899", len("paragraph 899"))
    rect = editor._seam_caret_rect(editor.runtime.selection.focus)
    assert rect is not None
    editor._seam_ensure_visible(rect)
    editor.view.setFocus()
    qapp.processEvents()
    with clipboard_guard() as clipboard:
        clipboard.setText("\n".join(f"inserted {i}" for i in range(800)))
        QTest.keyClick(editor.view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert editor._async_reflow
        while not editor._layout_complete and time.monotonic() < deadline:
            qapp.processEvents()
        assert editor._layout_complete
        assert "inserted 799" in str(editor.runtime.doc.blocks[-1])
        rect = editor._seam_caret_rect(editor.runtime.selection.focus)
        assert rect is not None
        point = editor.view.layer.caret_to_container(rect)
        assert point is not None
        viewport_point = editor.view.mapFromScene(QPointF(*point))
        assert editor.view.viewport().rect().contains(viewport_point), (
            viewport_point,
            editor.view.viewport().rect(),
            editor.view.verticalScrollBar().value(),
        )


def test_real_ctrl_v_preserves_user_scroll_during_reflow(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(900)]), ribbon=False)
    editor.window.resize(1200, 900)
    editor.window.show()
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete
    place_caret(editor, "p899", len("paragraph 899"))
    rect = editor._seam_caret_rect(editor.runtime.selection.focus)
    assert rect is not None
    editor._seam_ensure_visible(rect)
    editor.view.setFocus()
    qapp.processEvents()
    with clipboard_guard() as clipboard:
        clipboard.setText("\n".join(f"inserted {i}" for i in range(800)))
        QTest.keyClick(editor.view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert editor._async_reflow
        bar = editor.view.verticalScrollBar()
        bar.setValue(0)
        while not editor._layout_complete and time.monotonic() < deadline:
            qapp.processEvents()
        assert editor._layout_complete
        assert bar.value() == 0
        assert editor.view.layer.first_page_after(editor.view.mapToScene(0, 0).y()) == 0


def test_qt_ctrl_v_middle_reveals_inserted_end(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(900)]), ribbon=False)
    editor.window.resize(1200, 900)
    editor.window.show()
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete
    place_caret(editor, "p450", 3)
    rect = editor._seam_caret_rect(editor.runtime.selection.focus)
    assert rect is not None
    editor._seam_ensure_visible(rect)
    editor.view.setFocus()
    qapp.processEvents()
    with clipboard_guard() as clipboard:
        clipboard.setText("\n".join(f"middle paste {i}" for i in range(800)))
        QTest.keyClick(editor.view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert editor._async_reflow
        while not editor._layout_complete and time.monotonic() < deadline:
            qapp.processEvents()
        assert editor._layout_complete
        assert any("middle paste 799" in str(block) for block in editor.runtime.doc.blocks)
        assert editor.runtime.doc.blocks[-1].id == "p899"
        rect = editor._seam_caret_rect(editor.runtime.selection.focus)
        assert rect is not None
        point = editor.view.layer.caret_to_container(rect)
        assert point is not None
        assert editor.view.viewport().rect().contains(
            editor.view.mapFromScene(QPointF(*point))
        )


def test_qt_ctrl_v_distant_caret_preserves_visible_page(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(900)]), ribbon=False)
    editor.window.resize(1200, 900)
    editor.window.show()
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete
    place_caret(editor, "p0", 0)
    bar = editor.view.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    before = bar.value()
    anchor = editor.view.layer.first_page_after(editor.view.mapToScene(0, 0).y())
    assert before > 0 and anchor is not None and anchor > 0
    editor.view.setFocus()
    with clipboard_guard() as clipboard:
        clipboard.setText("\n".join(f"distant paste {i}" for i in range(800)))
        QTest.keyClick(editor.view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert editor._async_reflow
        while not editor._layout_complete and time.monotonic() < deadline:
            qapp.processEvents()
        assert editor._layout_complete
        assert bar.value() == before
        assert editor.view.layer.first_page_after(editor.view.mapToScene(0, 0).y()) == anchor


def test_qt_ctrl_v_changed_selection_cancels_deferred_reveal(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(900)]), ribbon=False)
    editor.window.resize(1200, 900)
    editor.window.show()
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete
    place_caret(editor, "p899", len("paragraph 899"))
    rect = editor._seam_caret_rect(editor.runtime.selection.focus)
    assert rect is not None
    editor._seam_ensure_visible(rect)
    editor.view.setFocus()
    qapp.processEvents()
    with clipboard_guard() as clipboard:
        clipboard.setText("\n".join(f"selection paste {i}" for i in range(800)))
        QTest.keyClick(editor.view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert editor._async_reflow
        assert editor._paste_reveal is not None
        place_caret(editor, "p0", 0)
        assert editor._paste_reveal is None
        bar = editor.view.verticalScrollBar()
        before = bar.value()
        while not editor._layout_complete and time.monotonic() < deadline:
            qapp.processEvents()
        assert editor._layout_complete
        assert bar.value() == before
        assert editor.runtime.selection.focus.block_id == "p0"
