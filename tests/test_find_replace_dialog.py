# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The native Find and Replace dialog (Ctrl+H, project extension).

OOXML pairs Ctrl+F's inline bar with a modeless dialog; this pin drives
the dialog against the SHARED search engine (counter, walking, replace)."""
from __future__ import annotations

from typing import Any

from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QPushButton


def _open(editor: Any) -> Any:
    editor._app_shortcuts["Ctrl+H"].activated.emit()
    dialog = editor._fr_dialog
    assert dialog is not None and dialog.isVisible()
    return dialog


def test_ctrl_h_opens_a_native_framed_dialog_with_the_three_options(
    build: Any,
) -> None:
    editor = build(doc=doc_of("cat cot cut"))
    dialog = _open(editor)
    assert isinstance(dialog, QDialog)
    assert not (
        dialog.windowFlags() & Qt.WindowType.FramelessWindowHint
    ), "native frame rule (8ccb048)"
    labels = {cb.text() for cb in dialog.findChildren(QCheckBox)}
    assert labels == {"Match case", "Find whole words only", "Use regular expressions"}
    buttons = {b.text() for b in dialog.findChildren(QPushButton)}
    assert {"Find Next", "Replace", "Replace All", "Close"} <= buttons
    dialog.close()


def test_typing_a_query_reports_the_count_and_find_next_walks(build: Any) -> None:
    editor = build(doc=doc_of("cat cot cut cube"))
    dialog = _open(editor)
    dialog.find_input.setText("c.t")
    assert dialog.counter.text() == "No matches"  # literal walk: no dot-any-char
    dialog.regex_cb.setChecked(True)
    assert dialog.counter.text() == "1/3"
    dialog.regex_cb.setChecked(False)
    dialog.find_input.setText("cu")
    assert dialog.counter.text() == "1/2"
    dialog.find_next_btn.click()
    assert editor._search.match_index == 1  # walked to the second match
    dialog.close()


def test_replace_all_reports_the_replaced_count_and_edits_the_document(
    build: Any,
) -> None:
    from e2e_helpers import paragraph_texts

    editor = build(doc=doc_of("cat cot", "cut cat"))
    dialog = _open(editor)
    dialog.find_input.setText("cat")
    dialog.replace_input.setText("dog")
    dialog.replace_all_btn.click()
    assert "(2 replaced)" in dialog.counter.text()
    assert paragraph_texts(editor) == ["dog cot", "cut dog"]
    dialog.close()
