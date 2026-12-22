# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Draggable, non-blocking floating panel behavior."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget  # noqa: F401

from solidwriting.ui.mobile_sheet import (
    BottomSheetController,
    compact_mobile_typography,
    dialog_viewport_bounds,
    install_mobile_scroll_handlers,
    is_mobile_viewport,
    polish_surface_buttons,
)
from solidwriting.ui.native_theme import ThemeName

__all__ = [
    "FloatingDialogOptions",
    "HeadDragFilter",
    "center_place",
    "make_floating_dialog",
    "place_rect",
]


def place_rect(
    left: int,
    top: int,
    *,
    width: int,
    viewport_width: int,
    viewport_height: int,
) -> tuple[int, int]:
    """
    Clamps into ``[4, max(4, viewport_width - width - 6)]`` horizontally and
    ``[4, max(4, viewport_height - 44)]`` vertically (the 44px allowance keeps
    the header drag zone on-screen).
    """
    max_left = max(4, viewport_width - width - 6)
    max_top = max(4, viewport_height - 44)
    return (min(max(4, left), max_left), min(max(4, top), max_top))


def center_place(
    *, width: int, height: int, viewport_width: int, viewport_height: int
) -> tuple[int, int]:
    """
    Centers the panel in the usable viewport - a native dialog opens on the
    screen's middle, unlike the web panel's right-aligned default. A panel
    larger than the viewport is clamped to the 4px margin, never negative.
    """
    left = (viewport_width - width) // 2
    top = (viewport_height - height) // 2
    return (max(4, left), max(4, top))


@dataclass(frozen=True, slots=True)
class FloatingDialogOptions:
    """
    ``backdrop`` and ``signal`` are host-side: ``dialog`` is the free-floating
    panel, ``handle`` the drag surface. Supplying ``on_dismiss`` lets a mobile
    viewport turn the panel into a swipe-dismissible bottom sheet.
    """

    dialog: QDialog
    handle: QWidget
    no_drag: tuple[str, ...] = ()
    title: str = ""
    prefix: str = ""
    theme: ThemeName = "light"
    on_dismiss: Callable[[], None] | None = None
    mobile_fullscreen: bool = False


def _viewport_size(widget: QWidget) -> tuple[int, int]:
    """The screen's usable size."""
    screen = widget.screen() or QApplication.primaryScreen()
    if screen is None:  # pragma: no cover - headless Qt always has a screen
        return (1024, 768)
    geo = screen.availableGeometry()
    return (geo.width(), geo.height())


def _no_drag_object_names(no_drag: tuple[str, ...] | None) -> frozenset[str]:
    """Normalize the object names whose subtrees must never start a drag."""
    return frozenset(name.strip() for name in no_drag or () if name.strip())


def _chain(widget: QWidget | None, stop: QWidget) -> list[QWidget]:
    """The parent-chain walk: collect up to and including ``stop``."""
    out: list[QWidget] = []
    cur = widget
    while cur is not None and cur is not stop:
        out.append(cur)
        cur = cur.parentWidget()
    if cur is stop:
        out.append(stop)
    return out


class HeadDragFilter(QObject):
    """
    Installed on the dialog and its handle; presses inside ``handle`` that do
    NOT land on a ``no_drag`` target start a move that is clamped through
    :func:`place_rect` on every mouse-move.
    """

    def __init__(
        self, dialog: QDialog, handle: QWidget, no_drag: tuple[str, ...] | None = None
    ) -> None:
        super().__init__(dialog)
        self._dialog = dialog
        self._handle = handle
        self._no_drag = _no_drag_object_names(no_drag)
        self._offset: QPoint | None = None

    @property
    def dragging(self) -> bool:
        """True while a header drag is in progress (the drag offset is armed)."""
        return self._offset is not None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        etype = event.type()
        if etype == QEvent.Type.MouseButtonPress:
            return self._press(obj, event)  # type: ignore[arg-type]
        if etype == QEvent.Type.MouseMove and self._offset is not None:
            pos = _global_pos(event)  # type: ignore[arg-type]
            if pos is None:
                return False
            target = pos - self._offset
            vw, vh = _viewport_size(self._dialog)
            left, top = place_rect(
                target.x(),
                target.y(),
                width=self._dialog.width(),
                viewport_width=vw,
                viewport_height=vh,
            )
            self._dialog.move(left, top)
            return True
        if etype == QEvent.Type.MouseButtonRelease and self._offset is not None:
            self._offset = None
            # PySide6 does not expose ``QWidget:ungrabMouse``
            # Qt drops the grab itself once this release is delivered, so the
            # explicit ungrab is called only where the binding provides it.
            ungrab = getattr(self._handle, "ungrabMouse", None)
            if ungrab is not None:  # pragma: no cover - depends on the binding
                ungrab()
            return True
        return False

    def _press(self, obj: QObject, event: QEvent) -> bool:
        if not isinstance(event, QMouseEvent) or event.button() != Qt.MouseButton.LeftButton:
            return False
        watched = obj if isinstance(obj, QWidget) else None
        if watched is not None and watched is not self._dialog and not (
            watched is self._handle or self._handle.isAncestorOf(watched)
        ):
            return False
        if bool(self._dialog.property("_swMobileSheet")):
            return False  # a mobile bottom sheet is swiped down, not free-dragged
        # Resolve the press in dialog-local coordinates so events delivered to
        # the handle or a child control hit-test the same target as dialog ones.
        local = self._dialog.mapFromGlobal(event.globalPosition().toPoint())
        child = self._dialog.childAt(local)
        target = _chain(child, self._dialog)
        if not any(w is self._handle or self._handle.isAncestorOf(w) for w in target):
            return False  # press outside the handle - never drags
        for w in target:
            if w.objectName() and w.objectName() in self._no_drag:
                return False  # a ``no_drag`` target hit - the close button etc.
            if w is self._handle:
                break
        self._offset = event.globalPosition().toPoint() - self._dialog.pos()
        self._handle.grabMouse()
        return True


def _global_pos(event: QEvent) -> QPoint | None:
    """``event.globalPosition()`` across PySide6 mouse-event generations."""
    gp = getattr(event, "globalPosition", None)
    if gp is not None:
        return gp().toPoint()
    if isinstance(event, QMouseEvent):  # pragma: no cover - pre-6.4 API
        return event.globalPos()
    return None


def make_floating_dialog(o: FloatingDialogOptions) -> HeadDragFilter:
    o.handle.setProperty("sw-drag-handle", True)
    # The live cursor declaration has no Qt counterpart, so the
    # handle gets Qt's move cursor itself.
    o.handle.setCursor(Qt.CursorShape.SizeAllCursor)
    flt = HeadDragFilter(o.dialog, o.handle, o.no_drag)
    o.dialog.installEventFilter(flt)
    o.handle.installEventFilter(flt)
    if o.on_dismiss is not None and getattr(o.dialog, "_sw_bottom_sheet_controller", None) is None:
        root_layout = o.dialog.layout()
        layout = root_layout if isinstance(root_layout, QVBoxLayout) else None
        controller = BottomSheetController(
            o.dialog,
            prefix=o.prefix or "sw",
            title=o.title,
            theme=o.theme,
            on_dismiss=o.on_dismiss,
            root_layout=layout,
            insert_index=0,
        )
        o.dialog._sw_bottom_sheet_controller = controller  # type: ignore[attr-defined]
        controller.attach_swipe_widget(o.handle, no_drag=o.no_drag)
        bounds = dialog_viewport_bounds(o.dialog)
        if is_mobile_viewport(bounds[2], bounds[3], o.dialog):
            controller.present(bounds, full_screen=o.mobile_fullscreen)
            compact_mobile_typography(o.dialog)
            install_mobile_scroll_handlers(o.dialog)
        polish_surface_buttons(o.dialog)
    return flt
