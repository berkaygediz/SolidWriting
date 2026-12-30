# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Touch Simulation & Gesture Engine for Phone/Tablet ergonomics (Stage 4).

Provides:
- ``TouchSimulationState``: toggleable touch mode enforcing 44x44px minimum hit targets.
- ``KineticScroller``: 1-finger kinetic scroll inertia with exponential friction damping.
- ``PinchZoomTracker``: 2-finger pinch-to-zoom scale solver clamped to ``[0.25, 4.0]``.
- ``LongPressDetector``: 450ms press-and-hold detector within 8px slop for context menus.
- ``SelectionGrabHandle``: teardrop touch selection grab handle widget.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from typing import Any, Literal, cast

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QTouchEvent
from PySide6.QtWidgets import QAbstractScrollArea, QWidget

__all__ = [
    "KineticScroller",
    "LongPressDetector",
    "PinchZoomTracker",
    "SelectionGrabHandle",
    "TouchSimulationState",
    "TouchViewportController",
]


@dataclass(slots=True)
class TouchSimulationState:
    """Global touch simulation mode configuration."""

    enabled: bool = False
    min_target_px: int = 44
    long_press_ms: int = 450
    slop_px: float = 8.0


class KineticScroller:
    """1-finger touch scroll inertia with exponential damping."""

    def __init__(self, *, friction: float = 0.92, stop_threshold: float = 0.25) -> None:
        self._friction = friction
        self._stop_threshold = stop_threshold
        self._vx = 0.0
        self._vy = 0.0
        self._active = False

    def begin_drag(self) -> None:
        self._vx = 0.0
        self._vy = 0.0
        self._active = False

    def push_delta(self, dx: float, dy: float, dt_ms: float = 16.0) -> None:
        dt = max(1.0, dt_ms)
        inst_vx = (dx / dt) * 16.0
        inst_vy = (dy / dt) * 16.0
        self._vx = self._vx * 0.4 + inst_vx * 0.6
        self._vy = self._vy * 0.4 + inst_vy * 0.6

    def release(self) -> bool:
        speed = math.hypot(self._vx, self._vy)
        self._active = speed > self._stop_threshold
        return self._active

    def step_frame(self, dt_ms: float = 16.0) -> tuple[float, float]:
        """Advance one dt-scaled frame; returns ``(dx, dy)`` scroll delta."""
        if not self._active:
            return (0.0, 0.0)
        scale = max(0.25, min(3.0, dt_ms / 16.0))
        dx, dy = self._vx * scale, self._vy * scale
        decay = self._friction ** scale
        self._vx *= decay
        self._vy *= decay
        if math.hypot(self._vx, self._vy) <= self._stop_threshold:
            self._vx = 0.0
            self._vy = 0.0
            self._active = False
        return (dx, dy)

    @property
    def is_coasting(self) -> bool:
        return self._active


class PinchZoomTracker:
    """2-finger pinch-to-zoom scale tracker."""

    def __init__(self, *, min_zoom: float = 0.25, max_zoom: float = 4.0) -> None:
        self._min_zoom = min_zoom
        self._max_zoom = max_zoom
        self._base_zoom = 1.0
        self._start_dist = 0.0
        self._active = False

    def begin(self, current_zoom: float, finger_distance_px: float) -> None:
        self._base_zoom = max(self._min_zoom, min(self._max_zoom, current_zoom))
        self._start_dist = max(1.0, finger_distance_px)
        self._active = True

    def update(self, finger_distance_px: float) -> float:
        if not self._active:
            return self._base_zoom
        scale = max(1.0, finger_distance_px) / self._start_dist
        return max(self._min_zoom, min(self._max_zoom, self._base_zoom * scale))

    @property
    def active(self) -> bool:
        return self._active

    def end(self) -> None:
        self._active = False


class LongPressDetector:
    """Detects a 450ms stationary touch press within ``slop_px``."""

    def __init__(self, *, threshold_ms: int = 450, slop_px: float = 8.0) -> None:
        self._threshold_ms = threshold_ms
        self._slop_px = slop_px
        self._start_xy: tuple[float, float] | None = None
        self._start_ms: int = 0
        self._triggered: bool = False

    def press(self, x: float, y: float, now_ms: int) -> None:
        self._start_xy = (x, y)
        self._start_ms = now_ms
        self._triggered = False

    def move(self, x: float, y: float) -> None:
        if self._start_xy is None:
            return
        if math.hypot(x - self._start_xy[0], y - self._start_xy[1]) > self._slop_px:
            self._start_xy = None

    def check(self, now_ms: int) -> bool:
        if self._start_xy is None or self._triggered:
            return False
        if now_ms - self._start_ms >= self._threshold_ms:
            self._triggered = True
            return True
        return False

    def release(self) -> None:
        self._start_xy = None
        self._triggered = False

    @property
    def is_armed(self) -> bool:
        return self._start_xy is not None and not self._triggered


class SelectionGrabHandle(QWidget):
    """Teardrop selection grab handle with 44x44px touch hit target."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        accent: str = "#1a73e8",
        which: Literal["start", "end"] = "start",
        on_drag: Callable[[Literal["start", "end"], QPoint], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._accent = accent
        self._which: Literal["start", "end"] = which
        self._on_drag = on_drag
        self._dragging = False
        self.setObjectName("touch-selection-handle")
        self.setFixedSize(44, 44)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.hide()

    def _emit_drag(self, local_pos: QPoint) -> None:
        if self._on_drag is None:
            return
        vp_pos = self.mapToParent(local_pos)
        self._on_drag(self._which, vp_pos)

    def event(self, event: QEvent) -> bool:
        etype = event.type()
        if etype in (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd):
            te = cast(QTouchEvent, event)
            pts = list(te.points())
            if etype == QEvent.Type.TouchEnd:
                self._dragging = False
                event.accept()
                return True
            if pts:
                self._dragging = True
                pt = _point_xy(pts[0])
                self._emit_drag(QPoint(round(pt.x()), round(pt.y())))
                event.accept()
                return True
        return super().event(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._emit_drag(event.position().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            self._emit_drag(event.position().toPoint())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        cx = self.width() / 2.0
        path.moveTo(QPointF(cx, 6.0))
        path.quadTo(QPointF(cx + 12.0, 20.0), QPointF(cx, 32.0))
        path.quadTo(QPointF(cx - 12.0, 20.0), QPointF(cx, 6.0))
        p.fillPath(path, QColor(self._accent))


def _point_xy(pt: Any) -> QPointF:
    pos = pt.position()
    if pos.x() == 0.0 and pos.y() == 0.0:
        scene_pos = pt.scenePosition()
        if scene_pos.x() != 0.0 or scene_pos.y() != 0.0:
            return cast(QPointF, scene_pos)
    return cast(QPointF, pos)


class TouchViewportController(QObject):
    """Wires live 1-finger kinetic scroll, 2-finger pinch zoom, long-press context menu,
    and 44x44px teardrop selection grab handles onto a QAbstractScrollArea viewport."""

    def __init__(
        self,
        view: QAbstractScrollArea,
        *,
        get_zoom: Callable[[], float],
        on_zoom: Callable[[float], None],
        on_long_press: Callable[[QPoint], None] | None = None,
        on_tap: Callable[[QPoint], None] | None = None,
        on_double_tap: Callable[[QPoint], None] | None = None,
        on_handle_drag: Callable[[Literal["start", "end"], QPoint], None] | None = None,
        on_object_drag_begin: Callable[[QPoint], bool] | None = None,
        on_object_drag_move: Callable[[QPoint], None] | None = None,
        on_object_drag_end: Callable[[QPoint], None] | None = None,
    ) -> None:
        vp = view.viewport()
        super().__init__(vp)
        self._view = view
        self._get_zoom = get_zoom
        self._on_zoom = on_zoom
        self._on_long_press = on_long_press
        self._on_tap = on_tap
        self._on_double_tap = on_double_tap
        self._on_object_drag_begin = on_object_drag_begin
        self._on_object_drag_move = on_object_drag_move
        self._on_object_drag_end = on_object_drag_end
        self._object_drag_active = False
        self.state = TouchSimulationState()
        self.scroller = KineticScroller()
        self.pinch = PinchZoomTracker()
        self.long_press = LongPressDetector(
            threshold_ms=self.state.long_press_ms,
            slop_px=self.state.slop_px,
        )
        self.start_handle = SelectionGrabHandle(vp, which="start", on_drag=on_handle_drag)
        self.end_handle = SelectionGrabHandle(vp, which="end", on_drag=on_handle_drag)
        self._pinching = False
        self._moved = False
        self._long_press_fired = False
        self._last_pt: tuple[float, float] | None = None
        self._scroll_rem_x = 0.0
        self._scroll_rem_y = 0.0
        self._last_ms = 0
        self._press_pos = QPoint()
        self._last_tap_ms = 0
        self._last_tap_pos: QPoint | None = None

        self._coast_timer = QTimer(self)
        self._coast_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._coast_timer.setInterval(8)
        self._coast_timer.timeout.connect(self._on_coast_tick)
        self._coast_last_ts = 0.0

        self._long_press_timer = QTimer(self)
        self._long_press_timer.setSingleShot(True)
        self._long_press_timer.timeout.connect(self._on_long_press_timeout)

    def _effective_slop_px(self) -> float:
        """Scale touch drag slop by device pixel ratio so taps stay reliable on HiDPI."""
        dpr = max(1.0, float(self._view.devicePixelRatioF()))
        return max(self.state.slop_px, 10.0 * dpr)

    def _effective_double_tap_px(self) -> float:
        dpr = max(1.0, float(self._view.devicePixelRatioF()))
        return max(36.0, 24.0 * dpr)

    def _scroll_by(self, dx: float, dy: float) -> None:
        hbar = self._view.horizontalScrollBar()
        vbar = self._view.verticalScrollBar()
        self._scroll_rem_x += dx
        self._scroll_rem_y += dy
        step_x = int(self._scroll_rem_x)
        step_y = int(self._scroll_rem_y)
        if step_x != 0 and hbar is not None:
            hbar.setValue(hbar.value() + step_x)
            self._scroll_rem_x -= step_x
        if step_y != 0 and vbar is not None:
            vbar.setValue(vbar.value() + step_y)
            self._scroll_rem_y -= step_y

    def _on_coast_tick(self) -> None:
        if not self.scroller.is_coasting:
            self._coast_last_ts = 0.0
            self._coast_timer.stop()
            return
        now = monotonic()
        dt_ms = (
            8.0
            if self._coast_last_ts <= 0.0
            else max(1.0, min(48.0, (now - self._coast_last_ts) * 1000.0))
        )
        self._coast_last_ts = now
        dx, dy = self.scroller.step_frame(dt_ms)
        self._scroll_by(dx, dy)
        if not self.scroller.is_coasting:
            self._coast_last_ts = 0.0
            self._coast_timer.stop()

    def _on_long_press_timeout(self) -> None:
        now_ms = int(monotonic() * 1000)
        if self.long_press.check(now_ms) and self._on_long_press is not None:
            self._long_press_fired = True
            self.scroller.begin_drag()
            self._coast_timer.stop()
            self._on_long_press(self._press_pos)

    def handle_event(self, event: QEvent) -> bool:
        """Process Qt touch events on the viewport. Returns True when handled."""
        etype = event.type()
        if etype not in (
            QEvent.Type.TouchBegin,
            QEvent.Type.TouchUpdate,
            QEvent.Type.TouchEnd,
            QEvent.Type.TouchCancel,
        ):
            return False
        te = cast(QTouchEvent, event)
        pts = list(te.points())

        if etype in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel) and len(pts) <= 1:
            self._long_press_timer.stop()
            self.long_press.release()
            self._last_pt = None
            if self._object_drag_active:
                self._object_drag_active = False
                end_pos = (
                    QPoint(round(_point_xy(pts[0]).x()), round(_point_xy(pts[0]).y()))
                    if pts
                    else QPoint(self._press_pos)
                )
                if self._on_object_drag_end is not None:
                    self._on_object_drag_end(end_pos)
                event.accept()
                return True
            was_pinching = self._pinching
            if self._pinching:
                self.pinch.end()
                self._pinching = False
            elif self._moved and self.scroller.release():
                from solidwriting.ui.smooth_motion import display_frame_interval_ms

                self._coast_timer.setInterval(display_frame_interval_ms(self._view))
                self._coast_timer.start()
            elif (
                etype == QEvent.Type.TouchEnd
                and not was_pinching
                and not self._moved
                and not self._long_press_fired
            ):
                now_ms = int(monotonic() * 1000)
                prev = self._last_tap_pos
                is_double = (
                    prev is not None
                    and (now_ms - self._last_tap_ms) <= 380
                    and math.hypot(self._press_pos.x() - prev.x(), self._press_pos.y() - prev.y())
                    <= self._effective_double_tap_px()
                )
                if is_double and self._on_double_tap is not None:
                    self._last_tap_ms = 0
                    self._last_tap_pos = None
                    self._on_double_tap(QPoint(self._press_pos))
                else:
                    self._last_tap_ms = now_ms
                    self._last_tap_pos = QPoint(self._press_pos)
                    if self._on_tap is not None:
                        self._on_tap(QPoint(self._press_pos))
            event.accept()
            return True

        if len(pts) >= 2:
            self._long_press_timer.stop()
            self.long_press.release()
            self._last_pt = None
            self._moved = True
            p0 = _point_xy(pts[0])
            p1 = _point_xy(pts[1])
            dist = math.hypot(p1.x() - p0.x(), p1.y() - p0.y())
            if not self._pinching or etype == QEvent.Type.TouchBegin:
                self._coast_timer.stop()
                self.scroller.begin_drag()
                self.pinch.begin(self._get_zoom(), dist)
                self._pinching = True
            elif etype == QEvent.Type.TouchUpdate:
                new_zoom = self.pinch.update(dist)
                self._on_zoom(new_zoom)
            event.accept()
            return True

        if len(pts) == 1:
            pos = _point_xy(pts[0])
            if self._pinching:
                self.pinch.end()
                self._pinching = False
            if etype == QEvent.Type.TouchBegin:
                self._coast_timer.stop()
                self.scroller.begin_drag()
                self._moved = False
                self._long_press_fired = False
                self._object_drag_active = False
                self._scroll_rem_x = 0.0
                self._scroll_rem_y = 0.0
                self._last_pt = (pos.x(), pos.y())
                self._last_ms = int(monotonic() * 1000)
                self._press_pos = QPoint(round(pos.x()), round(pos.y()))
                if (
                    self._on_object_drag_begin is not None
                    and self._on_object_drag_begin(QPoint(self._press_pos))
                ):
                    self._object_drag_active = True
                    event.accept()
                    return True
                self.long_press._slop_px = self._effective_slop_px()
                self.long_press.press(pos.x(), pos.y(), self._last_ms)
                self._long_press_timer.start(self.state.long_press_ms)
            elif etype == QEvent.Type.TouchUpdate:
                if self._object_drag_active:
                    if self._on_object_drag_move is not None:
                        self._on_object_drag_move(QPoint(round(pos.x()), round(pos.y())))
                    self._last_pt = (pos.x(), pos.y())
                    event.accept()
                    return True
                now_ms = int(monotonic() * 1000)
                self.long_press.move(pos.x(), pos.y())
                if (
                    not self._moved
                    and math.hypot(pos.x() - self._press_pos.x(), pos.y() - self._press_pos.y())
                    > self._effective_slop_px()
                ):
                    self._moved = True
                if self._long_press_timer.isActive() and not self.long_press.is_armed:
                    self._long_press_timer.stop()
                if self._moved and self._last_pt is not None:
                    dx = pos.x() - self._last_pt[0]
                    dy = pos.y() - self._last_pt[1]
                    dt = max(1.0, float(now_ms - self._last_ms))
                    self.scroller.push_delta(-dx, -dy, dt)
                    self._scroll_by(-dx, -dy)
                self._last_pt = (pos.x(), pos.y())
                self._last_ms = now_ms
            event.accept()
            return True
        return False

    def sync_selection_handles(
        self,
        start_xy: tuple[float, float] | None,
        end_xy: tuple[float, float] | None,
        *,
        visible: bool,
    ) -> None:
        """Position or hide 44x44px teardrop grab handles for active touch selections."""
        if not (visible and self.state.enabled) or start_xy is None or end_xy is None:
            self.start_handle.hide()
            self.end_handle.hide()
            return
        vp = self._view.viewport()
        vw = max(44, vp.width())
        vh = max(44, vp.height())
        for handle, (x, y) in ((self.start_handle, start_xy), (self.end_handle, end_xy)):
            hx = max(0, min(vw - handle.width(), round(x - handle.width() / 2.0)))
            hy = max(0, min(vh - handle.height(), round(y)))
            handle.move(hx, hy)
            handle.show()
            handle.raise_()

    def shutdown(self) -> None:
        self._coast_timer.stop()
        self._long_press_timer.stop()
        self.start_handle.hide()
        self.end_handle.hide()
