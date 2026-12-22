# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A structural paste must not collapse the visible background-reflow tree."""

from __future__ import annotations

import time
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import clipboard_guard, doc_of, named_key, place_caret, send
from PySide6.QtCore import Qt


def test_async_structural_paste_preserves_visible_anchor(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(900)]))
    editor.window.resize(1200, 900)
    editor.window.show()
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete

    place_caret(editor, "p450", 3)
    bar = editor.view.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    before = bar.value()
    anchor = editor.view.layer.first_page_after(editor.view.mapToScene(0, 0).y())
    assert before > 2000 and anchor is not None and anchor > 1
    old_pages = editor.view.layer.page_box_count()
    saw_short_partial = False
    observations: list[tuple[bool, int, int, int | None]] = []
    original = type(editor)._rearm_progressive_step

    def observe_rearm(self: Any) -> None:
        nonlocal saw_short_partial
        partial = self.engine.pending_tree
        if self is editor and self._async_reflow and partial is not None:
            if len(partial.pages) < old_pages:
                saw_short_partial = True
                observations.append((
                    self._pass_structural,
                    self.view.layer.page_box_count(),
                    bar.value(),
                    self.view.layer.first_page_after(self.view.mapToScene(0, 0).y()),
                ))
        original(self)

    monkeypatch.setattr(type(editor), "_rearm_progressive_step", observe_rearm)
    with clipboard_guard() as clipboard:
        clipboard.setText("\n".join(f"pasted line {i}" for i in range(800)))
        send(editor, named_key(
            int(Qt.Key.Key_V), mods=Qt.KeyboardModifier.ControlModifier, vk=ord("V")
        ))
        assert editor._async_reflow
        deadline = time.monotonic() + 60
        while not saw_short_partial and time.monotonic() < deadline:
            qapp.processEvents()
        assert saw_short_partial
        assert all(
            structural and pages >= old_pages and value == before and page == anchor
            for structural, pages, value, page in observations
        )
        while not editor._layout_complete and time.monotonic() < deadline:
            qapp.processEvents()
        assert editor._layout_complete
        assert any("pasted line 799" in str(block) for block in editor.runtime.doc.blocks)
