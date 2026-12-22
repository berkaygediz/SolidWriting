# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Offscreen tests for Help diagnostics and first-run notice hooks."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QToolButton

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    reset_preference_store,
    set_preference_store,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _document() -> Document:
    paragraph = Paragraph(
        id="p1",
        revision=0,
        runs=(Run(text="Hello diagnostics", style=CHAR),),
        style=PARA,
    )
    return Document(section=SECTION, blocks=(paragraph,))


@pytest.fixture(autouse=True)
def _preferences() -> object:
    set_preference_store(MemoryPreferenceStore())
    yield
    reset_preference_store()


def _collect_menu_actions(menu: QMenu) -> list[QAction]:
    actions: list[QAction] = []
    for action in menu.actions():
        actions.append(action)
        submenu = action.menu()
        if submenu is not None:
            actions.extend(_collect_menu_actions(submenu))
    return actions


def test_export_diagnostics_opens_preview_dialog_without_blocking(
    qapp: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "sw-diag.log"
    home_path = "C:" + chr(92) + "Users" + chr(92) + "alice" + chr(92) + "secret.txt"
    source.write_text(
        f"user path {home_path} email alice@example.com\n",
        encoding="utf-8",
    )
    editor = mount_editor(_document(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        dialog = editor.export_diagnostics(paths=[source])
        assert dialog is editor._diagnostics_dialog
        assert dialog.objectName() == "sw-diagnostics-preview"
        assert not dialog.isModal()
        assert dialog.isVisible()
        assert "alice@example.com" not in dialog.text_edit.toPlainText()
        assert "<EMAIL>" in dialog.text_edit.toPlainText()
        dialog.close()
    finally:
        editor.window.close()
        editor.window.deleteLater()
        QApplication.processEvents()


def test_maybe_show_first_run_notice_wrapper_respects_seen_state(
    qapp: QApplication,
) -> None:
    editor = mount_editor(_document(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        dialog = editor.maybe_show_first_run_notice()
        assert dialog is not None
        assert dialog is editor._first_run_dialog
        assert dialog.objectName() == "sw-first-run-notice"
        assert dialog.isVisible()
        dialog.accept()
        assert editor.maybe_show_first_run_notice() is None
        assert editor._first_run_dialog is None
    finally:
        editor.window.close()
        editor.window.deleteLater()
        QApplication.processEvents()


def test_help_menu_and_ribbon_expose_export_diagnostics(
    qapp: QApplication,
) -> None:
    editor = mount_editor(_document(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        window = editor.window
        menu_bar = window.menuBar()
        actions: list[QAction] = []
        for top in menu_bar.actions():
            menu = top.menu()
            if menu is not None:
                actions.extend(_collect_menu_actions(menu))
        diagnostics_actions = [
            action
            for action in actions
            if "diagnostics" in action.text().lower()
        ]
        assert diagnostics_actions, [action.text() for action in actions]
        buttons = window.findChildren(QToolButton)
        assert any("Diagnostics" in button.text() for button in buttons)
        # Opening the About/System tab creates the dedicated export button.
        editor.open_about_guide_dialog(initial_tab="about")
        QApplication.processEvents()
        about_buttons = window.findChildren(QPushButton, "sw-about-export-diagnostics")
        if not about_buttons:
            from PySide6.QtWidgets import QDialog

            about_buttons = [
                button
                for dialog in QApplication.topLevelWidgets()
                if isinstance(dialog, QDialog)
                for button in dialog.findChildren(
                    QPushButton, "sw-about-export-diagnostics"
                )
            ]
        assert about_buttons
        for dialog in QApplication.topLevelWidgets():
            if dialog is not window:
                dialog.close()
    finally:
        editor.window.close()
        editor.window.deleteLater()
        QApplication.processEvents()
