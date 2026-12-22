# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A new split tail must not trigger a full scan of the old layout."""

from __future__ import annotations

from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import solidwriting.layout.geometry as geometry
from solidwriting.model.position import DocPosition, DocSelection


def test_pending_split_caret_avoids_full_page_scan(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    assert len(editor.tree.pages) > 5
    previous = editor._caret_of(DocPosition("p0", 3))
    assert previous is not None
    editor._last_caret_rect = previous
    editor._caret_preview_pending = True
    editor._layout_complete = False
    editor._caret_split = ("p0", "new-tail")
    pos = DocPosition("new-tail", 0)
    editor.runtime.selection = DocSelection(anchor=pos, focus=pos)
    monkeypatch.setattr(editor, "_preview_caret", lambda _pos: None)
    original = geometry._scan_body_pages

    def no_full_scan(pages: Any, position: Any, lo: int, hi: int) -> Any:
        assert position.block_id != "new-tail" or hi - lo < len(pages) - 1
        return original(pages, position, lo, hi)

    monkeypatch.setattr(geometry, "_scan_body_pages", no_full_scan)
    editor._seam_refresh_selection_visuals(editor.runtime.state())
    assert editor.view.layer._caret == previous
    assert editor._seam_caret_rect(pos) is None


def test_pending_split_fallback_keeps_normal_navigation(build: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor._cancel_progressive_pass()
    editor.tree = editor.engine.layout(editor.runtime.doc)
    editor.view.layer.set_tree(editor.tree)
    editor._caret_of(DocPosition("p0", 0))
    editor._caret_preview_pending = True
    editor._layout_complete = False
    editor._caret_split = ("p0", "new-tail")
    # A user's unrelated jump still has to find a distant existing block.
    rect = editor._seam_caret_rect(DocPosition("p450", 0))
    assert rect is not None and rect.page_index > 5


def test_split_fallback_does_not_materialize_page_store(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = build(doc=doc_of("before", "after"), ribbon=False)
    editor._caret_of(DocPosition("p0", 0))
    editor._caret_preview_pending = True
    editor._layout_complete = False
    editor._caret_split = ("p0", "new-tail")
    old_store = editor._page_store
    editor._page_store = object()

    def unexpected_materialization(_block_id: str) -> None:
        raise AssertionError("a new split tail cannot be in the old page store")

    monkeypatch.setattr(editor, "_materialize_block_page", unexpected_materialization)
    try:
        assert editor._preview_fallback_caret(DocPosition("new-tail", 0)) is None
    finally:
        editor._page_store = old_store


def test_real_enter_does_not_scan_old_tree_for_new_tail(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor._cancel_progressive_pass()
    editor.tree = editor.engine.layout(editor.runtime.doc)
    editor.view.layer.set_tree(editor.tree)
    editor._layout_complete = True
    editor.window.show()
    pos = DocPosition("p0", 3)
    editor.set_selection(DocSelection(anchor=pos, focus=pos))
    editor.view.setFocus()
    qapp.processEvents()
    assert qapp.focusWidget() is editor.view
    monkeypatch.setattr(editor, "_preview_caret", lambda _pos: None)
    original = geometry._scan_body_pages

    def no_full_tail_scan(pages: Any, position: Any, lo: int, hi: int) -> Any:
        split = editor._caret_split
        if split is not None and position.block_id == split[1]:
            assert hi - lo < len(pages) - 1
        return original(pages, position, lo, hi)

    monkeypatch.setattr(geometry, "_scan_body_pages", no_full_tail_scan)
    before = len(editor.runtime.doc.blocks)
    QTest.keyClick(editor.view, Qt.Key.Key_Return)
    assert len(editor.runtime.doc.blocks) == before + 1
    assert editor._caret_split is not None
    assert editor.runtime.selection.focus.block_id == editor._caret_split[1]
