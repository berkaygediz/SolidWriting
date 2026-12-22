# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""60 FPS smooth caret glide interpolation overlay."""

from __future__ import annotations

from time import monotonic

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget

__all__ = ["CaretGlideOverlay", "CaretGlideTracker"]


class CaretGlideTracker:
    """OutCubic interpolator for caret ``(x, y, height)`` across short keyboard hops."""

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
        eased = 1.0 - (1.0 - u) ** 3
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
        self._timer.setInterval(16)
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
