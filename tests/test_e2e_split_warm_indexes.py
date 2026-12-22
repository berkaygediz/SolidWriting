# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real keyboard routing preserves warm indexes through split and typing."""

from __future__ import annotations

from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import solidwriting.model.text as text
import solidwriting.ui.main_window as main_window
from solidwriting.model.position import DocPosition, DocSelection


def test_focused_split_then_typing_retains_warm_indexes(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Exercise the large-document status path without a huge test fixture.
    monkeypatch.setattr(main_window, "WC_SCAN_MIN_BLOCKS", 1)
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(60)]))
    editor.window.show()
    pos = DocPosition("p0", 3)
    editor.set_selection(DocSelection(anchor=pos, focus=pos))
    editor.view.setFocus()
    qapp.processEvents()
    assert qapp.focusWidget() is editor.view

    original = editor.runtime.doc
    text.paragraphs_of(original)
    text.locate_paragraph(original, "p0")
    counts = {"paragraph": 0, "location": 0, "materialize": 0}
    build_para = text._build_para_index
    build_loc = text._build_loc_index
    materialize = text._materialize_para_index

    def counted_para(doc: Any) -> Any:
        counts["paragraph"] += 1
        return build_para(doc)

    def counted_loc(doc: Any) -> Any:
        counts["location"] += 1
        return build_loc(doc)

    def counted_materialize(index: Any) -> Any:
        counts["materialize"] += 1
        return materialize(index)

    monkeypatch.setattr(text, "_build_para_index", counted_para)
    monkeypatch.setattr(text, "_build_loc_index", counted_loc)
    monkeypatch.setattr(text, "_materialize_para_index", counted_materialize)

    QTest.keyClick(editor.view, Qt.Key.Key_Return)
    after_enter = editor.runtime.doc
    assert len(after_enter.blocks) == len(original.blocks) + 1
    tail = editor.runtime.selection.focus.block_id
    assert text.text_of_runs(text.block_by_id(after_enter, tail).runs) == "agraph 0"
    QTest.keyClick(editor.view, Qt.Key.Key_X)
    after_typing = editor.runtime.doc
    assert text.text_of_runs(text.block_by_id(after_typing, tail).runs) == "xagraph 0"
    assert counts == {"paragraph": 0, "location": 0, "materialize": 0}
    assert text.text_of_runs(text.block_by_id(original, "p0").runs) == "paragraph 0"
