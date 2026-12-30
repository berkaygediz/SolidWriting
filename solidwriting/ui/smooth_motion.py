# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Display-native high-refresh-rate (60-1000 Hz) motion clock and caret glide."""

from __future__ import annotations

import math
from time import monotonic, perf_counter
from typing import Literal

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget

__all__ = [
    "CaretGlideOverlay",
    "CaretGlideTracker",
    "DisplayClockAnimation",
    "display_frame_interval_ms",
    "display_refresh_hz",
]

_MIN_REFRESH_HZ = 60.0
_MAX_REFRESH_HZ = 1000.0


def display_refresh_hz(widget: QWidget | None = None) -> float:
    """Return the active display's refresh rate clamped to ``[60, 1000]`` Hz."""
    screen = None
    if widget is not None:
        try:
            screen = widget.screen()
        except Exception:  # noqa: BLE001
            screen = None
        if screen is None:
            win = widget.window()
            handle = win.windowHandle() if win is not None else None
            if handle is not None:
                screen = handle.screen()
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    if screen is None:
        return _MIN_REFRESH_HZ
    try:
        hz = float(screen.refreshRate())
    except Exception:  # noqa: BLE001
        return _MIN_REFRESH_HZ
    if not math.isfinite(hz) or hz < _MIN_REFRESH_HZ:
        return _MIN_REFRESH_HZ
    return min(_MAX_REFRESH_HZ, hz)


def display_frame_interval_ms(widget: QWidget | None = None) -> int:
    """Return the integer PreciseTimer interval (ms) matching the display's Hz.

    Uses ``min(8, max(1, floor(1000 / hz)))`` so variable-refresh (VRR/LTPO)
    and 60-120 Hz screens never drop below 125 Hz cadence while 144 / 165 /
    240 / 250 / 360 / 500 / 1000 Hz screens scale down cleanly to 1 ms.
    """
    hz = display_refresh_hz(widget)
    return min(8, max(1, int(math.floor(1000.0 / hz))))


class DisplayClockAnimation(QObject):
    """Wall-clock ``perf_counter`` animator synced to the display's native Hz.

    Replaces Qt's 60 Hz ``QVariantAnimation`` for smooth 60-1000 Hz motion.
    Progress is strictly time-based so duration stays identical across 60 Hz,
    144 Hz, 250 Hz, and 1000 Hz screens regardless of timer jitter.
    """

    valueChanged = Signal(float)
    finished = Signal()

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        target: QWidget | None = None,
        easing: Literal["out_cubic", "out_quart"] = "out_quart",
    ) -> None:
        super().__init__(parent)
        self._target = target
        self._easing: Literal["out_cubic", "out_quart"] = easing
        self._start_val: float = 0.0
        self._end_val: float = 1.0
        self._duration_ms: float = 200.0
        self._started_s: float = 0.0
        self._running: bool = False
        self._pending_defer: bool = False
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def interval_ms(self) -> int:
        return self._timer.interval()

    def setStartValue(self, value: float) -> None:  # noqa: N802 - Qt API parity
        self._start_val = float(value)

    def setEndValue(self, value: float) -> None:  # noqa: N802 - Qt API parity
        self._end_val = float(value)

    def setDuration(self, duration_ms: int) -> None:  # noqa: N802 - Qt API parity
        self._duration_ms = max(1.0, float(duration_ms))

    def set_easing(self, easing: Literal["out_cubic", "out_quart"]) -> None:
        self._easing = easing

    def start(self, *, defer_first_frame: bool = False) -> None:
        """Start animating at the active display's native refresh interval.

        When ``defer_first_frame=True``, ``t0`` is stamped on the next event
        loop turn so synchronous widget construction never steals time from
        the opening frames.
        """
        self._timer.stop()
        self._timer.setInterval(display_frame_interval_ms(self._target))
        self._running = True
        if defer_first_frame:
            self._pending_defer = True
            QTimer.singleShot(0, self._begin_clock)
        else:
            self._pending_defer = False
            self._begin_clock()

    def _begin_clock(self) -> None:
        if not self._running:
            return
        self._pending_defer = False
        self._started_s = perf_counter()
        self._timer.start()

    def stop(self) -> None:
        self._running = False
        self._pending_defer = False
        self._timer.stop()

    def _ease(self, u: float) -> float:
        inv = 1.0 - u
        if self._easing == "out_cubic":
            return 1.0 - (inv * inv * inv)
        return 1.0 - (inv * inv * inv * inv)

    def _tick(self) -> None:
        if not self._running:
            self._timer.stop()
            return
        elapsed_ms = (perf_counter() - self._started_s) * 1000.0
        u = max(0.0, min(1.0, elapsed_ms / self._duration_ms))
        val = self._start_val + (self._end_val - self._start_val) * self._ease(u)
        self.valueChanged.emit(val)
        if u >= 1.0:
            self._running = False
            self._timer.stop()
            self.finished.emit()


class CaretGlideTracker:
    """OutQuart interpolator for caret ``(x, y, height)`` across short keyboard hops."""

    def __init__(self, *, duration_ms: float = 120.0) -> None:
        self._duration_ms = max(1.0, float(duration_ms))
        self._start: tuple[float, float, float] | None = None
        self._target: tuple[float, float, float] | None = None
        self._current: tuple[float, float, float] | None = None
        self._started_ms: float = 0.0
        self._active: bool = False

    @property
    def active(self) -> bool:
        return self._active

    @property
    def current(self) -> tuple[float, float, float] | None:
        return self._current

    def set_target(
        self, x: float, y: float, height: float, now_ms: float | None = None
    ) -> bool:
        """Set a new target caret box; returns True when animation is active.

        Repeating the in-flight target keeps the current interpolation intact
        instead of restarting it from the trailing frame, which otherwise made
        duplicate selection seams visibly stutter.
        """
        target = (float(x), float(y), max(4.0, float(height)))
        if self._current is None:
            self._current = target
            self._target = target
            self._active = False
            return False
        if self._active and self._target is not None:
            if (
                abs(target[0] - self._target[0]) < 0.5
                and abs(target[1] - self._target[1]) < 0.5
                and abs(target[2] - self._target[2]) < 0.5
            ):
                return True
        if (
            abs(target[0] - self._current[0]) < 1.0
            and abs(target[1] - self._current[1]) < 1.0
        ):
            self._current = target
            self._target = target
            self._active = False
            return False
        self._start = self._current
        self._target = target
        self._started_ms = monotonic() * 1000.0 if now_ms is None else float(now_ms)
        self._active = True
        return True

    def advance(self, now_ms: float | None = None) -> tuple[float, float, float] | None:
        """Advance one animation frame and return ``(x, y, height)``."""
        if not self._active or self._start is None or self._target is None:
            return self._current
        t_now = monotonic() * 1000.0 if now_ms is None else float(now_ms)
        u = max(0.0, min(1.0, (t_now - self._started_ms) / self._duration_ms))
        eased = 1.0 - (1.0 - u) ** 4
        sx, sy, sh = self._start
        tx, ty, th = self._target
        self._current = (
            sx + (tx - sx) * eased,
            sy + (ty - sy) * eased,
            sh + (th - sh) * eased,
        )
        if u >= 1.0:
            self._current = self._target
            self._active = False
        return self._current

    def reset(self) -> None:
        self._start = None
        self._target = None
        self._current = None
        self._active = False


class CaretGlideOverlay(QWidget):
    """Lightweight focus-safe viewport overlay rendering smooth caret glide motion."""

    glide_finished = Signal()

    def __init__(self, parent: QWidget | None = None, *, color: str = "#1a73e8") -> None:
        super().__init__(parent)
        self.setObjectName("sw-caret-glide")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._color = QColor(color)
        self.tracker = CaretGlideTracker()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(display_frame_interval_ms(self))
        self._timer.timeout.connect(self._tick)
        self._geometry_cache: tuple[int, int, int, int] | None = None
        self.hide()

    def set_color(self, color: str) -> None:
        c = QColor(color)
        if c.isValid():
            self._color = c
            self.update()

    def glide_to(self, x: float, y: float, height: float) -> bool:
        if self.tracker.set_target(x, y, height):
            self._sync_geometry()
            if self.isHidden():
                self.show()
            self.raise_()
            self._timer.setInterval(display_frame_interval_ms(self))
            if not self._timer.isActive():
                self._timer.start()
            return True
        self._timer.stop()
        self.hide()
        return False

    def clear(self) -> None:
        self._timer.stop()
        self.tracker.reset()
        self._geometry_cache = None
        self.hide()

    def _tick(self) -> None:
        self.tracker.advance()
        self._sync_geometry()
        if not self.tracker.active:
            self._timer.stop()
            self.hide()
            self.glide_finished.emit()

    def _sync_geometry(self) -> None:
        cur = self.tracker.current
        if cur is None:
            return
        x, y, h = cur
        # Match the page item's caret bar: its left edge is mapped scene x
        # minus one display pixel, with a two-pixel bar.
        geometry = (
            round(x - 1.0),
            round(y),
            2,
            max(4, round(h)),
        )
        if geometry != self._geometry_cache:
            self._geometry_cache = geometry
            self.setGeometry(*geometry)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        p = QPainter(self)
        p.fillRect(QRectF(0.0, 0.0, float(self.width()), float(self.height())), self._color)

    def shutdown(self) -> None:
        self.clear()
