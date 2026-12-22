# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Exercise Stage 3 tools through their visible ribbon and status-bar controls."""

from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialogButtonBox, QMenu, QPushButton

from solidwriting.editor.commands import insert_text
from solidwriting.model.document import Paragraph, Run
from solidwriting.model.position import DocPosition, DocSelection


def test_phase_three_controls_open_from_ribbon(build: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    editor = build()
    editor.window.show()
    controller = editor._ribbon_ctl

    def click(tab: str, item: str) -> None:
        editor.ribbon.button(tab).click()
        widget = controller.items_by_id[item].widget
        assert widget.isVisible() and widget.isEnabled()
        widget.click()

    click("design", "design.page-background.watermark")
    dialog = editor._watermark_dialog
    assert dialog is not None and dialog.isVisible() is True
    dialog.findChild(QComboBox).setCurrentText("CONFIDENTIAL")
    box = dialog.findChild(QDialogButtonBox)
    assert box is not None
    box.button(QDialogButtonBox.StandardButton.Ok).click()
    assert editor._watermark_config.text == "CONFIDENTIAL"

    click("view", "view.views.read-mode")
    assert editor._reading_mode_bar.isVisible()
    assert editor.ribbon.isHidden()
    assert editor.runtime.mode == "view"
    exit_read_btn = next(
        b for b in editor._reading_mode_bar.findChildren(QPushButton) if b.text() == "Edit Document"
    )
    exit_read_btn.click()
    assert editor._reading_mode_bar.isHidden()
    assert editor.ribbon.isVisible()
    assert editor.runtime.mode == "edit"
    click("view", "view.views.markdown-source")
    assert "hello world" in editor._markdown_overlay.markdown_text
    assert editor._markdown_overlay.isVisible()
    click("view", "view.views.markdown-source")
    assert editor._markdown_overlay.isHidden()


def test_home_paragraph_tools_apply_from_menu(build: Any) -> None:
    doc = doc_of("  Zebra  crossing", " ", "Alpha")
    paragraph = doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    style = paragraph.runs[0].style
    paragraph = replace(paragraph, runs=(
        Run(text="  Zebra  ", style=style),
        Run(text="crossing", style=replace(style, bold=True)),
    ))
    editor = build(doc=replace(doc, blocks=(paragraph, *doc.blocks[1:])))
    editor.window.show()
    editor.ribbon.button("home").click()
    controller = editor._ribbon_ctl
    button = controller.items_by_id["home.paragraph.paragraph-tools"].widget

    def choose(label: str) -> None:
        button.click()
        menu = controller.active_pop
        assert menu is not None and menu.isVisible()
        next(row for row in menu.findChildren(QPushButton) if row.text().strip() == label).click()

    def texts() -> list[str]:
        return [
            "".join(run.text for run in block.runs)
            for block in editor.runtime.doc.blocks if isinstance(block, Paragraph)
        ]

    choose("Remove Leading Spaces")
    assert texts() == ["Zebra  crossing", "", "Alpha"]
    choose("Remove Extra Spaces")
    assert texts() == ["Zebra crossing", "", "Alpha"]
    assert editor.runtime.doc.blocks[0].runs[-1].style.bold
    choose("Delete Blank Paragraphs")
    assert texts() == ["Zebra crossing", "Alpha"]
    choose("Sort A–Z")
    assert texts() == ["Alpha", "Zebra crossing"]
    editor.runtime.undo()
    assert texts() == ["Zebra crossing", "Alpha"]


def test_status_counter_context_menu_switches_mode(build: Any) -> None:
    editor = build(doc=doc_of("one two", "three"))
    editor.window.show()
    count = editor.word_item

    def choose(label: str, checked: str | None = None) -> None:
        point = count.rect().center()
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, count.mapToGlobal(point))
        QApplication.sendEvent(count, event)
        menu = QApplication.activePopupWidget()
        assert isinstance(menu, QMenu)
        assert [action.text() for action in menu.actions() if action.isChecked()] == (
            [checked] if checked is not None else []
        )
        action = next(action for action in menu.actions() if action.text() == label)
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())

    choose("Summary", checked="Summary")
    assert count.text() == "3 words · 12 characters"
    choose("Words", checked="Summary")
    assert count.text() == "3 words"
    choose("Characters (with spaces)", checked="Words")
    assert count.text() == "12 characters (with spaces)"
    choose("Characters (no spaces)", checked="Characters (with spaces)")
    assert count.text() == "11 characters (no spaces)"
    caret = DocPosition(block_id="p0", offset=7)
    editor.set_selection(DocSelection(anchor=caret, focus=caret))
    editor.runtime.dispatch(insert_text(" x"))
    assert count.text() == "12 characters (no spaces)"
    choose("Summary", checked="Characters (no spaces)")
    assert count.text() == "4 words · 14 characters"
    # Restore the default setting so this legacy test never leaks a preference.
    editor.set_editor_setting("sw-status-count-mode", "summary")
