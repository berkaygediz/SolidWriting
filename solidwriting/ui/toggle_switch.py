# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared Material 3 expressive toggle switch and crisp SVG checkbox styling."""

from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractButton, QApplication, QSizePolicy, QWidget

from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "MaterialSwitch",
    "checkbox_indicator_qss",
    "checkmark_svg_path",
]


@lru_cache(maxsize=16)
def checkmark_svg_path(stroke_hex: str) -> str:
    """Write a crisp 16x16 SVG checkmark file for Qt QSS ``image: url(...)``."""
    safe = "".join(ch for ch in stroke_hex.lower() if ch in "0123456789abcdef") or "ffffff"
    cache_dir = Path(tempfile.gettempdir()) / "solidwriting_ui_icons"
    cache_dir.mkdir(parents=True, exist_ok=True)
    svg_path = cache_dir / f"check_{safe}.svg"
    content = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16" fill="none">'
        f'<path d="M3.2 8.4L6.4 11.6L12.8 4.8" stroke="#{safe}" '
        'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
        "</svg>"
    )
    try:
        if not svg_path.is_file() or svg_path.read_text(encoding="utf-8") != content:
            svg_path.write_text(content, encoding="utf-8")
    except OSError:
        pass
    return svg_path.as_posix()


def checkbox_indicator_qss(
    theme: ThemeName,
    *,
    scope: str = "",
    size: int = 15,
    radius: int = 3,
) -> str:
    """Return QSS rules giving ``QCheckBox`` indicators a crisp checkmark."""
    tok = tokens_for(theme)
    prefix = f"{scope} " if scope else ""
    check_url = checkmark_svg_path(tok.accent_ink)
    return (
        f"{prefix}QCheckBox::indicator {{ width: {size}px; height: {size}px; "
        f"border: 1.5px solid {tok.border_strong}; border-radius: {radius}px; "
        f"background: {tok.surface_card}; }}"
        f"{prefix}QCheckBox::indicator:hover {{ border-color: {tok.accent_fill}; }}"
        f"{prefix}QCheckBox::indicator:checked {{ background: {tok.accent_fill}; "
        f"border-color: {tok.accent_fill}; image: url({check_url}); }}"
        f"{prefix}QCheckBox::indicator:checked:hover {{ "
        f"background: {tok.accent_hover_fill}; border-color: {tok.accent_hover_fill}; "
        f"image: url({check_url}); }}"
        f"{prefix}QCheckBox::indicator:disabled {{ "
        f"background: {tok.surface_subtle}; border-color: {tok.border_subtle}; }}"
        f"{prefix}QCheckBox::indicator:checked:disabled {{ "
        f"background: {tok.border_strong}; border-color: {tok.border_strong}; "
        f"image: url({check_url}); }}"
    )


class MaterialSwitch(QAbstractButton):
    """Material 3 expressive pill toggle switch with smooth thumb glide."""

    def __init__(
        self,
        theme: ThemeName,
        parent: QWidget | None = None,
        *,
        label: str = "",
        compact: bool = False,
        object_name: str = "sw-set-switch",
    ) -> None:
        super().__init__(parent)
        self._theme: ThemeName = theme
        self._compact = compact
        self._on_color: str | None = None
        self._pos = 0.0
        self._hovered = False
        self._anim: QVariantAnimation | None = None
        self.setObjectName(object_name)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if label:
            self.setText(label)
        self._track_w = 36.0 if compact else 46.0
        self._track_h = 20.0 if compact else 26.0
        self.toggled.connect(self.animate_to)
        if label:
            self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self.setMinimumSize(self.sizeHint())
        else:
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.setFixedSize(self._fixed_dims())

    def _fixed_dims(self) -> QSize:
        if self._compact:
            return QSize(40, 24)
        return QSize(50, 30)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        base = self._fixed_dims()
        text = self.text()
        if not text:
            return base
        text_w = self.fontMetrics().horizontalAdvance(text)
        return QSize(base.width() + 8 + text_w + 4, max(base.height(), 28))

    def set_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        self.update()

    def set_on_color(self, color_hex: str | None) -> None:
        """Override the checked track colour (e.g. semantic green/red status)."""
        if self._on_color == color_hex:
            return
        self._on_color = color_hex
        self.update()

    def on_color_hex(self) -> str | None:
        """Return the active semantic track colour override, if any."""
        return self._on_color

    def set_checked_immediate(self, checked: bool) -> None:
        """Set toggle state immediately without running the glide animation."""
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        with QSignalBlocker(self):
            self.setChecked(checked)
        self._pos = 1.0 if checked else 0.0
        self.setProperty("active", True)
        self.setProperty("aria_checked", "true" if checked else "false")
        self.setProperty("sw_value", "on" if checked else "off")
        self.update()

    def animate_to(self, checked: bool) -> None:
        """Animate the switch thumb smoothly toward ``checked``."""
        self.setProperty("aria_checked", "true" if checked else "false")
        self.setProperty("sw_value", "on" if checked else "off")
        if self._anim is not None:
            self._anim.stop()
            self._anim = None
        target = 1.0 if checked else 0.0
        if (
            not self.isVisible()
            or QApplication.platformName() == "offscreen"
            or abs(self._pos - target) < 0.01
        ):
            self._pos = target
            self.update()
            return
        anim = QVariantAnimation(self)
        anim.setStartValue(self._pos)
        anim.setEndValue(target)
        anim.setDuration(140)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda v: self._set_pos(float(v)))
        anim.finished.connect(lambda: setattr(self, "_anim", None))
        self._anim = anim
        anim.start()

    def _set_pos(self, pos: float) -> None:
        self._pos = pos
        self.update()

    def enterEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self._hovered = True
        self.update()
        super().enterEvent(event)  # type: ignore[arg-type]

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        self._hovered = False
        self.update()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        t = tokens_for(self._theme)
        p = self._pos
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()
        track_w = self._track_w
        track_h = self._track_h
        has_label = bool(self.text())
        tx = 2.0 if has_label else (self.width() - track_w) / 2.0
        ty = (self.height() - track_h) / 2.0
        track_rect = QRectF(tx, ty, track_w, track_h)
        radius = track_h / 2.0

        if self.hasFocus() and enabled:
            painter.setPen(QPen(QColor(t.focus_ring), 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                track_rect.adjusted(-2.0, -2.0, 2.0, 2.0), radius + 2.0, radius + 2.0
            )

        if not enabled:
            track_bg = QColor(t.surface_subtle)
            track_border = QColor(t.border_subtle)
            thumb_color = QColor(t.disabled_ink)
        else:
            off_bg = QColor(t.surface_subtle)
            on_bg = QColor(self._on_color if self._on_color else t.accent_fill)
            track_bg = QColor(
                round(off_bg.red() + (on_bg.red() - off_bg.red()) * p),
                round(off_bg.green() + (on_bg.green() - off_bg.green()) * p),
                round(off_bg.blue() + (on_bg.blue() - off_bg.blue()) * p),
            )
            off_br = QColor(t.border_strong)
            track_border = QColor(
                round(off_br.red() + (on_bg.red() - off_br.red()) * p),
                round(off_br.green() + (on_bg.green() - off_br.green()) * p),
                round(off_br.blue() + (on_bg.blue() - off_br.blue()) * p),
            )
            off_th = QColor(t.ink_muted)
            if self._on_color:
                lum = (0.299 * on_bg.red() + 0.587 * on_bg.green() + 0.114 * on_bg.blue()) / 255.0
                on_th = QColor("#111827" if lum > 0.58 else "#ffffff")
            else:
                on_th = QColor(t.accent_ink)
            thumb_color = QColor(
                round(off_th.red() + (on_th.red() - off_th.red()) * p),
                round(off_th.green() + (on_th.green() - off_th.green()) * p),
                round(off_th.blue() + (on_th.blue() - off_th.blue()) * p),
            )

        painter.setBrush(track_bg)
        painter.setPen(QPen(track_border, 1.6 if p < 0.5 else 1.0))
        painter.drawRoundedRect(track_rect, radius, radius)

        min_d = 11.0 if self._compact else 15.0
        max_d = 15.0 if self._compact else 20.0
        thumb_d = min_d + (max_d - min_d) * p
        if self._hovered and enabled and p < 0.5:
            thumb_d = min_d + 2.0
        if self.isDown() and enabled:
            thumb_d = min(max_d + 2.0, thumb_d + 2.0)
        pad = track_h / 2.0
        start_cx = tx + pad
        end_cx = tx + track_w - pad
        cx = start_cx + (end_cx - start_cx) * p
        cy = ty + track_h / 2.0
        if self._hovered and enabled:
            halo = QColor(t.accent_fill if p > 0.5 else t.ink_primary)
            halo.setAlpha(28)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            halo_r = 10.5 if self._compact else 12.5
            painter.drawEllipse(QPointF(cx, cy), halo_r, halo_r)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(thumb_color)
        painter.drawEllipse(QPointF(cx, cy), thumb_d / 2.0, thumb_d / 2.0)
        if p > 0.65 and enabled:
            s = 0.72 if self._compact else 1.0
            check_pen = QPen(
                QColor(t.accent_fill),
                1.6 if self._compact else 1.8,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(check_pen)
            painter.drawLine(
                QPointF(cx - 3.6 * s, cy + 0.2 * s),
                QPointF(cx - 1.1 * s, cy + 2.7 * s),
            )
            painter.drawLine(
                QPointF(cx - 1.1 * s, cy + 2.7 * s),
                QPointF(cx + 3.8 * s, cy - 2.6 * s),
            )
        if has_label:
            painter.setPen(QColor(t.ink_primary if enabled else t.disabled_ink))
            text_x = tx + track_w + 8.0
            text_rect = QRectF(text_x, 0.0, self.width() - text_x - 2.0, self.height())
            painter.drawText(
                text_rect,
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                self.text(),
            )
        painter.end()
