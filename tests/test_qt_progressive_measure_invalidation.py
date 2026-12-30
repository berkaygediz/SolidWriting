# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Qt progressive recovery after measurement inputs change between slices."""

from __future__ import annotations

import time
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.metrics import swap_measure_context
from solidwriting.ui import main_window


class _WideMeasureHost:
    font = ""

    def measure_text(self, text: str) -> Any:
        return SimpleMeasure(len(text) * 20.0)


class SimpleMeasure:
    font_bounding_box_ascent = 12.0
    font_bounding_box_descent = 4.0

    def __init__(self, width: float) -> None:
        self.width = width


def test_qt_progressive_measure_generation_change_retries_fresh_layout(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(600)]))
    editor.window.resize(1200, 900)
    editor.window.show()
    deadline = time.monotonic() + 60
    while not editor._layout_complete and time.monotonic() < deadline:
        qapp.processEvents()
    assert editor._layout_complete
    editor._cancel_progressive_pass()
    editor._layout_complete = False
    editor._async_reflow = True
    editor.engine = create_layout_engine()
    failures: list[BaseException] = []
    published: list[Any] = []
    original_failure = editor._handle_progressive_failure
    original_set_tree = type(editor.view.layer).set_tree

    def record_failure(exc: BaseException) -> None:
        failures.append(exc)
        original_failure(exc)

    def record_tree(layer: Any, tree: Any, **kwargs: Any) -> None:
        if layer is editor.view.layer:
            published.append(tree)
        original_set_tree(layer, tree, **kwargs)

    monkeypatch.setattr(editor, "_handle_progressive_failure", record_failure)
    monkeypatch.setattr(type(editor.view.layer), "set_tree", record_tree)
    with monkeypatch.context() as patch:
        patch.setattr(main_window, "PROGRESSIVE_SLICE_SECONDS", 0.001)
        editor._start_progressive_pass()
        while (
            editor.engine.pending_tree is None
            and editor._layout_pass is not None
            and time.monotonic() < deadline
        ):
            editor._progressive_timer.stop()
            editor._progressive_step()
    assert editor._layout_pass is not None
    editor._progressive_timer.stop()
    old_pending = editor.engine.pending_tree
    assert old_pending is not None
    published.clear()
    old_tree = editor.tree
    previous = swap_measure_context(_WideMeasureHost())
    try:
        editor._progressive_timer.start(0)
        while not editor._layout_complete and time.monotonic() < deadline:
            qapp.processEvents()
        assert editor._layout_complete
        assert len(failures) == 1
        assert isinstance(failures[0], RuntimeError)
        assert "measurement inputs changed during a layout pass" in str(failures[0])
        assert published and all(tree is not old_pending for tree in published)
        assert editor.tree is editor.view.layer._tree
        assert editor.tree == create_layout_engine().layout(editor.runtime.doc)
        assert editor.tree != old_tree
    finally:
        swap_measure_context(previous)
