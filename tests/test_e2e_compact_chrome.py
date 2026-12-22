# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Visible geometry and return path for compact editor chrome."""

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtWidgets import QLabel, QPushButton, QToolButton
from test_e2e_settings_window import _settings
from test_e2e_settings_window import chrome_storage as chrome_storage


def test_compact_settings_rail_geometry(build: Any, qapp: Any) -> None:
    editor = build()
    with _settings(editor) as handle:
        window = handle.window
        window.resize(820, 700)
        qapp.processEvents()
        title = next(label for label in window.findChildren(QLabel) if label.text() == "SETTINGS")
        first = window._nav_buttons[0]
        assert title.y() < 30
        assert 0 <= first.y() - title.geometry().bottom() <= 20


def test_minimal_toolbar_return_button(build: Any, qapp: Any, chrome_storage: Any) -> None:
    editor = build()
    editor.window.show()
    controller = editor._ribbon_ctl
    controller.set_chrome_pref("minimal")
    qapp.processEvents()
    assert controller._minibar.isVisible()
    button = next(
        item for item in controller._minibar.findChildren(QToolButton)
        if item.accessibleName() == "Show full toolbar"
    )
    assert button.isVisible()
    button.click()
    qapp.processEvents()
    assert controller._current_chrome == "ribbon"
    assert not controller._minibar.isVisible()


def test_full_ribbon_palette_button(build: Any, qapp: Any, chrome_storage: Any) -> None:
    editor = build()
    editor.window.show()
    controller = editor._ribbon_ctl
    controller.set_chrome_pref("ribbon")
    qapp.processEvents()
    button = controller._ribbon_palette_button
    assert button is not None and button.isVisible()
    button.click()
    qapp.processEvents()
    assert controller._palette_handle is not None
    controller._palette_handle.close()


def test_drawers_do_not_shrink_ribbon(build: Any, qapp: Any) -> None:
    editor = build()
    editor.window.resize(1600, 900)
    editor.window.show()
    editor.set_outline_open(False)
    editor.set_inspector_open(False)
    editor.set_review_open(False)
    qapp.processEvents()
    ribbon_geometry = editor.toolbar.geometry()
    editor.set_outline_open(True)
    editor.set_inspector_open(True)
    editor.set_review_open(True)
    qapp.processEvents()
    assert editor.toolbar.geometry() == ribbon_geometry
    for dock in (editor.outline, editor.review):
        assert dock.isVisible()
        assert dock.mapTo(editor.window, dock.rect().topLeft()).y() >= (
            editor.workarea.mapTo(editor.window, editor.workarea.rect().topLeft()).y()
        )
    assert not editor.inspector.isVisible()


def test_navigator_populated_lists_stay_compact(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of(*(["Sample text"] * 100)))
    editor.window.resize(1600, 900)
    editor.window.show()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    for panel_id, labels in (("pages", ("Page 1", "Page 2")),
                             ("styles", ("Normal", "Title"))):
        nav.set_nav(panel_id)
        qapp.processEvents()
        panel = nav._panels[panel_id]
        buttons = {button.text(): button for button in panel.findChildren(QPushButton)}
        first, second = (buttons[label] for label in labels)
        first_y = first.mapTo(panel, first.rect().topLeft()).y()
        second_y = second.mapTo(panel, second.rect().topLeft()).y()
        assert 0 < second_y - first_y < 60
