# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Kinetic drag, wheel and touch scrolling shared by mobile scroll containers."""

from __future__ import annotations

from collections.abc import Callable
from math import exp
from time import monotonic
from typing import Final, Literal

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QPointF,
    Qt,
    QTimer,
)
from PySide6.QtGui import QEventPoint, QMouseEvent, QTouchEvent, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QApplication,
    QComboBox,
    QScrollArea,
    QScrollBar,
    QWidget,
)
from shiboken6 import isValid as shiboken_valid

__all__ = [
    "SWIPE_DRAG_THRESHOLD_PX",
    "SWIPE_FLING_FRICTION",
    "SWIPE_MAX_VELOCITY_PX_PER_MS",
    "SWIPE_MIN_FLING_VELOCITY_PX_PER_MS",
    "SWIPE_VELOCITY_IDLE_MS",
    "SWIPE_VELOCITY_WINDOW_MS",
    "WHEEL_SCROLL_DURATION_MS",
    "KineticScrollController",
    "SwipeGestureTracker",
    "fling_distance",
    "fling_duration_ms",
    "fling_target",
]

SWIPE_DRAG_THRESHOLD_PX: Final[float] = 10.0
SWIPE_FLING_FRICTION: Final[float] = 0.945
SWIPE_MAX_VELOCITY_PX_PER_MS: Final[float] = 3.5
SWIPE_MIN_FLING_VELOCITY_PX_PER_MS: Final[float] = 0.08
SWIPE_VELOCITY_WINDOW_MS: Final[float] = 120.0
SWIPE_VELOCITY_IDLE_MS: Final[float] = 90.0
WHEEL_SCROLL_DURATION_MS: Final[int] = 105
_SMOOTH_SCROLL_TAU_MS: Final[float] = 48.0
_SMOOTH_TICK_MS: Final[int] = 8


def _now_ms() -> float:
    """Monotonic millisecond clock used by the gesture tracker."""
    return monotonic() * 1000.0


def fling_distance(
    velocity_px_per_ms: float, *, friction: float = SWIPE_FLING_FRICTION
) -> float:
    """Return coasting distance for a scrollbar velocity with per-frame friction."""
    if velocity_px_per_ms == 0.0:
        return 0.0
    return velocity_px_per_ms * 16.0 / max(0.01, 1.0 - friction)


def fling_target(
    current_value: int,
    scroll_velocity_px_per_ms: float,
    minimum: int,
    maximum: int,
    *,
    friction: float = SWIPE_FLING_FRICTION,
) -> int:
    """Clamp the kinetic end value of a scrollbar for a release velocity."""
    target = round(
        current_value + fling_distance(scroll_velocity_px_per_ms, friction=friction)
    )
    return max(minimum, min(maximum, target))


def fling_duration_ms(velocity_px_per_ms: float, distance_px: float) -> int:
    """Return an animation duration proportional to fling speed/distance."""
    if abs(velocity_px_per_ms) < SWIPE_MIN_FLING_VELOCITY_PX_PER_MS:
        return 0
    return int(max(160.0, min(620.0, 160.0 + abs(distance_px) * 0.9)))


class SwipeGestureTracker:
    """Pure gesture state machine for thresholded tap-vs-drag and fling velocity.

    Coordinates are pixels (global/viewport space) and times are monotonic
    milliseconds. A gesture stays a tap until movement passes ``threshold_px``;
    once dragging, it locks to the dominant enabled axis. An off-axis drag
    still suppresses click activation but reports ``axis is None`` so it does
    not scroll the wrong surface.
    """

    def __init__(
        self,
        *,
        threshold_px: float = SWIPE_DRAG_THRESHOLD_PX,
        max_velocity_px_per_ms: float = SWIPE_MAX_VELOCITY_PX_PER_MS,
        horizontal: bool = True,
        vertical: bool = False,
    ) -> None:
        self.threshold_px = threshold_px
        self.max_velocity_px_per_ms = max_velocity_px_per_ms
        self.horizontal = horizontal
        self.vertical = vertical
        self._origin: tuple[float, float] | None = None
        self._last_pos: tuple[float, float] | None = None
        self._last_ms: float = 0.0
        self._samples: list[tuple[float, float, float]] = []
        self._dragging: bool = False
        self._axis: Literal["horizontal", "vertical"] | None = None

    @property
    def active(self) -> bool:
        """True between a press/touch begin and its release/cancel."""
        return self._origin is not None

    @property
    def dragging(self) -> bool:
        """True once the press moved beyond the tap threshold."""
        return self._dragging

    @property
    def axis(self) -> Literal["horizontal", "vertical"] | None:
        """Locked scroll axis, or None for a drag without a matching axis."""
        return self._axis

    def begin(self, x: float, y: float, now_ms: float) -> None:
        """Start tracking a press/touch gesture at ``(x, y)``."""
        self._origin = (x, y)
        self._last_pos = (x, y)
        self._last_ms = now_ms
        self._samples = [(now_ms, x, y)]
        self._dragging = False
        self._axis = None

    def move(self, x: float, y: float, now_ms: float) -> bool:
        """Update the gesture; returns True once dragging has begun."""
        if self._origin is None:
            return False
        dx = x - self._origin[0]
        dy = y - self._origin[1]
        self._last_pos = (x, y)
        self._last_ms = now_ms
        self._samples.append((now_ms, x, y))
        cutoff = now_ms - SWIPE_VELOCITY_WINDOW_MS
        while len(self._samples) > 2 and self._samples[0][0] < cutoff:
            self._samples.pop(0)
        if not self._dragging:
            if max(abs(dx), abs(dy)) < self.threshold_px:
                return False
            self._dragging = True
            horizontal_ok = self.horizontal and abs(dx) >= self.threshold_px
            vertical_ok = self.vertical and abs(dy) >= self.threshold_px
            if horizontal_ok and vertical_ok:
                self._axis = "horizontal" if abs(dx) >= abs(dy) else "vertical"
            elif horizontal_ok:
                self._axis = (
                    "horizontal"
                    if abs(dx) >= abs(dy) or not self.vertical
                    else None
                )
            elif vertical_ok:
                self._axis = (
                    "vertical" if abs(dy) >= abs(dx) or not self.horizontal else None
                )
            else:
                self._axis = None
        return self._dragging

    def drag_offset(self, x: float, y: float) -> float:
        """Scrollbar value delta for dragging from the origin to ``(x, y)``."""
        if self._origin is None or self._axis is None:
            return 0.0
        if self._axis == "horizontal":
            return -(x - self._origin[0])
        return -(y - self._origin[1])

    def release(self, now_ms: float) -> tuple[float, float, bool]:
        """End the gesture and return (vx, vy, was_dragging) in px/ms."""
        was_dragging = self._dragging
        axis = self._axis
        vx = 0.0
        vy = 0.0
        if (
            was_dragging
            and axis is not None
            and self._last_pos is not None
            and now_ms - self._last_ms <= SWIPE_VELOCITY_IDLE_MS
        ):
            cutoff = now_ms - SWIPE_VELOCITY_WINDOW_MS
            samples = [sample for sample in self._samples if sample[0] >= cutoff]
            if len(samples) >= 2:
                t0, x0, y0 = samples[0]
                t1, x1, y1 = samples[-1]
                dt = t1 - t0
                if dt > 0.0:
                    vx = (x1 - x0) / dt
                    vy = (y1 - y0) / dt
                    if axis == "horizontal":
                        vy = 0.0
                    elif axis == "vertical":
                        vx = 0.0
            magnitude = (vx * vx + vy * vy) ** 0.5
            if magnitude > self.max_velocity_px_per_ms:
                scale = self.max_velocity_px_per_ms / magnitude
                vx *= scale
                vy *= scale
        self.cancel()
        return vx, vy, was_dragging

    def cancel(self) -> None:
        """Abort tracking without producing a fling."""
        self._origin = None
        self._last_pos = None
        self._samples.clear()
        self._dragging = False
        self._axis = None


class KineticScrollController(QObject):
    """Touch/mouse drag, fling momentum and smooth wheel scrolling for a scroll area."""

    def __init__(
        self,
        area: QAbstractScrollArea,
        *,
        horizontal: bool = True,
        vertical: bool = False,
        clock: Callable[[], float] | None = None,
    ) -> None:
        super().__init__(area)
        self._area = area
        self._horizontal = horizontal
        self._vertical = vertical
        self._clock = clock or _now_ms
        self._tracker = SwipeGestureTracker(horizontal=horizontal, vertical=vertical)
        self._start_values = (0, 0)
        self._pressed_widget: QWidget | None = None
        self._button_cancelled = False
        self._touch_id: int | None = None
        self._last_touch_xy: tuple[float, float] | None = None
        self._touch_target: QWidget | None = None
        self._smooth_bar: QScrollBar | None = None
        self._smooth_rem: float = 0.0
        self._smooth_target: int = 0
        self._smooth_last_ms: float = 0.0
        self._coast_bar: QScrollBar | None = None
        self._coast_vel: float = 0.0
        self._coast_accum: float = 0.0
        self._coast_last_ms: float = 0.0
        self._motion_timer = QTimer(self)
        self._motion_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._motion_timer.setInterval(_SMOOTH_TICK_MS)
        self._motion_timer.timeout.connect(self._tick_motion)
        viewport = area.viewport()
        if viewport is not None:
            viewport.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.watch_tree()

    @property
    def _anim(self) -> QTimer | None:
        return self._motion_timer if self._motion_timer.isActive() else None

    @property
    def _anim_target(self) -> int:
        return self._smooth_target

    def _is_nested_scroll_area(self, widget: QWidget) -> bool:
        if widget is self._area:
            return False
        if isinstance(widget, QAbstractScrollArea):
            return True
        parent = widget.parentWidget()
        while parent is not None and parent is not self._area:
            if isinstance(parent, QAbstractScrollArea) and parent is not self._area:
                return True
            parent = parent.parentWidget()
        return False

    def _watch_widget(self, widget: QWidget) -> None:
        if isinstance(widget, QScrollBar):
            return
        if widget is not self._area and self._is_nested_scroll_area(widget):
            return
        if widget.property("_swKineticOwner") == id(self):
            return
        widget.setProperty("_swKineticOwner", id(self))
        widget.installEventFilter(self)

    def _watch_subtree(self, root: QWidget) -> None:
        self._watch_widget(root)
        if root is self._area:
            return
        for child in root.findChildren(QWidget):
            self._watch_widget(child)

    def watch_tree(self) -> None:
        """Install the event filter on the scroll area viewport and content widgets."""
        viewport = self._area.viewport()
        if isinstance(viewport, QWidget):
            self._watch_widget(viewport)
            self._watch_subtree(viewport)
        if isinstance(self._area, QScrollArea):
            inner = self._area.widget()
            if isinstance(inner, QWidget):
                self._watch_widget(inner)
                self._watch_subtree(inner)
                return
        for child in self._area.findChildren(QWidget):
            self._watch_widget(child)

    def _stop_animation(self) -> None:
        self._motion_timer.stop()
        self._smooth_bar = None
        self._smooth_rem = 0.0
        self._coast_bar = None
        self._coast_vel = 0.0
        self._coast_accum = 0.0

    def _tick_motion(self) -> None:
        now = self._clock()
        keep_running = False
        if self._smooth_bar is not None and shiboken_valid(self._smooth_bar):
            bar = self._smooth_bar
            dt = max(1.0, min(64.0, now - self._smooth_last_ms))
            self._smooth_last_ms = now
            if abs(self._smooth_rem) < 0.6:
                step = self._smooth_rem
                self._smooth_rem = 0.0
            else:
                alpha = 1.0 - exp(-dt / _SMOOTH_SCROLL_TAU_MS)
                step = self._smooth_rem * alpha
                self._smooth_rem -= step
            if abs(step) >= 0.5 or self._smooth_rem == 0.0:
                nxt = max(bar.minimum(), min(bar.maximum(), round(bar.value() + step)))
                if nxt == bar.value() and self._smooth_rem != 0.0:
                    nxt = max(
                        bar.minimum(),
                        min(bar.maximum(), bar.value() + (1 if step > 0 else -1)),
                    )
                if nxt == bar.value():
                    self._smooth_rem = 0.0
                else:
                    bar.setValue(nxt)
            if abs(self._smooth_rem) >= 0.5:
                keep_running = True
            else:
                self._smooth_bar = None
                self._smooth_rem = 0.0
        else:
            self._smooth_bar = None
            self._smooth_rem = 0.0

        if self._coast_bar is not None and shiboken_valid(self._coast_bar):
            bar = self._coast_bar
            dt = max(1.0, min(64.0, now - self._coast_last_ms))
            self._coast_last_ms = now
            self._coast_accum += self._coast_vel * dt
            whole = int(round(self._coast_accum))
            if whole:
                self._coast_accum -= whole
                before = bar.value()
                after = max(bar.minimum(), min(bar.maximum(), before + whole))
                bar.setValue(after)
                if after == before:
                    self._coast_vel = 0.0
            decay = SWIPE_FLING_FRICTION ** (dt / 16.0)
            self._coast_vel *= decay
            if abs(self._coast_vel) >= 0.025:
                keep_running = True
            else:
                self._coast_bar = None
                self._coast_vel = 0.0
                self._coast_accum = 0.0
        else:
            self._coast_bar = None
            self._coast_vel = 0.0

        if not keep_running:
            self._motion_timer.stop()

    def finish_animation(self) -> None:
        """Jump an in-flight fling/wheel animation to its end value."""
        smooth_bar = self._smooth_bar
        smooth_target = self._smooth_target
        coast_bar = self._coast_bar
        coast_vel = self._coast_vel
        self._stop_animation()
        if smooth_bar is not None and shiboken_valid(smooth_bar):
            clamped = max(smooth_bar.minimum(), min(smooth_bar.maximum(), int(smooth_target)))
            smooth_bar.setValue(clamped)
        elif coast_bar is not None and shiboken_valid(coast_bar) and abs(coast_vel) > 0.0:
            target = fling_target(
                coast_bar.value(), coast_vel, coast_bar.minimum(), coast_bar.maximum()
            )
            coast_bar.setValue(target)

    def _animate_bar(self, bar: QScrollBar, target: int, *, duration: int) -> bool:
        target = max(bar.minimum(), min(bar.maximum(), int(target)))
        if target == bar.value() or duration <= 0:
            return False
        self._coast_bar = None
        self._coast_vel = 0.0
        self._smooth_bar = bar
        self._smooth_target = target
        self._smooth_rem = float(target - bar.value())
        self._smooth_last_ms = self._clock()
        if not self._motion_timer.isActive():
            from solidwriting.ui.smooth_motion import display_frame_interval_ms

            self._motion_timer.setInterval(display_frame_interval_ms(self._area))
            self._motion_timer.start()
        return True

    def _has_scroll_range(self) -> bool:
        if self._horizontal:
            hbar = self._area.horizontalScrollBar()
            if hbar.maximum() > hbar.minimum():
                return True
        if self._vertical:
            vbar = self._area.verticalScrollBar()
            if vbar.maximum() > vbar.minimum():
                return True
        return False

    def _cancel_gesture(self) -> None:
        if isinstance(self._pressed_widget, QAbstractButton):
            self._pressed_widget.setDown(False)
        self._tracker.cancel()
        self._pressed_widget = None
        self._button_cancelled = False
        self._touch_id = None
        self._last_touch_xy = None
        self._touch_target = None

    def _begin_gesture(self, watched: QObject, x: float, y: float, now_ms: float) -> None:
        self._stop_animation()
        self._tracker.begin(x, y, now_ms)
        self._start_values = (
            self._area.horizontalScrollBar().value(),
            self._area.verticalScrollBar().value(),
        )
        self._pressed_widget = watched if isinstance(watched, QWidget) else None
        self._button_cancelled = False

    def _apply_drag(self, x: float, y: float, now_ms: float) -> tuple[bool, bool]:
        """Update the tracker and scrollbar; returns (dragging, consumed)."""
        dragging = self._tracker.move(x, y, now_ms)
        if not dragging:
            return False, False
        if (
            isinstance(self._pressed_widget, QAbstractButton)
            and not self._button_cancelled
        ):
            self._pressed_widget.setDown(False)
            self._button_cancelled = True
        axis = self._tracker.axis
        if axis is None:
            return True, False
        offset = self._tracker.drag_offset(x, y)
        if axis == "horizontal":
            bar = self._area.horizontalScrollBar()
            start = self._start_values[0]
        else:
            bar = self._area.verticalScrollBar()
            start = self._start_values[1]
        if bar.maximum() <= bar.minimum():
            return True, False
        target = round(start + offset)
        bar.setValue(max(bar.minimum(), min(bar.maximum(), target)))
        return True, True

    def _finish_gesture(self, x: float, y: float, now_ms: float) -> bool:
        """Release the tracker and start a fling when appropriate."""
        if not self._tracker.active:
            return False
        axis = self._tracker.axis
        vx, vy, was_dragging = self._tracker.release(now_ms)
        del x, y
        pressed = self._pressed_widget
        self._pressed_widget = None
        self._button_cancelled = False
        self._touch_id = None
        self._last_touch_xy = None
        if not was_dragging:
            return False
        if isinstance(pressed, QAbstractButton):
            pressed.setDown(False)
        if axis == "horizontal":
            scroll_velocity = -vx
            bar = self._area.horizontalScrollBar()
        elif axis == "vertical":
            scroll_velocity = -vy
            bar = self._area.verticalScrollBar()
        else:
            return True
        if bar.maximum() <= bar.minimum():
            return True
        if abs(scroll_velocity) >= SWIPE_MIN_FLING_VELOCITY_PX_PER_MS:
            target = fling_target(
                bar.value(), scroll_velocity, bar.minimum(), bar.maximum()
            )
            distance = target - bar.value()
            if distance:
                self._smooth_bar = None
                self._smooth_rem = 0.0
                self._coast_bar = bar
                self._coast_vel = scroll_velocity
                self._coast_accum = 0.0
                self._coast_last_ms = self._clock()
                if not self._motion_timer.isActive():
                    from solidwriting.ui.smooth_motion import display_frame_interval_ms

                    self._motion_timer.setInterval(display_frame_interval_ms(self._area))
                    self._motion_timer.start()
        return True

    def _wheel_target(self, event: QWheelEvent) -> tuple[QScrollBar, float] | None:
        pixel = event.pixelDelta()
        angle = event.angleDelta()
        px = float(pixel.x())
        py = float(pixel.y())
        ax = float(angle.x())
        ay = float(angle.y())
        if self._horizontal and not self._vertical:
            delta = (px or py) if (px or py) else 0.90 * (ax or ay)
            if not delta:
                return None
            return self._area.horizontalScrollBar(), delta
        if self._vertical and not self._horizontal:
            delta = py if py else 0.90 * ay
            if not delta:
                return None
            return self._area.verticalScrollBar(), delta
        if not (self._horizontal and self._vertical):
            return None
        hbar = self._area.horizontalScrollBar()
        vbar = self._area.verticalScrollBar()
        can_h = hbar.maximum() > hbar.minimum()
        can_v = vbar.maximum() > vbar.minimum()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        horizontal_delta = px if px else 0.90 * ax
        vertical_delta = py if py else 0.90 * ay
        horizontal_dominant = abs(horizontal_delta) > abs(vertical_delta)
        if (shift or horizontal_dominant) and can_h:
            raw = horizontal_delta or (px or py or 0.90 * (ax or ay))
            return (hbar, raw) if raw else None
        if can_v and vertical_delta:
            return vbar, vertical_delta
        if can_h:
            raw = horizontal_delta or vertical_delta
            return (hbar, raw) if raw else None
        return None

    def _handle_wheel(self, event: QWheelEvent) -> bool:
        picked = self._wheel_target(event)
        if picked is None:
            return False
        bar, delta = picked
        if bar.maximum() <= bar.minimum() or not delta:
            return False
        # Touchpad pixelDelta: apply 1:1 directly without artificial easing lag.
        pixel = event.pixelDelta()
        has_pixel = bool(pixel.x() or pixel.y())
        if has_pixel:
            self._stop_animation()
            before = bar.value()
            after = max(bar.minimum(), min(bar.maximum(), round(before - delta)))
            if after == before:
                return False
            bar.setValue(after)
            event.accept()
            return True
        base = (
            self._smooth_target
            if self._smooth_bar is bar and self._motion_timer.isActive()
            else bar.value()
        )
        target = max(bar.minimum(), min(bar.maximum(), round(base - delta)))
        if target == bar.value() and self._smooth_bar is not bar:
            return False
        if self._animate_bar(bar, target, duration=WHEEL_SCROLL_DURATION_MS):
            event.accept()
            return True
        return False

    def _touch_xy(self, watched: QObject, point: QEventPoint) -> tuple[float, float]:
        gpos = point.globalPosition()
        if gpos.x() != 0.0 or gpos.y() != 0.0:
            return float(gpos.x()), float(gpos.y())
        pos = point.position()
        if pos.x() == 0.0 and pos.y() == 0.0:
            scene = point.scenePosition()
            if scene.x() != 0.0 or scene.y() != 0.0:
                pos = scene
        if isinstance(watched, QWidget):
            gp = watched.mapToGlobal(pos.toPoint())
            return float(gp.x()), float(gp.y())
        return pos.x(), pos.y()

    def _touch_hit(self, x: float, y: float) -> QWidget | None:
        target = QApplication.widgetAt(QPoint(round(x), round(y)))
        if target is None:
            return None
        if target is self._area or self._area.isAncestorOf(target):
            return target
        return None

    def _owning_combo(self, widget: QWidget) -> QComboBox | None:
        cur: QWidget | None = widget
        while cur is not None and cur is not self._area:
            if isinstance(cur, QComboBox):
                return cur
            cur = cur.parentWidget()
        return None

    def _schedule_combo_toggle(self, combo: QComboBox) -> None:
        def _toggle() -> None:
            if not shiboken_valid(combo) or not combo.isEnabled():
                return
            view = combo.view()
            if view is not None and view.isVisible():
                combo.hidePopup()
            else:
                combo.showPopup()

        QTimer.singleShot(0, _toggle)

    def _forward_tap(self, target: QWidget, x: float, y: float) -> None:
        if not shiboken_valid(target):
            return
        local = QPointF(target.mapFromGlobal(QPoint(round(x), round(y))))
        global_pt = QPointF(x, y)
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            local,
            global_pt,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            local,
            global_pt,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(target, press)
        QApplication.sendEvent(target, release)

    def _handle_touch(self, watched: QObject, event: QTouchEvent) -> bool:
        kind = event.type()
        points = list(event.points())
        if kind == QEvent.Type.TouchBegin:
            if not points or not self._has_scroll_range():
                return False
            point = points[0]
            x, y = self._touch_xy(watched, point)
            self._touch_id = point.id()
            self._last_touch_xy = (x, y)
            self._touch_target = self._touch_hit(x, y)
            self._begin_gesture(watched, x, y, self._clock())
            event.accept()
            return True
        if kind == QEvent.Type.TouchUpdate:
            if self._touch_id is None or len(points) != 1:
                return False
            point = points[0]
            x, y = self._touch_xy(watched, point)
            self._last_touch_xy = (x, y)
            dragging, consumed = self._apply_drag(x, y, self._clock())
            if consumed:
                self._touch_target = None
                event.accept()
                return True
            if dragging:
                event.accept()
                return True
            return False
        if kind in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel):
            if self._touch_id is None:
                return False
            if self._last_touch_xy is None:
                self._cancel_gesture()
                return False
            x, y = self._last_touch_xy
            if points:
                x, y = self._touch_xy(watched, points[0])
            target = self._touch_target
            was_dragging = self._tracker.dragging
            consumed = (
                self._finish_gesture(x, y, self._clock())
                if kind == QEvent.Type.TouchEnd
                else False
            )
            if kind == QEvent.Type.TouchCancel:
                self._cancel_gesture()
            elif not was_dragging and target is not None:
                combo = self._owning_combo(target)
                if combo is not None and combo.isEnabled():
                    self._schedule_combo_toggle(combo)
                else:
                    self._forward_tap(target, x, y)
            self._touch_target = None
            event.accept()
            return bool(consumed or kind == QEvent.Type.TouchEnd)
        return False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        kind = event.type()
        if kind == QEvent.Type.ChildAdded and isinstance(watched, QWidget):
            child = getattr(event, "child", lambda: None)()
            if isinstance(child, QWidget):
                self._watch_widget(child)
                if not self._is_nested_scroll_area(child):
                    for sub in child.findChildren(QWidget):
                        self._watch_widget(sub)
            return False
        if kind == QEvent.Type.Wheel and isinstance(event, QWheelEvent):
            return self._handle_wheel(event)
        if kind in (
            QEvent.Type.TouchBegin,
            QEvent.Type.TouchUpdate,
            QEvent.Type.TouchEnd,
            QEvent.Type.TouchCancel,
        ) and isinstance(event, QTouchEvent):
            return self._handle_touch(watched, event)
        if isinstance(event, QMouseEvent):
            if (
                kind == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                gp = event.globalPosition()
                self._begin_gesture(watched, gp.x(), gp.y(), self._clock())
                return False
            if kind == QEvent.Type.MouseMove and self._tracker.active:
                if not (event.buttons() & Qt.MouseButton.LeftButton):
                    self._cancel_gesture()
                    return False
                gp = event.globalPosition()
                _dragging, consumed = self._apply_drag(gp.x(), gp.y(), self._clock())
                if consumed:
                    event.accept()
                    return True
                return False
            if kind == QEvent.Type.MouseButtonRelease and self._tracker.active:
                gp = event.globalPosition()
                consumed = self._finish_gesture(gp.x(), gp.y(), self._clock())
                if consumed:
                    event.accept()
                    return True
                return False
        return False
