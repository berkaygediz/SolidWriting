# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression test for clamping the main window to the screen work area."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from PySide6.QtWidgets import QApplication


def test_ui_main_window_clamped_to_available_geometry(build: Any) -> None:
    editor = build()
    screen = QApplication.primaryScreen()
    assert screen is not None
    available = screen.availableGeometry()
    assert available.width() > 0 and available.height() > 0

    editor.show_window(5000, 4000)
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    app.processEvents()

    frame = editor.window.frameGeometry()
    assert frame.left() >= available.left()
    assert frame.top() >= available.top()
    assert frame.right() <= available.right()
    assert frame.bottom() <= available.bottom()
    assert editor.window.width() <= available.width()
    assert editor.window.height() <= available.height()
    editor.window.hide()
