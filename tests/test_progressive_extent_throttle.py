# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Cold layout estimate updates should be bounded without losing final extent."""

import math
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of

from solidwriting.ui import main_window


def test_cold_extent_estimate_throttles_and_resets(build: Any, monkeypatch: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor._cancel_progressive_pass()
    calls: list[int | None] = []
    layer_type = type(editor.view.layer)
    original = layer_type.set_page_estimate

    def record(layer: Any, pages: int | None) -> None:
        calls.append(pages)
        original(layer, pages)

    monkeypatch.setattr(layer_type, "set_page_estimate", record)
    clock = SimpleNamespace(value=0.0)
    monkeypatch.setattr(main_window.time, "perf_counter", lambda: clock.value)

    editor._update_progressive_estimate(100)
    clock.value = 0.05
    editor._update_progressive_estimate(150)
    assert calls == [100]
    clock.value = 0.16
    editor._update_progressive_estimate(120)
    assert calls == [100, 120]

    # A fresh pass must not inherit the previous pass's throttle window.
    editor._layout_complete = False
    monkeypatch.setattr(editor, "_progressive_step", lambda: None)
    editor._start_progressive_pass()
    editor._cancel_progressive_pass()
    editor._update_progressive_estimate(80)
    assert calls[-1] == 80


def test_cold_extent_final_install_clears_stale_hint(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor._cancel_progressive_pass()
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents()
    full = editor.tree
    assert len(full.pages) > 5
    editor.view.layer.set_tree(replace(full, pages=full.pages[:1]))
    editor._update_progressive_estimate(len(full.pages) * 2)
    assert editor.view.layer._extent_pages == len(full.pages) * 2
    editor._pending_final_tree = full
    editor._async_reflow = False
    editor._scroll_intent = None
    editor._install_progressive_tree()
    assert editor.view.layer._extent_pages is None
    assert len(editor.view.layer._tree.pages) == len(full.pages)


@pytest.mark.parametrize("backward", [False, True])
def test_throttled_extent_shrink_keeps_scroll_intent(
    build: Any, qapp: Any, monkeypatch: Any, backward: bool
) -> None:
    editor = build(doc=doc_of(*[f"paragraph {i}" for i in range(500)]), ribbon=False)
    editor._cancel_progressive_pass()
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents()
    full = editor.tree
    assert len(full.pages) > 5
    editor.tree = replace(full, pages=full.pages[:3])
    editor.view.layer.set_tree(editor.tree)
    editor._layout_complete = False
    editor._async_reflow = False
    editor._cache_tree_installed = False
    editor._pass_doc = editor.runtime.doc
    editor._layout_pass = iter([None, None, None])
    engine = SimpleNamespace(load_progress=(100, 1000, 10), pending_tree=None)
    monkeypatch.setattr(editor, "engine", engine)
    monkeypatch.setattr(editor, "_rearm_progressive_step", lambda: None)
    clock = SimpleNamespace(value=100.0)
    monkeypatch.setattr(main_window.time, "perf_counter", lambda: clock.value)
    editor._last_extent_estimate = None

    editor._progressive_step_impl()
    assert editor.view.layer._extent_pages == 100
    bar = editor.view.verticalScrollBar()
    bar.setValue(bar.maximum())
    assert editor._scroll_intent is not None and math.isinf(editor._scroll_intent)

    engine.load_progress = (200, 1000, 5)  # 25 pages, down from 100
    clock.value += 0.05
    editor._progressive_step_impl()
    assert editor.view.layer._extent_pages == 100
    clock.value += 0.11
    editor._progressive_step_impl()
    assert editor.view.layer._extent_pages == 25
    assert editor._scroll_intent is not None and math.isinf(editor._scroll_intent)
    assert bar.value() <= editor._scroll_park_max() + 1

    if backward:
        # A later backward request must replace the end intent.
        bar.setValue(0)
        assert editor._scroll_intent == 0.0
    editor._pending_final_tree = full
    editor._install_progressive_tree()
    assert editor.view.layer._extent_pages is None
    if backward:
        assert bar.value() == 0
    else:
        assert abs(bar.value() - editor._scroll_park_max()) <= 1
