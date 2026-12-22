# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for editor teardown leaks and palette caching."""

from __future__ import annotations

from typing import Any

import pytest
from e2e_helpers import doc_of, mount_editor
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from solidwriting.ui.main_window import ViewOptions
from solidwriting.ui.native_theme import apply_native_theme


def test_repeated_mount_destroy_reclaims_widgets_and_timers(qapp: Any) -> None:
    """Repeated mount/destroy + DeferredDelete drain leaves no top-level or timer leaks."""
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    baseline_widgets = len(qapp.allWidgets())
    baseline_tops = len(qapp.topLevelWidgets())

    for _ in range(3):
        editor = mount_editor(
            doc_of("alpha beta"),
            view=ViewOptions(zoom=1.0),
            ribbon=True,
        )
        token = editor._schedule_frame(lambda: None)
        assert token is not None
        editor._cancel_frame(token)
        editor.destroy()
        editor.window.hide()
        # Timers and deferred refresh callbacks must stay stopped / no-op after teardown.
        assert not editor._gc_timer.isActive()
        assert not editor._wc_timer.isActive()
        assert not editor._wc_scan_timer.isActive()
        editor._run_pane_refreshes()
        editor._run_outline_refresh()
        editor._run_seam_refreshes()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert len(qapp.topLevelWidgets()) == baseline_tops
    assert len(qapp.allWidgets()) <= baseline_widgets + 4


def test_native_theme_skips_redundant_palette_broadcasts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``apply_native_theme`` only calls ``setPalette`` when theme or palette changes."""
    app = QApplication.instance()
    assert app is not None
    previous = app.palette()
    calls = 0
    real_set_palette = app.setPalette

    def counted_set_palette(palette: Any) -> None:
        nonlocal calls
        calls += 1
        real_set_palette(palette)

    monkeypatch.setattr(app, "setPalette", counted_set_palette)
    try:
        real_set_palette(previous)
        app.setProperty("_sw_native_theme", None)
        app.setProperty("_sw_native_palette_cache_key", None)
        apply_native_theme(app, "light")
        apply_native_theme(app, "light")
        assert calls == 1
        apply_native_theme(app, "dark")
        apply_native_theme(app, "dark")
        assert calls == 2
    finally:
        real_set_palette(previous)
        app.setProperty("_sw_native_theme", None)
        app.setProperty("_sw_native_palette_cache_key", None)
