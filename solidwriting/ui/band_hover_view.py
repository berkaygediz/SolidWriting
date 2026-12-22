# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Qt view for the header and footer band hover affordance."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPalette, QPen, QRegion
from PySide6.QtWidgets import QGraphicsItem, QLabel, QPushButton, QWidget

from solidwriting.input.band_hover_controller import (
    ACCENT,
    BUTTON_TEXT,
    BandButtonEvent,
    BandHoverController,
)
from solidwriting.ui.scene import PaintView

__all__ = ["QtBandHoverView"]


class _ChipButton(QPushButton):
    """Edit chip: rounded white fill with an accent outline, no stylesheet."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt signature)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 2.0, 2.0)
        painter.fillPath(path, QColor("#ffffff"))
        painter.setPen(QPen(QColor(ACCENT), 1.0))
        painter.drawPath(path)
        painter.end()
        super().paintEvent(event)


class QtBandHoverView(QWidget):
    """The ``BandHoverView`` protocol in Qt (one widget per editor).

    ``mount`` stores the ``PageHostAdapter`` the controller passed (its
    ``page_item`` is the scene parent path); ``set_box`` receives ZOOMED page
    px and re-derives viewport coordinates from the page item each time, so a
    scrolled/zoomed page repositions on the next ``show`` (the host hides the
    controller on scroll so the dedupe key cannot pin stale geometry).
    """

    def __init__(self, view: PaintView) -> None:
        super().__init__(view.viewport())
        self._view = view
        self._page_item: QGraphicsItem | None = None
        # Zoomed page-local box from the last set_box (size == viewport px).
        self._left = self._top = self._width = self._height = 0.0
        self._label_is_top = True
        self._button_is_bottom = True
        self._controller: BandHoverController | None = None

        self._label = QLabel(self)
        self._label.setAutoFillBackground(True)
        label_palette = self._label.palette()
        label_palette.setColor(QPalette.ColorRole.Window, QColor(ACCENT))
        label_palette.setColor(QPalette.ColorRole.WindowText, QColor("#ffffff"))
        self._label.setPalette(label_palette)
        self._label.setContentsMargins(6, 1, 6, 1)
        label_font = self._label.font()
        label_font.setPixelSize(11)
        self._label.setFont(label_font)
        self._button = _ChipButton(BUTTON_TEXT, self)
        self._button.setFlat(True)
        self._button.setCursor(Qt.CursorShape.PointingHandCursor)
        button_palette = self._button.palette()
        button_palette.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
        button_palette.setColor(QPalette.ColorRole.ButtonText, QColor(ACCENT))
        self._button.setPalette(button_palette)
        self._button.setContentsMargins(8, 1, 8, 1)
        button_font = self._button.font()
        button_font.setPixelSize(11)
        self._button.setFont(button_font)
        self._label.hide()
        self._button.pressed.connect(self._on_button_pressed)
        self._button.clicked.connect(self._on_button_clicked)
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt signature)
        del event
        # The canvas renderer draws the full-page-width band boundary cleanly.

    def bind_controller(self, controller: BandHoverController) -> None:
        """Wire the button back into the controller (creation is circular)."""
        self._controller = controller

    # ---- BandHoverView protocol ------------------------------------------------

    def mount(self, host: object) -> None:
        """Remember the page host; ``set_box`` maps through its item."""
        page_item = getattr(host, "page_item", None)
        self._page_item = page_item if isinstance(page_item, QGraphicsItem) else None

    def set_visible(self, visible: bool) -> None:
        self.setVisible(visible)
        if visible:
            self.raise_()

    def set_box(self, left: float, top: float, width: float, height: float) -> None:
        """Reposition: controller args are ZOOMED page px (page-local)."""
        self._left, self._top, self._width, self._height = left, top, width, height
        self._place()

    def set_label(self, text: str) -> None:
        self._label.setText(text)
        self._label.setVisible(bool(text))
        self._place_children()

    def set_label_edge(self, edge: str, radius: str) -> None:
        """``edge`` is the top value (``"-1px"`` pinned, ``"auto"`` flows).

        ``radius`` (the quadrant pair) is cosmetic - Qt rounds the label
        chip's corners alike - so it is accepted and dropped.
        """
        del radius
        self._label_is_top = edge == "-1px"
        self._place_children()

    def set_button_edge(self, top: str, bottom: str) -> None:
        del top
        self._button_is_bottom = bottom != "auto"
        self._place_children()

    def dispose(self) -> None:
        """Editor teardown (``controller.destroy``): drop refs + hide."""
        self._page_item = None
        self._controller = None
        self.hide()

    # ---- internals ---------------------------------------------------------------

    def _place(self) -> None:
        """Zoomed page-local box → viewport coords via the page item."""
        item = self._page_item
        if item is None:
            return
        zoom = self._view.zoom or 1.0
        # PageItem local coords are DOCUMENT px (the scene applies the zoom
        # transform) - the same mapping _CoSelectItem.place uses backwards.
        scene_pt = item.mapToScene(QPointF(self._left / zoom, self._top / zoom))
        top_left = self._view.mapFromScene(scene_pt)
        self.move(top_left.x(), top_left.y())
        self.resize(max(1, round(self._width)), max(1, round(self._height)))
        self._place_children()

    def _place_children(self) -> None:
        """Place the compact Edit chip cleanly without a corner label."""
        margin = 12
        button_sz = self._button.sizeHint()
        button_w = max(42, button_sz.width() + 4)
        button_h = max(20, button_sz.height())
        row_y = (
            max(2, self.height() - button_h - 4)
            if self._label_is_top
            else 4
        )
        button_x = max(4, self.width() - button_w - margin)
        self._button.move(button_x, row_y)
        self._button.resize(button_w, button_h)
        # Keep only the small Edit button interactive so hovering the band
        # never triggers viewport Leave -> hide -> MouseMove thrashing.
        self.setMask(QRegion(self._button.geometry()))

    def _on_button_pressed(self) -> None:
        if self._controller is not None:
            self._controller.on_button_down(BandButtonEvent())

    def _on_button_clicked(self) -> None:
        if self._controller is not None:
            self._controller.on_button_click(BandButtonEvent())
