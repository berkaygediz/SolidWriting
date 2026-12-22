# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The style manager keeps every widget alive across a rebuild.

A clear would take sections out of the layout with ``setParent(None)`` and
drop the wrapper. A widget with no Python parent is Python-owned, so it was
freed at once, taking every child (cards, swatches, the preview ``QLabel``)
with it while ``_TextChildPreview`` still pointed at the label; the next
refresh raised ``RuntimeError: Internal C++ object already deleted``. Inactive
subtrees now live in a deque until a later rebuild, and the preview's
destroy/refresh are idempotent and re-entrancy safe."""
from __future__ import annotations

from typing import Any

from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from solidwriting.ui.ribbon_commands import _TextChildPreview
from solidwriting.ui.style_manager import ChildContent, ChildRenderOptions, StyleManagerController

_SAMPLE = ChildContent(kind="styleSample", style_id="x", sample_text="AaBbCc")
_OPTS = ChildRenderOptions(width_px=120, max_height_px=22)


def _flush_deferred_deletes(widget: QWidget) -> None:
    """Deliver the widget's queued deletion without draining unrelated events."""
    QCoreApplication.sendPostedEvents(widget, QEvent.Type.DeferredDelete)


def test_the_preview_label_and_sections_survive_a_rebuild(build: Any) -> None:
    """The root-cause pin: ``_clear`` must RETIRE the sections it removes.

    Pre-fix the section wrapper was dropped inside ``_clear`` → immediate C++
    delete → cascade through the cards → the preview label died → the very
    next ``refresh()`` raised the shiboken RuntimeError while destroying it.
    """
    editor = build()
    ribbon = editor._ribbon_ctl
    ribbon.open_style_manager()
    mgr = ribbon._style_mgr
    assert mgr is not None
    ctl = mgr.ctl
    child = ctl._child
    label = child._label
    assert label is not None and isValid(label)

    target_list = ctl._widgets.list_inner or ctl._widgets.list_host
    lay = target_list.layout()
    assert lay is not None and lay.count() > 0
    section = lay.itemAt(0).widget()
    assert section is not None
    retired_before = len(ctl._retired)

    mgr.refresh()  # refreshing after a clear must not touch a freed label

    assert isValid(section), "the cleared section was freed mid-rebuild"
    assert len(ctl._retired) > retired_before, "removed subtrees were not retired"
    fresh = child._label
    assert fresh is not None and isValid(fresh), "the rebuild must re-render a live label"
    mgr.close()


def test_refresh_after_the_shell_closed_no_ops_against_the_dead_dialog(
    build: Any,
) -> None:
    """A stale handle (ribbon kept the handle; the shell already closed and
    its C++ tree died with the deferred deletes) must no-op. The unguarded
    pre-fix body raises on the same dead widget - asserted as control."""
    editor = build()
    ribbon = editor._ribbon_ctl
    ribbon.open_style_manager()
    mgr = ribbon._style_mgr
    assert mgr is not None
    mgr.close()
    _flush_deferred_deletes(mgr.shell.dialog)

    list_host = mgr.ctl._widgets.list_host
    assert not isValid(list_host), "the dialog tree should be gone by now"
    mgr.refresh()  # guarded no-op (pre-fix: shiboken RuntimeError)
    mgr.ctl.rebuild_list()  # same guard
    # Control: the OLD unguarded body does raise on the dead dialog.
    try:
        mgr.ctl._rebuild_list_once()
    except RuntimeError as exc:
        assert "already deleted" in str(exc)
    else:  # pragma: no cover - would mean the guard is untestable
        raise AssertionError("the unguarded body should hit the dead dialog")


def test_text_child_preview_destroy_is_idempotent_when_the_label_died() -> None:
    """``destroy()`` nulls the style object first and skips a C++-dead label;
    ``render()`` refuses a dead host - neither raises, both stay repeatable."""
    app = QApplication.instance()
    assert app is not None
    prev = _TextChildPreview()
    host = QWidget()
    host.show()
    app.processEvents()

    prev.render(host, _SAMPLE, _OPTS)
    label = prev._label
    assert label is not None and isValid(label)

    # Kill the label's C++ side while the preview still holds the wrapper.
    label.deleteLater()
    _flush_deferred_deletes(label)
    assert not isValid(label)

    prev.destroy()  # the preview survives a deleted label
    prev.destroy()  # idempotent - a second call is a no-op
    prev.render(host, _SAMPLE, _OPTS)
    fresh = prev._label
    assert fresh is not None and isValid(fresh)

    # A dead HOST renders nothing instead of raising.
    host.deleteLater()
    _flush_deferred_deletes(host)
    assert not isValid(host)
    prev.render(host, _SAMPLE, _OPTS)
    assert prev._label is None or not isValid(prev._label)
    prev.destroy()


def test_reentrant_refresh_coalesces_into_one_trailing_rebuild(
    build: Any, monkeypatch: Any
) -> None:
    """A refresh that re-enters while a rebuild is on the stack (the
    ``sync_toolbar`` shape) is coalesced into ONE trailing rebuild instead of
    recursing - exactly two rebuild passes, no duplicated rail cards."""
    editor = build()
    ribbon = editor._ribbon_ctl
    ribbon.open_style_manager()
    mgr = ribbon._style_mgr
    assert mgr is not None
    ctl = mgr.ctl

    once = StyleManagerController._rebuild_list_once
    calls = {"n": 0}

    def counting(self: StyleManagerController) -> None:
        calls["n"] += 1
        once(self)

    fired = {"done": False}
    original_sheet = StyleManagerController.sheet

    def hook(self: StyleManagerController):  # type: ignore[no-untyped-def]
        sheet = original_sheet(self)
        if not fired["done"]:
            fired["done"] = True
            self.refresh()  # re-entrant from inside the outer rebuild
        return sheet

    monkeypatch.setattr(StyleManagerController, "_rebuild_list_once", counting)
    monkeypatch.setattr(StyleManagerController, "sheet", hook)

    mgr.refresh()  # a re-entrant refresh coalesces instead of recursing

    assert calls["n"] == 2, (
        f"expected outer + coalesced trailing rebuild, got {calls['n']}"
    )
    assert ctl._refreshing is False and ctl._rebuilding is False
    seen = [(c.kind, c.id) for c in ctl.rail]
    assert len(seen) == len(set(seen)), f"duplicated rail cards: {seen}"
    mgr.close()
