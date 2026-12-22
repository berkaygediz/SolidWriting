# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Closing the Manage Styles dialog hands the shell back to the user.

Harness: session ``qapp`` + the shared ``build`` fixture; the caret is re-pinned
with ``focus_at`` AFTER the close, which is what a user does (click, then
type)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import char_key, focus_at, paragraph_texts, send
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from solidwriting.ui.surface_manager import has_open_surface


def _open(build: Any) -> tuple[Any, Any]:
    """A fresh editor with the Manage Styles dialog on screen."""
    editor = build()
    editor._ribbon_ctl.open_style_manager()
    mgr = editor._ribbon_ctl._style_mgr
    assert mgr is not None, "the launcher opened no Style manager"
    assert mgr.shell.dialog.isVisible(), "the dialog is not on screen"
    assert has_open_surface() is True
    return editor, mgr


def _assert_handed_back(editor: Any) -> None:
    """The surface is gone AND the shell takes keystrokes again."""
    assert has_open_surface() is False, "the close path kept the surface alive"
    assert editor._ribbon_ctl._style_mgr is None, "onClose did not clear the handle"
    focus_at(editor, "p0", 0)
    send(editor, char_key("Q"))
    assert paragraph_texts(editor) == ["Qhello world"], "the shell is no longer typeable"


def _run(build: Any, closer: Callable[[Any], None]) -> None:
    """Open, close through ``closer``, then type into the handed-back shell."""
    editor, mgr = _open(build)
    closer(mgr)
    _assert_handed_back(editor)


def test_the_os_title_bar_close_leaves_the_shell_typeable(build: Any) -> None:
    """The native title-bar × (``closeEvent`` → ``on_window_close`` →
    ``DialogShell.close``) closes the surface and the handle - the in-dialog
    head × button is inactive with the native title bar."""
    _run(build, lambda mgr: mgr.shell.dialog.close())


def test_escape_closes_the_style_manager_and_the_app_stays_typeable(build: Any) -> None:
    """Escape reaches ``_ShellDialog.keyPressEvent`` → the same close path."""
    _run(
        build,
        lambda mgr: mgr.shell.dialog.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        ),
    )


def test_the_raw_window_close_of_the_style_manager_releases_the_surface(build: Any) -> None:
    """``QCloseEvent`` → ``closeEvent`` → ``on_window_close`` → ``on_close``.

    The window closes underneath the dialog: no button, no key, just the
    window going away.
    """
    _run(build, lambda mgr: mgr.shell.dialog.close())
