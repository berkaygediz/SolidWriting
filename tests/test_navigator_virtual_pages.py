# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Large-document page navigation keeps the existing page targets."""

from dataclasses import replace
from pathlib import Path
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QListView

from solidwriting.layout.page_store import PageStore, write_page_store
from solidwriting.ui import editor_panes


def _document() -> Any:
    doc = doc_of("beginning", "long text " * 9000, *(["page"] * 12))
    blocks = list(doc.blocks)
    for i in range(2, len(blocks)):
        blocks[i] = replace(blocks[i], style=replace(blocks[i].style, page_break_before=True))
    return replace(doc, blocks=tuple(blocks))


def test_virtual_page_targets_match_eager_mapping(build: Any) -> None:
    editor = build(doc=_document())
    expected = editor_panes.first_block_on_page_map(editor.runtime.doc, editor.block_page)
    assert len(editor.tree.pages) > 12
    assert any(index + 1 not in expected for index in range(len(editor.tree.pages)))
    for index in range(len(editor.tree.pages)):
        assert editor_panes._page_target_from_layout(editor, index) == expected.get(index + 1)


def test_virtual_pages_navigate_and_materialize_on_demand(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(editor_panes, "_VIRTUAL_PAGES_THRESHOLD", 2)
    editor = build(doc=_document())
    expected = editor_panes.first_block_on_page_map(editor.runtime.doc, editor.block_page)
    editor.window.resize(1400, 900)
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    nav.set_nav("pages")
    qapp.processEvents()
    view = nav._panels["pages"].findChild(QListView)
    assert view is not None
    model = view.model()
    assert model.rowCount() == len(editor.tree.pages)
    empty_page = next(i + 1 for i in range(len(editor.tree.pages)) if i + 1 not in expected)
    assert not model.flags(model.index(empty_page - 1, 0)) & Qt.ItemFlag.ItemIsEnabled
    page_number = max(expected)
    index = model.index(page_number - 1, 0)
    assert model.data(index, Qt.ItemDataRole.DisplayRole) == f"Page {page_number}"
    assert model.flags(index) & Qt.ItemFlag.ItemIsEnabled
    assert view.sizeHintForRow(page_number - 1) >= 22
    view.scrollTo(index)
    qapp.processEvents()
    QTest.mouseClick(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualRect(index).center()
    )
    qapp.processEvents()
    assert editor.runtime.selection.focus.block_id == expected[page_number]
    assert editor.block_page(editor.runtime.selection.focus.block_id) == page_number


def test_virtual_page_warm_cache_loads_only_requested_page(build: Any, tmp_path: Path) -> None:
    editor = build(doc=_document())
    expected = editor_panes.first_block_on_page_map(editor.runtime.doc, editor.block_page)
    page_index = max(expected) - 1
    path = tmp_path / "pages.bin"
    write_page_store(path, "test", editor.tree.pages)
    store = PageStore.open(path, "test")
    assert store is not None
    editor._close_page_store()
    editor._page_store = store
    editor.tree = replace(
        editor.tree, pages=tuple(replace(page, blocks=()) for page in editor.tree.pages)
    )
    assert editor_panes._page_target_from_layout(editor, page_index) == expected[page_index + 1]
    assert editor._page_filled == {page_index}


def test_virtual_page_model_bounds_work_for_64000_rows(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    editor = build()
    page = editor.tree.pages[0]
    editor.tree = replace(editor.tree, pages=(page,) * 64_473)
    resolved: list[int] = []

    def target(_app: Any, index: int) -> str:
        resolved.append(index)
        return "p0"

    monkeypatch.setattr(editor_panes, "_page_target_from_layout", target)
    view = QListView()
    view.resize(300, 400)
    view.setUniformItemSizes(True)
    model = editor_panes._VirtualPagesModel(editor, view)
    view.setModel(model)
    view.show()
    qapp.processEvents()
    assert model.rowCount() == 64_473
    assert len(resolved) < 100
    index = model.index(64_472, 0)
    view.scrollTo(index)
    qapp.processEvents()
    assert model.flags(index) & Qt.ItemFlag.ItemIsEnabled
    assert 64_472 in resolved
    assert len(resolved) < 200
    view.close()


def test_virtual_page_target_refreshes_after_layout_change(
    build: Any, monkeypatch: Any
) -> None:
    editor = build()
    view = QListView()
    model = editor_panes._VirtualPagesModel(editor, view)
    results = iter(("first", "second", "third"))
    monkeypatch.setattr(editor_panes, "_page_target_from_layout", lambda *_: next(results))
    assert model.target(0) == "first"
    assert model.target(0) == "first"
    page = replace(editor.tree.pages[0])
    editor.tree = replace(editor.tree, pages=(page,))
    assert model.target(0) == "second"
    editor.runtime.doc = replace(editor.runtime.doc)
    assert model.target(0) == "third"


def test_virtual_page_keyboard_activation(build: Any, qapp: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(editor_panes, "_VIRTUAL_PAGES_THRESHOLD", 2)
    editor = build(doc=_document())
    expected = editor_panes.first_block_on_page_map(editor.runtime.doc, editor.block_page)
    editor.window.resize(1400, 900)
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    nav.set_nav("pages")
    qapp.processEvents()
    view = nav._panels["pages"].findChild(QListView)
    assert view is not None
    page_number = max(expected)
    index = view.model().index(page_number - 1, 0)
    view.setCurrentIndex(index)
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Return)
    qapp.processEvents()
    assert editor.runtime.selection.focus.block_id == expected[page_number]
