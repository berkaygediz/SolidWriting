# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 8 - File ▸ Settings, opened as a native window.

Harness: session ``qapp`` (tests/conftest.py), offscreen, no event loop - every
open goes through :func:`_click_settings`, which watches that NOTHING blocking
ran (``QDialog.exec`` would hang the run) and that exactly one window appeared.
The ``build`` fixture asserts an empty surface stack at teardown, so every path
here closes what it opened (Done, the OS close, Escape and the dialog-eviction
re-click are all covered below)."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import dialog_watch, new_top_levels
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QPalette
from PySide6.QtWidgets import QApplication, QBoxLayout, QLabel, QPushButton, QWidget

from solidwriting.ui.config import EditorConfigInput, SettingsSurfaceConfig, resolve_config
from solidwriting.ui.main_window import ViewOptions
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.ribbon_commands import CHROME_PREF_KEY
from solidwriting.ui.settings_window import SETTINGS_WINDOW_WIDTH, SettingsWindow
from solidwriting.ui.surface_manager import has_open_surface
from solidwriting.ui.theme import dark_canvas_theme, resolve_theme

#: the two values a live Theme pick has to move between.
LIGHT_CANVAS = "#e8eaed"
DARK_CANVAS = "#202124"



ALL_ROWS = [
    "appearance.theme",
    "appearance.chrome",
    "appearance.menubar",
    "view.horizontal-ruler",
    "view.vertical-ruler",
    "view.gridlines",
    "view.snap-to-grid",
    "view.formatting-marks",
    "view.ruler-unit",
    "view.smooth-scroll",
    "general.startup",
    "general.page-size",
]


@pytest.fixture()
def chrome_storage() -> Iterator[None]:
    """A clean preference store for the one test that writes a preference.

    ``set_chrome_pref`` writes ``solidwriting:pref:chrome`` process-wide and
    ``build_ribbon`` reads it back, so a leak would start every later shell in
    Minimal chrome. Swapped in here, reset in ``finally``.
    """
    set_preference_store(MemoryPreferenceStore())
    try:
        yield
    finally:
        reset_preference_store()


def _click_settings(editor: Any) -> Any:
    """Click File ▸ Settings once and hand back the handle it built.

    Asserts the two promises the sweep makes about a dialog button: exactly one
    VISIBLE new top level, and no blocking entry point reached by the click.
    """
    controller = editor._ribbon_ctl
    baseline = set(QApplication.topLevelWidgets())
    with dialog_watch() as watch:
        controller.items_by_id["file.settings.settings"].widget.click()
        opened = [w for w in new_top_levels(baseline) if w.isVisible()]
        assert len(opened) == 1, f"expected one window, got {opened}"
        assert watch.opened == [], f"a blocking dialog ran: {watch.opened}"
    handle = controller._settings_dlg
    assert handle is not None
    return handle


@contextlib.contextmanager
def _settings(editor: Any) -> Iterator[Any]:
    """Open the window for the body of a test, then release it - always."""
    handle = _click_settings(editor)
    try:
        yield handle
    finally:
        handle.close()
        assert not has_open_surface(), "the settings window kept its surface"


def _active(row: Any) -> list[str]:
    """The active option label(s) for a segmented row or Material 3 toggle switch."""
    out: list[str] = []
    for b in row.buttons:
        if b.objectName() == "sw-set-switch":
            out.append("On" if b.property("sw_value") == "on" else "Off")
        elif b.property("active") is True:
            out.append(b.text())
    return out


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _title_ink(window: QWidget) -> str:
    """The ink of the first VISIBLE ``sw-set-group-ttl`` title.

    A live theme pick rebuilds the group frames and hides the old ones, so the
    visible one is the build the window currently shows.
    """
    for label in window.findChildren(QLabel):
        if label.objectName() == "sw-set-group-ttl" and label.isVisible():
            return _hex(label, QPalette.ColorRole.WindowText)
    raise AssertionError("no visible group title")


def _group_titles(window: Any) -> list[str]:
    """The category rail labels in the same order as their content pages."""
    return [
        button.text()
        for button in window.findChildren(QPushButton)
        if button.objectName() == "sw-set-nav"
    ]


def test_file_tab_settings_opens_one_native_window_centered_on_the_screen(
    build: Any,
) -> None:
    editor = build()
    with _settings(editor) as handle:
        window = handle.window
        assert isinstance(window, SettingsWindow)
        assert window.windowTitle() == "Settings"
        assert window.isVisible() is True
        assert window.windowModality() == Qt.WindowModality.WindowModal
        assert not (window.windowFlags() & Qt.WindowType.FramelessWindowHint)
        screen = window.screen() or QApplication.primaryScreen()
        assert screen is not None
        avail = screen.availableGeometry()
        expected_width = (
            min(SETTINGS_WINDOW_WIDTH, max(220, avail.width() - 16))
            if avail.width() > 236
            else avail.width()
        )
        assert window.width() == expected_width
        assert window.width() <= min(SETTINGS_WINDOW_WIDTH, avail.width())

        frame = window.frameGeometry()
        center_delta = abs(frame.center().x() - avail.center().x())
        top_delta = abs(frame.center().y() - avail.center().y())
        assert center_delta <= 2, (frame, avail)
        assert top_delta <= 2, (frame, avail)
        assert has_open_surface() is True  # still one managed surface (kind="dialog")


def test_the_settings_window_lists_nine_categories(build: Any) -> None:
    """Existing options remain available in the consolidated Settings categories."""
    editor = build()
    with _settings(editor) as handle:
        assert set(ALL_ROWS) <= {row.row_id for row in handle.rows}
        assert _group_titles(handle.window) == [
            "General", "Display", "Proofing", "Save", "Meshranium", "CLI & MCP",
        ]
        assert handle.done.text() == "Done"  

        states = {row.row_id: _active(row) for row in handle.rows}
        assert states["appearance.theme"] == ["Light"]  # the default theme
        assert states["appearance.chrome"] == ["Ribbon"]  # getChromePref
        assert states["appearance.menubar"] == ["Auto"]
        assert states["view.horizontal-ruler"] == ["On"]  # mount flags,
        assert states["view.vertical-ruler"] == ["On"]
        assert states["view.gridlines"] == ["Off"]
        assert states["view.snap-to-grid"] == ["Off"]
        assert states["view.formatting-marks"] == ["Off"]
        assert states["view.ruler-unit"] == ["cm"]
        assert states["view.smooth-scroll"] == ["On"]
        assert states["general.startup"] == ["Start Screen"]
        assert states["general.page-size"] == ["Letter"]


def test_settings_window_rows_are_horizontal_and_accessible(build: Any) -> None:
    """The desktop window owns a horizontal row layout, unlike the modal rows."""
    editor = build()
    with _settings(editor) as handle:
        row = handle.row("appearance.theme")
        assert row is not None
        assert (
            isinstance(row.wrap.layout(), QBoxLayout)
            and row.wrap.layout().direction() == QBoxLayout.Direction.LeftToRight
        )
        groups = [
            child
            for child in row.wrap.findChildren(QWidget)
            if child.property("role") == "radiogroup"
        ]
        assert len(groups) == 1
        assert groups[0].accessibleName() == "Theme"
        assert [button.accessibleName() for button in row.buttons] == [
            "Theme: Light",
            "Theme: Dark",
            "Theme: High Contrast",
            "Theme: Frutiger Aero",
            "Theme: Classic 98",
            "Theme: Luna",
            "Theme: Aqua",
            "Theme: System",
        ]
        assert [button.property("aria_checked") for button in row.buttons] == [
            "true",
            "false",
            "false",
            "false",
            "false",
            "false",
            "false",
            "false",
        ]


def test_settings_window_arrow_keys_update_live_value_and_focus(build: Any) -> None:
    """The window's own segmented controls preserve the modal's roving arrows."""
    editor = build()
    with _settings(editor) as handle:
        view_nav = next(
            button
            for button in handle.window.findChildren(QPushButton)
            if button.accessibleName() == "Display settings"
        )
        view_nav.click()
        row = handle.row("view.gridlines")
        assert row is not None
        assert editor.view.layer.get_show_grid() is False
        row.buttons[0].click()
        assert editor.view.layer.get_show_grid() is True
        assert _active(row) == ["On"]
        assert row.buttons[0].focusPolicy() == Qt.FocusPolicy.StrongFocus


def test_picking_dark_restyles_the_chrome_the_canvas_and_the_settings_window(
    build: Any,
) -> None:
    """Picking dark restyles the chrome the canvas and the settings window."""
    editor = build()
    assert editor.view.layer.theme.canvas_background == LIGHT_CANVAS
    with _settings(editor) as handle:
        row = handle.row("appearance.theme")
        assert row is not None
        assert [b.text() for b in row.buttons] == [
            "Light",
            "Dark",
            "High Contrast",
            "Frutiger Aero",
            "Classic 98",
            "Luna",
            "Aqua",
            "System",
        ]
        assert handle.row("appearance.palette") is None
        assert editor.window.styleSheet() == "", "the shell window wears a sheet"
        chrome_ground = _hex(editor.window, QPalette.ColorRole.Window)
        window_ground = _hex(handle.window, QPalette.ColorRole.Window)
        assert handle.window.styleSheet() == "", "the window wears a sheet"
        assert window_ground == "#f7f7f5"
        assert _hex(handle.done, QPalette.ColorRole.Button) == "#1d4ed8"
        assert _title_ink(handle.window) == "#18181b"
        assert handle.window.theme == "light"

        row.buttons[1].click()  # Dark
        assert editor.theme_name == "dark"
        assert handle.window.theme == "dark"
        assert (
            editor.view.layer.theme.canvas_background
            == resolve_theme(dark_canvas_theme).canvas_background
        )
        assert chrome_ground == "#f7f7f5"  # the light baseline the pick moves off
        assert _hex(editor.window, QPalette.ColorRole.Window) == "#1e1f22"
        assert handle.window.styleSheet() == ""  # the palette moved instead
        assert _hex(handle.window, QPalette.ColorRole.Window) == "#1e1f22"
        assert _hex(handle.done, QPalette.ColorRole.Button) == "#548af7"
        assert _title_ink(handle.window) == "#dfe1e5"
        assert _active(row) == ["Dark"]

        row.buttons[0].click()  # Light
        assert editor.theme_name == "light"
        assert editor.view.layer.theme.canvas_background == LIGHT_CANVAS
        assert _hex(editor.window, QPalette.ColorRole.Window) == chrome_ground
        assert handle.window.styleSheet() == ""
        assert _hex(handle.window, QPalette.ColorRole.Window) == window_ground
        assert _hex(handle.done, QPalette.ColorRole.Button) == "#1d4ed8"
        assert _title_ink(handle.window) == "#18181b"
        assert _active(row) == ["Light"]


def test_a_settings_view_row_moves_the_flag_and_restates_the_view_tab(build: Any) -> None:
    editor = build()
    controller = editor._ribbon_ctl
    layer = editor.view.layer
    with _settings(editor) as handle:
        grid = handle.row("view.gridlines")
        ruler = handle.row("view.horizontal-ruler")
        marks = handle.row("view.formatting-marks")
        assert grid is not None and ruler is not None and marks is not None

        assert layer.get_show_grid() is False
        grid.buttons[0].click()  # On
        assert layer.get_show_grid() is True
        assert controller._view_grid_btn.property("active") is True
        grid.buttons[0].click()  # Off
        assert layer.get_show_grid() is False
        assert controller._view_grid_btn.property("active") is not True

        assert editor.show_h_ruler is True
        ruler.buttons[0].click()  # Off
        assert editor.show_h_ruler is False
        assert controller._view_ruler_btn.property("active") is not True
        ruler.buttons[0].click()  # On
        assert editor.show_h_ruler is True
        assert controller._view_ruler_btn.property("active") is True
        assert _active(ruler) == ["On"]

        marks.buttons[0].click()  # On
        assert layer.get_show_formatting_marks() is True
        assert controller.marks_buttons
        assert all(button.property("active") is True for button in controller.marks_buttons)


def test_a_readonly_viewer_cannot_raise_a_ruler_from_settings(build: Any) -> None:
    """A viewer's Settings window states flags it may not change.

``show_h_ruler`` starts False for a readonly mount regardless of
``ViewOptions`` (main_window.py ``not readonly and opts.ruler``) and
    the row's ``set`` runs through the absolute setter, which lands on
``toggle_ruler``'s readonly refusal (main_window.py ). The row
    re-reads ``get()`` afterwards, so the window reports Off instead of lying
    about a ruler that was never shown."""
    editor = build(readonly=True, view=ViewOptions(ruler=True, vertical_ruler=True, zoom=1.0))
    controller = editor._ribbon_ctl
    assert editor.show_h_ruler is False  # readonly wins over the view option
    controller.open_settings()  # the toolbar is hidden in view mode
    handle = controller._settings_dlg
    try:
        row = handle.row("view.horizontal-ruler")
        assert row is not None
        assert _active(row) == ["Off"]

        row.buttons[0].click()  # the row SAYS On …
        assert editor.show_h_ruler is False  # … and the flag refuses it
        assert _active(row) == ["Off"]  # refresh re-read get(), so no lie
        assert controller._view_ruler_btn.property("active") is not True
    finally:
        handle.close()
        assert not has_open_surface()


def _visible_settings_windows() -> list[SettingsWindow]:
    """Every Settings window that is on screen right now."""
    return [
        widget
        for widget in QApplication.topLevelWidgets()
        if isinstance(widget, SettingsWindow) and widget.isVisible()
    ]


def test_done_the_os_close_and_escape_each_release_the_settings_surface_once(
    build: Any,
) -> None:
    """This is what keeps ``dialog_watch``/``close_surfaces`` and the ``build``
    fixture's teardown assertion honest: a close that only hid the window would
    leave ``has_open_surface()`` true and poison the next test. Repeating a
    close is a no-op, not a crash (``close_window``'s ``_closed`` guard)."""
    editor = build()

    first = _click_settings(editor)
    first.done.click()
    assert first.window.isVisible() is False
    assert has_open_surface() is False
    first.close()  # idempotent - a second close is a no-op, not a crash
    assert has_open_surface() is False

    second = _click_settings(editor)
    second.window.close()  # the OS path: QCloseEvent → closeEvent → close_window
    assert second.window.isVisible() is False
    assert has_open_surface() is False

    third = _click_settings(editor)
    escape = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    assert QApplication.sendEvent(third.window, escape) is True
    assert third.window.isVisible() is False
    assert has_open_surface() is False
    assert _visible_settings_windows() == []


def test_clicking_settings_twice_keeps_exactly_one_window_on_screen(build: Any) -> None:
    """A second invocation raises the existing modal window."""
    editor = build()
    first = _click_settings(editor)
    controller = editor._ribbon_ctl
    controller.items_by_id["file.settings.settings"].widget.click()
    second = controller._settings_dlg
    try:
        assert first.window is second.window
        assert _visible_settings_windows() == [second.window]
    finally:
        second.close()
        assert not has_open_surface()


def test_the_settings_button_is_offered_only_when_a_row_would_be_built(build: Any) -> None:
    """Don't offer a button that opens a blank surface": with both row gates off
    the button is NOT built, with either one on it is, and ``settings.enabled``
    kills it outright. When the button is gone the window it would have opened
    still has its View group - never an empty surface."""

    def settings_button(config: SettingsSurfaceConfig) -> bool:
        shell = build(config=resolve_config(EditorConfigInput(settings=config)))
        return "file.settings.settings" in shell._ribbon_ctl.items_by_id

    assert settings_button(SettingsSurfaceConfig(enabled=True, theme=True, chrome=True)) is True
    assert settings_button(SettingsSurfaceConfig(enabled=True, theme=True, chrome=False)) is True
    assert settings_button(SettingsSurfaceConfig(enabled=True, theme=False, chrome=True)) is True
    assert settings_button(SettingsSurfaceConfig(enabled=True, theme=False, chrome=False)) is False
    assert settings_button(SettingsSurfaceConfig(enabled=False, theme=True, chrome=True)) is False

    view_only = build(
        config=resolve_config(
            EditorConfigInput(
                settings=SettingsSurfaceConfig(enabled=True, theme=False, chrome=False)
            )
        )
    )
    controller = view_only._ribbon_ctl
    assert "file.settings.settings" not in controller.items_by_id
    controller.open_settings()  # what the palette entry would do
    handle = controller._settings_dlg
    try:
        assert "Display" in _group_titles(handle.window)
        assert handle.row("appearance.theme") is None
        assert handle.row("appearance.chrome") is None
        assert set(ALL_ROWS[3:10]) <= {row.row_id for row in handle.rows}
    finally:
        handle.close()
        assert not has_open_surface()


def test_the_toolbar_row_switches_chrome_and_writes_the_preference(
    build: Any, chrome_storage: Any
) -> None:
    """The toolbar row switches chrome and writes the preference."""
    editor = build()
    controller = editor._ribbon_ctl
    assert controller.chrome == "ribbon"
    with _settings(editor) as handle:
        row = handle.row("appearance.chrome")
        assert row is not None
        assert [b.text() for b in row.buttons] == ["Ribbon", "Minimal"]

        row.buttons[1].click()  # Minimal
        assert controller.chrome == "minimal"
        assert preference_store().get_item(CHROME_PREF_KEY) == "minimal"
        assert editor.toolbar.property("sw-chrome-minimal") is True
        assert _active(row) == ["Minimal"]

        row.buttons[0].click()  # Ribbon
        assert controller.chrome == "ribbon"
        assert preference_store().get_item(CHROME_PREF_KEY) == "ribbon"
        assert editor.toolbar.property("sw-chrome-minimal") is not True
