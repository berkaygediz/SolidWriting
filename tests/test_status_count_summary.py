# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""E9 regression: Summary status-count option, menu/settings sync and persistence."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    set_preference_store,
)

_MENU_LABELS = [
    "Summary",
    "Words",
    "Characters (with spaces)",
    "Characters (no spaces)",
]
_MENU_DATA = ["summary", "words", "chars_with_spaces", "chars_no_spaces"]


def _open_menu(count: Any) -> QMenu:
    point = count.rect().center()
    event = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, point, count.mapToGlobal(point)
    )
    QApplication.sendEvent(count, event)
    menu = QApplication.activePopupWidget()
    assert isinstance(menu, QMenu)
    return menu


def _checked(menu: QMenu) -> list[str]:
    return [action.text() for action in menu.actions() if action.isChecked()]


def _choose(menu: QMenu, label: str) -> None:
    action = next(action for action in menu.actions() if action.text() == label)
    QTest.mouseClick(
        menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center()
    )
    QApplication.processEvents()


def test_status_count_summary_menu_and_settings_sync(
    build: Any, qapp: Any
) -> None:
    previous_store = preference_store()
    set_preference_store(MemoryPreferenceStore())
    try:
        editor = build(doc=doc_of("one two", "three"))
        editor.window.show()
        qapp.processEvents()
        assert editor._status_count_mode is None
        assert editor.word_item.text() == "3 words · 12 characters"
        assert editor.formatted_status_count() == "3 words · 12 characters"

        menu = _open_menu(editor.word_item)
        assert [action.text() for action in menu.actions()] == _MENU_LABELS
        assert [action.data() for action in menu.actions()] == _MENU_DATA
        assert all(action.isCheckable() for action in menu.actions())
        assert _checked(menu) == ["Summary"]

        _choose(menu, "Characters (with spaces)")
        assert editor.word_item.text() == "12 characters (with spaces)"
        assert preference_store().get_item("sw-status-count-mode") == "chars_with_spaces"
        qapp.processEvents()

        menu = _open_menu(editor.word_item)
        assert _checked(menu) == ["Characters (with spaces)"]
        _choose(menu, "Characters (no spaces)")
        assert editor.word_item.text() == "11 characters (no spaces)"
        assert preference_store().get_item("sw-status-count-mode") == "chars_no_spaces"
        qapp.processEvents()

        # The Settings row exposes the same four options and shares the setting.
        controller = editor._ribbon_ctl
        assert controller is not None
        options = controller._settings_options()
        display = next(group for group in options.groups if group.title == "Display")
        row = next(r for r in display.rows if r.id == "sw-status-count-mode")
        assert [label for _value, label in row.options] == _MENU_LABELS
        assert [value for value, _label in row.options] == _MENU_DATA
        assert row.get() == "chars_no_spaces"

        row.set("chars_with_spaces")
        assert editor.word_item.text() == "12 characters (with spaces)"
        assert preference_store().get_item("sw-status-count-mode") == "chars_with_spaces"
        menu = _open_menu(editor.word_item)
        assert _checked(menu) == ["Characters (with spaces)"]
        _choose(menu, "Summary")
        assert editor.word_item.text() == "3 words · 12 characters"
        assert preference_store().get_item("sw-status-count-mode") == "summary"
        assert row.get() == "summary"
        qapp.processEvents()

        # A fresh window reads the persisted setting and checks the same option.
        menu = _open_menu(editor.word_item)
        assert _checked(menu) == ["Summary"]
        _choose(menu, "Words")
        assert editor.word_item.text() == "3 words"
        assert preference_store().get_item("sw-status-count-mode") == "words"
        qapp.processEvents()

        second = build(doc=doc_of("one two", "three"))
        second.window.show()
        qapp.processEvents()
        assert second._status_count_mode == "words"
        assert second.word_item.text() == "3 words"
        menu = _open_menu(second.word_item)
        assert _checked(menu) == ["Words"]
        _choose(menu, "Summary")
        assert second.word_item.text() == "3 words · 12 characters"
        assert preference_store().get_item("sw-status-count-mode") == "summary"
    finally:
        set_preference_store(previous_store)
