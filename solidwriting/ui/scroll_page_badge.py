# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Floating page readout shown beside the vertical scrollbar while dragging."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QLabel, QScrollBar, QStyle, QStyleOptionSlider, QWidget

from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.ui_tokens import tokens_for


class ScrollPageBadge(QLabel):
    """A non-interactive pill that follows the scrollbar thumb during a drag."""

    def __init__(self, parent: QWidget, theme: ThemeName = "light") -> None:
        super().__init__(parent)
        self.setObjectName("sw-scroll-page-badge")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hide()
        self.apply_theme(theme)

    def apply_theme(self, theme: ThemeName) -> None:
        tok = tokens_for(theme)
        self.setStyleSheet(
            f"QLabel#sw-scroll-page-badge {{ background: {tok.surface_card};"
            f" color: {tok.ink_primary}; border: 1px solid {tok.border_strong};"
            " border-radius: 10px; padding: 5px 10px; font-weight: 600; }"
        )

    def show_beside(self, text: str, bar: QScrollBar, viewport: QWidget) -> None:
        """Place the badge just left of the thumb and keep it inside the viewport."""
        if not text:
            self.hide()
            return
        self.setText(text)
        self.adjustSize()
        option = QStyleOptionSlider()
        bar.initStyleOption(option)
        slider = bar.style().subControlRect(
            QStyle.ComplexControl.CC_ScrollBar,
            option,
            QStyle.SubControl.SC_ScrollBarSlider,
            bar,
        )
        bar_origin = viewport.mapFromGlobal(bar.mapToGlobal(QPoint(0, 0)))
        thumb_top_left = viewport.mapFromGlobal(bar.mapToGlobal(slider.topLeft()))
        thumb_center_y = thumb_top_left.y() + slider.height() // 2
        gap = 8
        x = bar_origin.x() - self.width() - gap
        x = max(8, min(x, viewport.width() - self.width() - 8))
        y = thumb_center_y - self.height() // 2
        y = max(8, min(y, viewport.height() - self.height() - 8))
        self.move(x, y)
        self.raise_()
        self.show()
