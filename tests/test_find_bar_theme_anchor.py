# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The find bar's dark paint and its anchor below the view.

Harness: session ``qapp``; the window is shown in every test because the pill
only paints for real once the shell has been laid out (offscreen platform)."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid

from solidwriting.ui.main_window import FIND_BAR_RIGHT_PX, FIND_BAR_TOP_PX


def _sample(widget: Any, window: Any, x: int, y: int) -> str:
    """One pixel of ``widget`` at its local ``(x, y)``, read off the window."""
    point = widget.mapTo(window, QPoint(x, y))
    return window.grab().toImage().pixelColor(point).name()


def _mounted(build: Any, qapp: Any, theme: str) -> Any:
    """A shown 1000x760 shell with the find bar open (the paint precondition)."""
    editor = build(theme_name=theme)
    editor.window.resize(1000, 760)
    editor.window.show()
    qapp.processEvents()
    editor.open_find()
    qapp.processEvents()
    return editor


def test_the_dark_find_bar_paints_the_expected_dark_values_from_the_palette(
    build: Any, qapp: Any
) -> None:
    """The dark pill's colours ride the bar's palette roles."""
    light = _mounted(build, qapp, "light")
    light_pal = light.find_bar.palette()
    assert light_pal.color(QPalette.ColorRole.Window).name() == "#ffffff"
    assert light.find_bar.styleSheet() == "", "the light bar wears a sheet"
    light.destroy()

    editor = _mounted(build, qapp, "dark")
    bar = editor.find_bar
    assert bar.styleSheet() == "", "the dark bar wears a sheet"
    palette = bar.palette()
    assert palette.color(QPalette.ColorRole.Window).name() == "#25272c"
    assert palette.color(QPalette.ColorRole.Base).name() == "#1e1f22"
    assert palette.color(QPalette.ColorRole.ButtonText).name() == "#dfe1e5"
    assert (
        bar.counter.palette().color(QPalette.ColorRole.WindowText).name() == "#b0b7c3"
    ), "the counter kept the light ink"
    bar.match_case_btn.click()
    qapp.processEvents()
    opt = bar.match_case_btn.palette()
    assert opt.color(QPalette.ColorRole.Highlight).name() == "#2e436e"
    assert opt.color(QPalette.ColorRole.Light).name() == "#7cb0ff"
    assert opt.color(QPalette.ColorRole.HighlightedText).name() == "#a9c7ff"
    editor.close_find()


def test_the_dark_find_bar_pill_renders_dark_pixels(build: Any, qapp: Any) -> None:
    """The dark find bar pill renders dark pixels."""
    editor = _mounted(build, qapp, "dark")
    bar = editor.find_bar
    assert (
        bar.palette().color(QPalette.ColorRole.Window).name() == "#25272c"
    ), "the bar is not themed"
    strip = _sample(bar, editor.window, bar.width() // 2, bar.height() - 3)
    assert strip == "#25272c", f"the dark pill painted {strip}"
    editor.close_find()


def test_the_light_find_bar_pill_paints_the_expected_white_from_the_palette(
    build: Any, qapp: Any
) -> None:
    """The light find bar pill paints its white from the palette."""
    editor = _mounted(build, qapp, "light")
    bar = editor.find_bar
    assert bar.styleSheet() == "", "the light bar wears a sheet"
    assert (
        bar.palette().color(QPalette.ColorRole.Window).name() == "#ffffff"
    ), "the pill lost its white"
    strip = _sample(bar, editor.window, bar.width() // 2, bar.height() - 3)
    assert strip == "#ffffff", f"the light pill painted {strip}"
    editor.close_find()


def test_the_find_bar_follows_the_anchor_when_the_view_moves(build: Any, qapp: Any) -> None:
    """The anchor's Move re-pins the bar, and the right offset survives."""
    editor = _mounted(build, qapp, "light")
    window = editor.window
    bar = editor.find_bar
    top = editor.view.mapTo(window, QPoint(0, 0)).y()
    assert top > FIND_BAR_TOP_PX, "the bar never rides above the document surface"
    assert bar.y() == max(FIND_BAR_TOP_PX, top), "the bar is not parked below the view"

    bar.move(bar.x(), 999)  # park it where only the filter can put it back
    editor.view.move(editor.view.x(), editor.view.y() + 40)
    qapp.processEvents()

    moved = editor.view.mapTo(window, QPoint(0, 0)).y()
    assert moved > top, "the view did not move"
    assert bar.y() == moved, f"the bar did not follow: {bar.y()} != {moved}"
    assert bar.x() + bar.width() + FIND_BAR_RIGHT_PX == window.width()
    editor.close_find()


def test_teardown_detaches_the_anchor_event_filter_too(build: Any, qapp: Any) -> None:
    """``FindBar.teardown`` drops the ANCHOR's filter, not the bar's.

    Control first: with the app alive the same synthetic Move DOES re-pin the
    parked bar, so the second half proves the filter really went away rather
    than the event never arriving."""
    editor = _mounted(build, qapp, "light")
    window = editor.window
    bar = editor.find_bar
    view = editor.view
    top = view.mapTo(window, QPoint(0, 0)).y()
    parked = (bar.x(), 999)

    bar.move(*parked)
    QApplication.sendEvent(view, QEvent(QEvent.Type.Move))
    qapp.processEvents()
    assert bar.y() == top, "the live filter did not re-pin the parked bar"

    bar.move(*parked)
    editor.destroy()
    qapp.processEvents()
    assert isValid(view), "the anchor died with the app — the control is void"
    QApplication.sendEvent(view, QEvent(QEvent.Type.Move))
    QApplication.sendEvent(view, QEvent(QEvent.Type.Resize))
    qapp.processEvents()
    assert (bar.x(), bar.y()) == parked, "a dead filter still re-pins the bar"
