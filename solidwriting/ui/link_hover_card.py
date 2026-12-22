# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Anchored hover card for hyperlink targets."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPaintEvent, QPalette, QPen
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QVBoxLayout, QWidget

__all__ = ["LinkHoverCard"]

#: Longest URL the card paints before eliding with an ellipsis.
_MAX_URL_PX = 420


class LinkHoverCard(QFrame):
    """Small anchored popup showing a link's target + the open hint."""

    def __init__(self, parent: QWidget, delay_ms: int = 350) -> None:
        super().__init__(parent)
        # Frameless ToolTip window: no task-bar entry, Qt owns stacking and
        # auto-close; viewport-local coordinates via the widget parent.
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.ToolTip)
        self._delay_ms = delay_ms
        self._url = ""
        self._pending: tuple[float, float] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(max(delay_ms, 0))
        self._timer.timeout.connect(self._show_pending)

        palette = QApplication.palette()
        self._fg = palette.color(QPalette.ColorRole.ToolTipText)
        self._bg = palette.color(QPalette.ColorRole.ToolTipBase)
        self.setContentsMargins(10, 6, 10, 6)

        self._url_label = QLabel(self)
        url_palette = self._url_label.palette()
        url_palette.setColor(QPalette.ColorRole.WindowText, self._fg)
        self._url_label.setPalette(url_palette)
        self._hint_label = QLabel("CTRL+Click", self)
        hint_palette = self._hint_label.palette()
        hint_fg = QColor(self._fg)
        hint_fg.setAlpha(175)
        hint_palette.setColor(QPalette.ColorRole.WindowText, hint_fg)
        self._hint_label.setPalette(hint_palette)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self._url_label)
        layout.addWidget(self._hint_label)
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt signature)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4.0, 4.0)
        painter.fillPath(path, self._bg)
        border = QColor(self._fg)
        border.setAlpha(0x40)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)
        painter.end()
        super().paintEvent(event)

    # -- public API ---------------------------------------------------------

    def set_link(self, url: str, client_x: float, client_y: float) -> None:
        """Show (or reposition) the card for ``url`` at viewport coords."""
        if not url:
            self.clear()
            return
        if url != self._url:
            self._url = url
            fm = QFontMetrics(self._url_label.font())
            text = fm.elidedText(
                f"Link: {url}", Qt.TextElideMode.ElideRight, _MAX_URL_PX
            )
            self._url_label.setText(text)
            self._url_label.setToolTip(url)
        if not self.isVisible():
            if self._delay_ms > 0:
                self._pending = (client_x, client_y)
                self._timer.start()
            else:
                self._place_and_show(client_x, client_y)
        else:
            self._place_and_show(client_x, client_y)

    def clear(self) -> None:
        """Hide the card and cancel any pending show."""
        self._timer.stop()
        self._pending = None
        self.hide()

    # -- internals ----------------------------------------------------------

    def _show_pending(self) -> None:
        if self._pending is not None:
            x, y = self._pending
            self._pending = None
            self._place_and_show(x, y)

    def _place_and_show(self, client_x: float, client_y: float) -> None:
        self.adjustSize()
        parent = self.parentWidget()
        max_x = max(parent.width() - self.width() - 4, 4) if parent else 4
        max_y = max(parent.height() - self.height() - 4, 4) if parent else 4
        x = min(max(int(client_x) + 16, 4), max_x)
        y = min(max(int(client_y) + 22, 4), max_y)
        if parent is not None and self.isWindow():
            self.move(parent.mapToGlobal(QPoint(x, y)))
        else:
            self.move(x, y)
        self.show()
        self.raise_()
