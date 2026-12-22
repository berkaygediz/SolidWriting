# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Test floating dialog placement, dragging and excluded controls."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QPushButton, QWidget

from solidwriting.ui.floating_dialog import (
    FloatingDialogOptions,
    HeadDragFilter,
    _no_drag_object_names,
    center_place,
    make_floating_dialog,
    place_rect,
)


def _press(widget: QWidget, lx: int, ly: int, gx: int, gy: int) -> bool:
    ev = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(lx, ly),
        QPointF(gx, gy),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    return QApplication.sendEvent(widget, ev)


def _move(widget: QWidget, lx: int, ly: int, gx: int, gy: int) -> bool:
    ev = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(lx, ly),
        QPointF(gx, gy),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    return QApplication.sendEvent(widget, ev)


def _release(widget: QWidget, lx: int, ly: int, gx: int, gy: int) -> bool:
    ev = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        QPointF(lx, ly),
        QPointF(gx, gy),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    return QApplication.sendEvent(widget, ev)


class _Panel:
    """A shown frameless panel: head (drag handle) + a ``noDrag`` child button."""

    def __init__(self, no_drag: tuple[str, ...] = ("tst-x",)) -> None:
        self.dialog = QDialog()
        self.dialog.resize(300, 200)
        self.head = QFrame(self.dialog)
        self.head.setGeometry(0, 0, 300, 40)
        self.button = QPushButton("x", self.head)
        self.button.setGeometry(260, 4, 32, 32)
        self.button.setObjectName("tst-x")
        self.dialog.move(100, 100)
        self.dialog.show()
        self.filter = make_floating_dialog(
            FloatingDialogOptions(dialog=self.dialog, handle=self.head, no_drag=no_drag)
        )

    def close(self) -> None:
        self.dialog.close()
        self.dialog.deleteLater()


def test_the_drag_handle_wears_no_stylesheet_and_keeps_the_move_affordance() -> None:
    """The drag handle wears no stylesheet and keeps the move affordance.

    Its only painted declaration was the grab glyph, a pseudo-element the
    translator dropped anyway; the ``cursor:move`` half rides the handle as a
    Qt cursor (tagged in the test below), and the panel's ground and ink come
    from the dialog shell's palette.
    """
    panel = _Panel()
    assert panel.dialog.styleSheet() == ""
    assert panel.head.styleSheet() == ""
    assert panel.button.styleSheet() == ""
    assert panel.head.property("sw-drag-handle") is True
    assert panel.head.cursor().shape() == Qt.CursorShape.SizeAllCursor
    panel.close()


def test_place_rect_clamps_like_the_expected_place_helper() -> None:
    """``clamp(4, …)`` on both axes."""
    # Inside the viewport: untouched.
    assert place_rect(100, 100, width=300, viewport_width=1000, viewport_height=800) == (100, 100)
    # Below the 4px margin: raised to 4.
    assert place_rect(-40, -9, width=300, viewport_width=1000, viewport_height=800) == (4, 4)
    # Past the right edge: ``vw - w - 6``.
    assert place_rect(900, 0, width=300, viewport_width=1000, viewport_height=800) == (694, 4)
    # Past the bottom: ``vh - 44`` keeps the header drag zone on-screen.
    assert place_rect(0, 790, width=300, viewport_width=1000, viewport_height=800) == (4, 756)
    # A panel wider than the viewport collapses to the 4px minimum, never negative.
    assert place_rect(0, 0, width=500, viewport_width=100, viewport_height=80) == (4, 4)


def test_center_place_opens_in_the_middle_of_the_viewport() -> None:
    """A native dialog opens centered, not at the web panel's right edge."""
    assert center_place(
        width=300, height=200, viewport_width=1000, viewport_height=800
    ) == (350, 300)
    # A panel too wide for the screen is clamped to the 4px margin.
    assert center_place(
        width=2000, height=200, viewport_width=1000, viewport_height=800
    ) == (4, 300)


def test_no_drag_accepts_object_name_tuples() -> None:
    """The ``noDrag`` exclusion is a plain objectName list."""
    assert _no_drag_object_names(("tst-a", " tst-b ", "")) == {"tst-a", "tst-b"}
    assert _no_drag_object_names(()) == set()
    assert _no_drag_object_names(None) == set()


def test_make_floating_dialog_tags_the_handle_installs_the_filter_and_cursor() -> None:
    """Tag the handle, install the drag filter and set the cursor."""
    panel = _Panel()
    assert panel.head.property("sw-drag-handle") is True
    assert isinstance(panel.filter, HeadDragFilter)
    assert panel.filter.dragging is False
    # Qt drops ``cursor: move`` from stylesheets; the header sets it directly.
    assert panel.head.cursor().shape() == Qt.CursorShape.SizeAllCursor
    panel.close()


def test_press_move_release_drags_the_panel_by_the_header() -> None:
    """The header press tracks the pointer (clamped)."""
    panel = _Panel()
    dialog = panel.dialog
    start = dialog.pos()
    center = QPointF(150, 20)  # head is (0, 0, 300, 40)
    origin = dialog.mapToGlobal(center.toPoint())

    _press(dialog, int(center.x()), int(center.y()), origin.x(), origin.y())
    assert panel.filter.dragging is True

    # ``QApplication.sendEvent`` reports the event's accepted flag, not the filter's
    # return value, so the drag is observed through ``dragging`` + the panel position.
    target_x, target_y = origin.x() + 40, origin.y() + 30
    _move(panel.head, int(center.x()), int(center.y()), target_x, target_y)
    assert panel.filter.dragging is True
    moved = dialog.pos()
    assert (moved.x(), moved.y()) != (start.x(), start.y())
    # Still clamped to the viewport margins.
    assert moved.x() >= 4 and moved.y() >= 4

    _release(panel.head, int(center.x()), int(center.y()), target_x, target_y)
    assert panel.filter.dragging is False
    after_release = dialog.pos()
    # state (``_offset = None``) is the authority after release.
    _move(panel.head, 10, 10, target_x + 100, target_y + 100)
    assert (dialog.pos().x(), dialog.pos().y()) == (after_release.x(), after_release.y())
    panel.close()


def test_a_press_on_a_no_drag_child_never_starts_a_drag() -> None:
    """``ev.target.closest(noDrag)`` short-circuits the drag."""
    panel = _Panel(no_drag=("tst-x",))
    dialog = panel.dialog
    before = dialog.pos()
    # Local coordinates of the button centre, expressed in dialog space.
    btn_geo = panel.button.geometry()
    local = dialog.mapFromGlobal(panel.button.mapToGlobal(btn_geo.center()))
    origin = dialog.mapToGlobal(local)

    _press(dialog, local.x(), local.y(), origin.x(), origin.y())
    # - ``closest(noDrag)`` hit ⇒ no drag starts.
    assert panel.filter.dragging is False
    _move(dialog, local.x(), local.y(), origin.x() + 80, origin.y() + 80)
    assert (dialog.pos().x(), dialog.pos().y()) == (before.x(), before.y())
    _release(dialog, local.x(), local.y(), origin.x() + 80, origin.y() + 80)
    panel.close()


def test_a_press_below_the_header_never_starts_a_drag() -> None:
    """Only presses inside ``handle`` drag."""
    panel = _Panel()
    dialog = panel.dialog
    before = dialog.pos()
    body = dialog.mapToGlobal(QPointF(150, 120).toPoint())
    _press(dialog, 150, 120, body.x(), body.y())
    assert panel.filter.dragging is False
    _move(dialog, 150, 120, body.x() + 60, body.y() + 60)
    assert (dialog.pos().x(), dialog.pos().y()) == (before.x(), before.y())
    panel.close()


def test_a_non_left_button_press_is_ignored() -> None:
    """A non left button press is ignored."""
    panel = _Panel()
    dialog = panel.dialog
    before = dialog.pos()
    origin = dialog.mapToGlobal(QPointF(150, 20).toPoint())
    ev = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(150, 20),
        QPointF(origin.x(), origin.y()),
        Qt.MouseButton.RightButton,
        Qt.MouseButton.RightButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(dialog, ev)
    assert panel.filter.dragging is False
    _move(dialog, 150, 20, origin.x() + 60, origin.y() + 60)
    assert (dialog.pos().x(), dialog.pos().y()) == (before.x(), before.y())
    panel.close()
