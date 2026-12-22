# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The wheel keeps scrolling while a drag-select is held.

The cursor's wheel event goes to the viewport child, ``EditorApp.eventFilter``
passes ``QEvent.Type.Wheel`` through unfiltered (the viewport branch routes
only keys, IME and mouse; the view branch returns False for Wheel), and Qt
then propagates it. A drag-select on the canvas therefore keeps scrolling
while another widget's drag still owns the wheel, which lets a passage longer
than the screen be selected in one go.

These two tests pin that outcome."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import doc_of, send
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from solidwriting.layout.geometry import caret_rect
from solidwriting.model.position import DocPosition

_NO_BTN = Qt.MouseButton.NoButton
_LEFT = Qt.MouseButton.LeftButton

#: Long enough that the document outgrows a 1200x800 shell (bar.maximum > 0).
_LINES = ["lorem ipsum dolor sit amet consectetur sit. " for _ in range(80)]


def _mouse(
    etype: QEvent.Type,
    x: float,
    y: float,
    *,
    button: Qt.MouseButton = _NO_BTN,
    buttons: Qt.MouseButton = _NO_BTN,
) -> QMouseEvent:
    p = QPointF(x, y)
    return QMouseEvent(etype, p, p, button, buttons, Qt.KeyboardModifier.NoModifier)


def _wheel(x: float, y: float, dy: int = -120) -> QWheelEvent:
    return QWheelEvent(
        QPointF(x, y),
        QPointF(x, y),
        QPoint(0, 0),
        QPoint(0, dy),
        _NO_BTN,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def _client_of(editor: Any, block_id: str, offset: int) -> tuple[float, float]:
    """Viewport-local px of a doc position (the pointer kit's mapping)."""
    rect = caret_rect(
        editor.tree, DocPosition(block_id=block_id, offset=offset), None
    )
    assert rect is not None, f"no caret rect for {block_id}:{offset}"
    return editor.view.layer.caret_to_container(rect)


def _mounted_tall(build: Any, qapp: Any) -> Any:
    """A shown 1200x800 shell whose document scrolls vertically."""
    editor = build(doc=doc_of(*_LINES))
    editor.window.resize(1200, 800)
    editor.window.show()
    for _ in range(10):
        qapp.processEvents()
    assert editor.view.verticalScrollBar().maximum() > 0, "the doc outgrows the shell"
    return editor


def test_a_wheel_over_the_canvas_scrolls_the_view(build: Any, qapp: Any) -> None:
    """Baseline: the wheel reaches the viewport and scrolls (the real route)."""
    editor = _mounted_tall(build, qapp)
    x, y = _client_of(editor, "p0", 4)
    bar = editor.view.verticalScrollBar()
    assert bar.value() == 0
    assert QApplication.sendEvent(editor.view.viewport(), _wheel(x, y))
    qapp.processEvents()
    assert bar.value() > 0, "a plain wheel scrolls the view"


def test_the_wheel_keeps_scrolling_while_a_drag_select_is_held(
    build: Any, qapp: Any
) -> None:
    """The wheel is not swallowed by the held drag, and the selection
    survives it - the drag still leaves a range on release."""
    editor = _mounted_tall(build, qapp)
    x, y = _client_of(editor, "p0", 4)
    send(editor, _mouse(QEvent.Type.MouseMove, x, y))
    send(
        editor,
        _mouse(QEvent.Type.MouseButtonPress, x, y, button=_LEFT, buttons=_LEFT),
    )
    send(editor, _mouse(QEvent.Type.MouseMove, x, y + 250, buttons=_LEFT))
    sel = editor.runtime.selection
    assert sel is not None and sel.anchor != sel.focus, "the drag selected a range"

    bar = editor.view.verticalScrollBar()
    before = bar.value()
    assert QApplication.sendEvent(editor.view.viewport(), _wheel(x, y))
    qapp.processEvents()
    assert bar.value() > before, "the wheel scrolled the view during the drag"

    held = editor.runtime.selection
    assert held is not None and held.anchor is not None
    assert held.focus != held.anchor, "the wheel must not collapse the selection"

    send(editor, _mouse(QEvent.Type.MouseButtonRelease, x, y + 250, button=_LEFT))
    left = editor.runtime.selection
    assert left is not None and left.anchor != left.focus, "the drag left a selection"
