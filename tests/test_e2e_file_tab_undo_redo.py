# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 10 - the File tab's Undo/Redo half.

Harness: session ``qapp`` (tests/conftest.py), offscreen, no event loop, no
dialogs (Undo/Redo never open one)."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import paragraph_texts, type_text
from PySide6.QtWidgets import QToolButton


def _file_button(controller: Any, item_id: str) -> Any:
    """The File-tab button node for ``item_id`` (``file.undo.undo`` etc.)."""
    node = controller.items_by_id[item_id]
    assert node.widget.isEnabled() is True, f"{item_id} is not live"
    return node


def test_file_tab_undo_and_redo_stay_live_while_the_quick_access_strip_is_hidden(
    build: Any,
) -> None:
    """File tab undo and redo stay live while the unused quick-access strip is hidden."""
    editor = build()
    controller = editor._ribbon_ctl

    assert editor.runtime.can_undo is False
    assert editor.runtime.can_redo is False

    _file_button(controller, "file.undo.undo")
    _file_button(controller, "file.undo.redo")

    assert controller._qat.isHidden()
    assert controller._qat.findChildren(QToolButton) == []

    controller.sync_qat()  # - the same seam sync_toolbar calls last
    assert controller._qat.findChildren(QToolButton) == []

    controller.sync_qat()  # idempotent: a second sync changes nothing
    assert controller.unavailable == [], controller.unavailable  # nothing was unavailable


def test_the_file_tab_undo_button_walks_a_typed_sentence_back_and_forward(
    build: Any,
) -> None:
    """The backstage buttons really drive the stack."""
    editor = build()
    controller = editor._ribbon_ctl
    undo = _file_button(controller, "file.undo.undo")
    redo = _file_button(controller, "file.undo.redo")

    type_text(editor, " and more")  # "hello world" -> "hello world and more"
    typed = paragraph_texts(editor)
    assert typed == ["hello world and more"]
    assert editor.runtime.can_undo is True

    controller.sync_qat()
    undo.widget.click()  # File > Undo
    assert paragraph_texts(editor) == ["hello world"]
    assert editor.runtime.can_redo is True
    assert undo.widget.isEnabled() is True  # never gated, empty stack or not

    controller.sync_qat()
    redo.widget.click()  # File > Redo
    assert paragraph_texts(editor) == typed
    assert redo.widget.isEnabled() is True

    controller.sync_qat()
    assert controller.unavailable == [], controller.unavailable
