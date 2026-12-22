# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``KeyboardInterrupt`` inside ``eventFilter`` is benign, by design.

The user's report showed a Python traceback ending in ``main_window.EditorApp.eventFilter``
with ``KeyboardInterrupt`` - that is simply Ctrl+C landing in the console while the Qt event
loop was dispatching an event through the filter: every handler the filter calls is reached
through plain ``except Exception`` guards (``main_window``, ``ribbon_commands``, …), and
``KeyboardInterrupt`` is a ``BaseException`` that no such guard catches, so it propagates out
through the ``eventFilter`` frame and Python prints that frame last.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.surface_manager import has_open_surface


@pytest.fixture()
def build(qapp: Any) -> Iterator[Any]:
    """Mount one shell (the ``test_main_window_key_routing`` fixture shape)."""
    editor = mount_editor(DocumentBuilder.create().build(), ribbon=True)
    yield editor
    editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def _key() -> QKeyEvent:
    return QKeyEvent(
        QEvent.Type.KeyPress,
        ord("A"),
        Qt.KeyboardModifier.NoModifier,
        0,
        0,
        0,
        "a",
        False,
        1,
    )


def test_keyboard_interrupt_from_a_key_handler_propagates_out_of_the_event_filter(
    build: Any, monkeypatch: Any
) -> None:
    """A handler that raises ``KeyboardInterrupt`` (Ctrl+C mid-dispatch) must
    escape ``eventFilter`` untouched - no broad except may swallow it."""
    editor = build

    def boom(*_args: Any, **_kwargs: Any) -> bool:
        raise KeyboardInterrupt

    monkeypatch.setattr(editor, "handle_key_press", boom)
    with pytest.raises(KeyboardInterrupt):
        editor.eventFilter(editor.view, _key())
