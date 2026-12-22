# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The active header/footer story should be clear and easy to close."""

from typing import Any

from e2e_helpers import build as build
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from solidwriting.editor.commands import insert_text


def test_band_edit_bar_shows_story_and_closes(build: Any, qapp: Any) -> None:
    editor = build()
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents()
    assert not editor.band_edit_bar.isVisible()

    editor.enter_band_story("header")
    qapp.processEvents()
    assert editor.band_edit_bar.isVisible()
    assert editor.band_edit_label.text() == "Editing header"
    assert editor.band_edit_close.accessibleName() == "Close header and footer"
    editor.runtime.dispatch(insert_text("Header text"))

    editor.enter_band_story("footer")
    qapp.processEvents()
    assert editor.band_edit_label.text() == "Editing footer"
    editor.runtime.dispatch(insert_text("Footer text"))
    QTest.mouseClick(editor.band_edit_close, Qt.MouseButton.LeftButton)
    qapp.processEvents()

    assert editor.band_story() is None
    assert not editor.band_edit_bar.isVisible()
    assert editor.runtime.selection.focus.block_id == editor.runtime.doc.blocks[0].id
    assert editor.runtime.doc.section.header[0].runs[0].text == "Header text"
    assert editor.runtime.doc.section.footer[0].runs[0].text == "Footer text"
