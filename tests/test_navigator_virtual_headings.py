# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Large outlines retain navigation and hierarchy without a widget per row."""

from typing import Any

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QListView, QWidget
from test_editor_panes import build as build
from test_editor_panes import doc_of, outline_doc, para

from solidwriting.ui import editor_panes


def test_virtual_outline_preserves_navigation_and_collapse(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(editor_panes, "_VIRTUAL_HEADINGS_THRESHOLD", 2)
    editor = build(doc=outline_doc())
    editor.window.resize(1400, 900)
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    qapp.processEvents()
    view = nav._panels["headings"].findChild(QListView, "virtualHeadings")
    assert view is not None and view.isVisible()
    model = view.model()
    assert model.rowCount() == 5
    assert len(nav._panels["headings"].findChildren(QWidget)) < 30

    chapter = model.index(1, 0)
    rect = view.visualRect(chapter)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(22, rect.center().y()))
    qapp.processEvents()
    assert model.rowCount() == 3
    assert "p1" in nav._collapsed
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(22, rect.center().y()))
    qapp.processEvents()
    assert model.rowCount() == 5

    section = model.index(2, 0)
    QTest.mouseClick(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualRect(section).center()
    )
    qapp.processEvents()
    assert editor.runtime.selection.focus.block_id == "p3"
    view.setCurrentIndex(model.index(1, 0))
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Left)
    assert model.rowCount() == 3
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert model.rowCount() == 5
    view.setCurrentIndex(model.index(0, 0))
    QTest.keyClick(view, Qt.Key.Key_Left)
    assert view.isVisible() and model.rowCount() == 1
    assert view.hasFocus()
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert model.rowCount() == 5


def test_virtual_outline_filter_and_small_transition(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(editor_panes, "_VIRTUAL_HEADINGS_THRESHOLD", 2)
    editor = build(doc=outline_doc())
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    qapp.processEvents()
    view = nav._panels["headings"].findChild(QListView, "virtualHeadings")
    assert view is not None and view.isVisible()
    nav.filter_input.setText("Section")
    qapp.processEvents()
    assert view.isVisible()
    assert [row.id for row in nav._heading_model.rows] == ["p3", "p4"]
    monkeypatch.setattr(editor_panes, "_VIRTUAL_HEADINGS_THRESHOLD", 10)
    nav.filter_input.setText("Chapter")
    qapp.processEvents()
    assert not view.isVisible()
    assert list(nav._row_widgets) == ["p1", "p5"]
    monkeypatch.setattr(editor_panes, "_VIRTUAL_HEADINGS_THRESHOLD", 2)
    nav.filter_input.clear()
    qapp.processEvents()
    assert view.isVisible() and view.model().rowCount() == 5


def test_virtual_outline_large_list_reveals_last_heading(
    build: Any, qapp: Any
) -> None:
    doc = doc_of(*(para(f"heading{i}", f"Heading {i}", "Heading 1") for i in range(300)))
    editor = build(doc=doc)
    editor.window.resize(1400, 900)
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    qapp.processEvents()
    view = nav._panels["headings"].findChild(QListView, "virtualHeadings")
    assert view is not None and view.isVisible()
    model = view.model()
    assert model.rowCount() == 300
    assert len(nav._panels["headings"].findChildren(QWidget)) < 30
    last = model.index(299, 0)
    view.scrollTo(last)
    qapp.processEvents()
    view.setCurrentIndex(last)
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Return)
    qapp.processEvents()
    assert editor.runtime.selection.focus.block_id == "heading299"
