# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Large bookmark lists stay usable without thousands of row widgets."""

from dataclasses import replace
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QListView, QPushButton, QWidget

from solidwriting.model.document import BookmarkRange
from solidwriting.model.position import DocPosition
from solidwriting.ui import editor_panes


def _bookmark_doc() -> Any:
    doc = doc_of("first", "second")
    first = BookmarkRange(start=DocPosition("p0", 1), end=DocPosition("p0", 1))
    second = BookmarkRange(start=DocPosition("p1", 2), end=DocPosition("p1", 2))
    return replace(doc, bookmarks={"Alpha": second, "Beta": first, "_Hidden": first})


def test_virtual_marks_navigation_rename_and_delete(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(editor_panes, "_VIRTUAL_MARKS_THRESHOLD", 1)
    editor = build(doc=_bookmark_doc())
    editor.window.resize(1400, 900)
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    nav.set_nav("marks")
    qapp.processEvents()

    view = nav._panels["marks"].findChild(QListView, "virtualBookmarks")
    assert view is not None
    model = view.model()
    assert model.rowCount() == 2
    index = model.index(0, 0)
    assert model.data(index) == "Alpha"
    QTest.mouseClick(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualRect(index).center()
    )
    qapp.processEvents()
    assert editor.runtime.selection.focus == DocPosition("p1", 2)

    monkeypatch.setattr(editor_panes, "show_input_dialog", lambda opts: opts.on_submit("Renamed"))
    QTest.mouseClick(nav._bm_rename, Qt.MouseButton.LeftButton)
    qapp.processEvents()
    assert "Renamed" in editor.runtime.doc.bookmarks
    assert "Alpha" not in editor.runtime.doc.bookmarks

    model = view.model()
    renamed = next(i for i in range(model.rowCount()) if model.data(model.index(i, 0)) == "Renamed")
    view.setCurrentIndex(model.index(renamed, 0))
    QTest.mouseClick(nav._bm_delete, Qt.MouseButton.LeftButton)
    qapp.processEvents()
    assert "Renamed" not in editor.runtime.doc.bookmarks
    assert "Beta" in editor.runtime.doc.bookmarks


def test_virtual_marks_filters_and_bounded_widgets(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(editor_panes, "_VIRTUAL_MARKS_THRESHOLD", 1)
    doc = _bookmark_doc()
    first = doc.bookmarks["Beta"]
    many = {f"Mark{i:04d}": first for i in range(1200)}
    many["Mark1199"] = doc.bookmarks["Alpha"]
    many.update(doc.bookmarks)
    editor = build(doc=replace(doc, bookmarks=many))
    editor.window.resize(1400, 900)
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    nav.set_nav("marks")
    qapp.processEvents()
    view = nav._panels["marks"].findChild(QListView, "virtualBookmarks")
    assert view is not None
    assert view.model().rowCount() == 1202
    assert len(nav._panels["marks"].findChildren(QWidget)) < 40
    assert nav._bm_rename.accessibleName() == "Rename selected bookmark"
    assert nav._bm_delete.accessibleName() == "Delete selected bookmark"
    last = view.model().index(1201, 0)
    assert view.model().data(last) == "Mark1199"
    view.scrollTo(last)
    qapp.processEvents()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualRect(last).center())
    assert editor.runtime.selection.focus == DocPosition("p1", 2)
    nav.bm_hidden.setChecked(True)
    assert view.model().rowCount() == 1203
    nav.bm_sort.setCurrentIndex(1)
    assert view.model().data(view.model().index(0, 0)) == "Beta"


def test_virtual_marks_keyboard_and_threshold_transition(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(editor_panes, "_VIRTUAL_MARKS_THRESHOLD", 2)
    editor = build(doc=_bookmark_doc())
    editor.window.resize(1400, 900)
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    nav.set_nav("marks")
    qapp.processEvents()
    assert [b.text() for b in nav.marks_host.findChildren(QPushButton)] == ["Alpha", "Beta"]

    nav.bm_hidden.setChecked(True)
    qapp.processEvents()
    view = nav._panels["marks"].findChild(QListView, "virtualBookmarks")
    assert view is not None and view.isVisible()
    view.setCurrentIndex(view.model().index(0, 0))
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Return)
    qapp.processEvents()
    assert editor.runtime.selection.focus == DocPosition("p1", 2)

    nav.bm_hidden.setChecked(False)
    qapp.processEvents()
    assert not view.isVisible()
    assert [b.text() for b in nav.marks_host.findChildren(QPushButton)] == ["Alpha", "Beta"]
