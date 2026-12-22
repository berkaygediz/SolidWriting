# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Responsive, theme-aware progress dialog for document open and background PDF export."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.ui_tokens import (
    FONT_BODY,
    FONT_CAPTION,
    FONT_HEADING,
    RADIUS_MD,
    SPACE_MD,
    SPACE_SM,
    tokens_for,
)

__all__ = ["BusyProgressDialog"]


class BusyProgressDialog(QDialog):
    """Compact modal progress card clamped to fit phone and desktop viewports."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        title: str = "",
        subtitle: str = "",
        theme: ThemeName = "light",
    ) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint,
        )
        self.setObjectName("sw-busy-progress-dialog")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._theme: ThemeName = theme

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._card = QFrame(self)
        self._card.setObjectName("sw-busy-progress-card")
        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(SPACE_MD + 2, SPACE_MD, SPACE_MD + 2, SPACE_MD)
        lay.setSpacing(SPACE_SM)

        self._title_lbl = QLabel(title, self._card)
        self._title_lbl.setObjectName("sw-busy-progress-title")
        self._title_lbl.setWordWrap(True)
        lay.addWidget(self._title_lbl)

        self._subtitle_lbl = QLabel(subtitle, self._card)
        self._subtitle_lbl.setObjectName("sw-busy-progress-subtitle")
        self._subtitle_lbl.setWordWrap(True)
        lay.addWidget(self._subtitle_lbl)

        self._bar = QProgressBar(self._card)
        self._bar.setObjectName("sw-busy-progress-bar")
        self._bar.setTextVisible(False)
        self._bar.setRange(0, 0)
        self._bar.setFixedHeight(7)
        lay.addWidget(self._bar)

        self._stage_lbl = QLabel("", self._card)
        self._stage_lbl.setObjectName("sw-busy-progress-stage")
        self._stage_lbl.setWordWrap(True)
        self._stage_lbl.setVisible(False)
        lay.addWidget(self._stage_lbl)

        outer.addWidget(self._card)
        self.apply_theme(theme)
        self._clamp_and_center()

    def setWindowTitle(self, title: str) -> None:  # noqa: N802
        super().setWindowTitle(title)
        self._title_lbl.setText(title)

    def setLabelText(self, text: str) -> None:  # noqa: N802
        self._subtitle_lbl.setText(text)
        self._clamp_and_center()

    def labelText(self) -> str:  # noqa: N802
        return self._subtitle_lbl.text()

    def set_stage_text(self, text: str) -> None:
        self._stage_lbl.setText(text)
        self._stage_lbl.setVisible(bool(text))
        self._clamp_and_center()

    def setRange(self, minimum: int, maximum: int) -> None:  # noqa: N802
        self._bar.setRange(minimum, maximum)

    def setValue(self, value: int) -> None:  # noqa: N802
        self._bar.setValue(value)

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        tk = tokens_for(theme)
        self._card.setStyleSheet(
            f"QFrame#sw-busy-progress-card {{"
            f"  background-color: {tk.surface_card};"
            f"  border: 1px solid {tk.border_strong};"
            f"  border-radius: {RADIUS_MD}px;"
            f"}}"
            f"QLabel#sw-busy-progress-title {{"
            f"  color: {tk.ink_primary};"
            f"  font-size: {FONT_HEADING}px;"
            f"  font-weight: 600;"
            f"  background: transparent;"
            f"}}"
            f"QLabel#sw-busy-progress-subtitle {{"
            f"  color: {tk.ink_primary};"
            f"  font-size: {FONT_BODY}px;"
            f"  background: transparent;"
            f"}}"
            f"QLabel#sw-busy-progress-stage {{"
            f"  color: {tk.ink_muted};"
            f"  font-size: {FONT_CAPTION}px;"
            f"  background: transparent;"
            f"}}"
            f"QProgressBar#sw-busy-progress-bar {{"
            f"  background-color: {tk.surface_subtle};"
            f"  border: none;"
            f"  border-radius: 3px;"
            f"}}"
            f"QProgressBar#sw-busy-progress-bar::chunk {{"
            f"  background-color: {tk.accent_fill};"
            f"  border-radius: 3px;"
            f"}}"
        )

    def _clamp_and_center(self) -> None:
        host = self.parentWidget()
        if host is not None and host.width() > 0:
            w = min(380, max(220, host.width() - 32))
        else:
            w = 340
        self.setFixedWidth(w)
        self.adjustSize()
        if host is not None and host.isVisible():
            center = host.mapToGlobal(host.rect().center())
            self.move(center.x() - self.width() // 2, center.y() - self.height() // 2)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._clamp_and_center()
