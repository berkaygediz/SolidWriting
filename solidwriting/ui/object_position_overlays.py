# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""On-canvas visual positioning overlays for images and shapes (Stage 2).

Provides four focus-safe, Light/Dark-aware overlay components mounted through existing
view/viewport seams without modifying the core canvas paint pipeline:
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsItem,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from solidwriting.layout.alignment_guides import EqualSpacingIndicator, GuideLine
from solidwriting.ui.icons import ICONS
from solidwriting.ui.native_theme import palette_with, resolve_theme_name
from solidwriting.ui.ribbon_widgets import set_control_icon
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "LayoutOptionsFlyout",
    "LiveDimensionHud",
    "ParagraphAnchorOverlayItem",
    "SmartGuidesOverlayItem",
    "WRAP_MODES",
]

WRAP_MODES: Final[tuple[tuple[str, str, str], ...]] = (
    ("inline", "In Line with Text", "wrapInline"),
    ("square", "Square", "wrapSquare"),
    ("tight", "Tight", "wrapSquare"),
    ("through", "Through", "wrapSquare"),
    ("topBottom", "Top and Bottom", "wrapInline"),
    ("behind", "Behind Text", "behindText"),
    ("inFront", "In Front of Text", "inFrontText"),
)

_GUIDE_COLORS: Final[dict[str, str]] = {
    "page_center": "#e91e63",
    "object": "#e91e63",
    "margin": "#00acc1",
    "column": "#00acc1",
    "paragraph": "#4b5563",
    "equal_spacing": "#f59e0b",
}


class SmartGuidesOverlayItem(QGraphicsItem):
    """QGraphicsItem painting active smart guides & equal-spacing cues."""

    def __init__(self, zoom: Callable[[], float]) -> None:
        super().__init__()
        self._zoom = zoom
        self._guides: tuple[GuideLine, ...] = ()
        self._spacing: tuple[EqualSpacingIndicator, ...] = ()
        self._bounds = QRectF(0.0, 0.0, 816.0, 1056.0)
        self.setZValue(3.5)
        self.setVisible(False)

    def set_guides(
        self,
        parent_page: QGraphicsItem | None,
        page_w: float,
        page_h: float,
        guides: tuple[GuideLine, ...],
        spacing: tuple[EqualSpacingIndicator, ...] = (),
    ) -> None:
        """Mount on ``parent_page`` and repaint active guide lines."""
        if parent_page is None or (not guides and not spacing):
            self.clear_guides()
            return
        if self.parentItem() is not parent_page:
            self.setParentItem(parent_page)
        self.prepareGeometryChange()
        self._bounds = QRectF(0.0, 0.0, page_w, page_h)
        self._guides = guides
        self._spacing = spacing
        self.setVisible(True)
        self.update()

    def clear_guides(self) -> None:
        if not self._guides and not self._spacing and not self.isVisible():
            return
        self.prepareGeometryChange()
        self._guides = ()
        self._spacing = ()
        self.setVisible(False)
        self.update()

    @property
    def active_guides(self) -> tuple[GuideLine, ...]:
        return self._guides

    @property
    def active_spacing(self) -> tuple[EqualSpacingIndicator, ...]:
        return self._spacing

    def boundingRect(self) -> QRectF:
        return self._bounds

    def paint(
        self,
        painter: QPainter,
        option: object,
        widget: object = None,
    ) -> None:
        _ = option, widget
        if not self.isVisible():
            return
        z = max(self._zoom(), 1e-6)
        inv = 1.0 / z
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for g in self._guides:
            color = QColor(_GUIDE_COLORS.get(g.kind, "#e91e63"))
            pen = QPen(color, 1.2 * inv)
            if g.kind in ("margin", "column"):
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            if g.orientation == "v":
                painter.drawLine(
                    QPointF(g.pos_px, g.start_px), QPointF(g.pos_px, g.end_px)
                )
            else:
                painter.drawLine(
                    QPointF(g.start_px, g.pos_px), QPointF(g.end_px, g.pos_px)
                )
        for sp in self._spacing:
            color = QColor(_GUIDE_COLORS["equal_spacing"])
            pen = QPen(color, 1.3 * inv)
            painter.setPen(pen)
            tick = 4.0 * inv
            for a, b, cross in sp.spans:
                if sp.orientation == "h":
                    painter.drawLine(QPointF(a, cross), QPointF(b, cross))
                    painter.drawLine(QPointF(a, cross - tick), QPointF(a, cross + tick))
                    painter.drawLine(QPointF(b, cross - tick), QPointF(b, cross + tick))
                else:
                    painter.drawLine(QPointF(cross, a), QPointF(cross, b))
                    painter.drawLine(QPointF(cross - tick, a), QPointF(cross + tick, a))
                    painter.drawLine(QPointF(cross - tick, b), QPointF(cross + tick, b))
        painter.restore()


class LiveDimensionHud(QLabel):
    """Focus-safe translucent viewport pill displaying live move/resize/rotate metrics."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        font = QFont()
        font.setPointSize(9)
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)
        self.setContentsMargins(8, 3, 8, 3)
        self._snapped = False
        self._last_hud_style: tuple[str, bool] | None = None
        self.apply_theme("light")
        self.hide()

    def apply_theme(self, mode: str = "light") -> None:
        style_key = (mode, self._snapped)
        if style_key == self._last_hud_style:
            return
        self._last_hud_style = style_key
        theme = tokens_for(resolve_theme_name(mode))
        if self._snapped:
            bg, fg = theme.success_fill, theme.success_ink
        else:
            bg, fg = theme.accent_fill, theme.accent_ink
        self.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border-radius: 6px; padding: 3px 8px;"
        )

    def show_hud(
        self,
        text: str,
        x: int,
        y: int,
        *,
        snapped: bool = False,
        theme_mode: str = "light",
    ) -> None:
        self._snapped = snapped
        self.apply_theme(theme_mode)
        self.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            max_x = max(4, parent.width() - self.width() - 6)
            max_y = max(4, parent.height() - self.height() - 6)
            x = max(4, min(x, max_x))
            y = max(4, min(y, max_y))
        self.move(int(x), int(y))
        self.show()
        self.raise_()


class ParagraphAnchorOverlayItem(QGraphicsItem):
    """Anchor glyph painted in the left margin beside a floating object's anchor paragraph."""

    def __init__(self, zoom: Callable[[], float]) -> None:
        super().__init__()
        self._zoom = zoom
        self._pos_px = QPointF(0.0, 0.0)
        self._block_id: str | None = None
        self._anchor_paragraph_id: str | None = None
        self.setZValue(3.2)
        self.setVisible(False)

    @property
    def block_id(self) -> str | None:
        return self._block_id

    @property
    def anchor_paragraph_id(self) -> str | None:
        return self._anchor_paragraph_id

    @property
    def anchor_point(self) -> QPointF:
        return QPointF(self._pos_px)

    def show_anchor(
        self,
        parent_page: QGraphicsItem | None,
        x_px: float,
        y_px: float,
        block_id: str,
        paragraph_id: str | None = None,
    ) -> None:
        if parent_page is None:
            self.hide_anchor()
            return
        if self.parentItem() is not parent_page:
            self.setParentItem(parent_page)
        self.prepareGeometryChange()
        self._pos_px = QPointF(max(12.0, x_px), max(12.0, y_px))
        self._block_id = block_id
        self._anchor_paragraph_id = paragraph_id
        self.setVisible(True)
        self.update()

    def hide_anchor(self) -> None:
        self._block_id = None
        self._anchor_paragraph_id = None
        if self.isVisible():
            self.setVisible(False)

    def hit_test_page(self, px: float, py: float, radius_px: float = 12.0) -> bool:
        if not self.isVisible() or self._block_id is None:
            return False
        dx = px - self._pos_px.x()
        dy = py - self._pos_px.y()
        return (dx * dx + dy * dy) <= (radius_px * radius_px)

    def boundingRect(self) -> QRectF:
        z = max(self._zoom(), 1e-6)
        r = 12.0 / z
        return QRectF(
            self._pos_px.x() - r, self._pos_px.y() - r, r * 2.0, r * 2.0
        )

    def paint(
        self,
        painter: QPainter,
        option: object,
        widget: object = None,
    ) -> None:
        _ = option, widget
        if not self.isVisible():
            return
        z = max(self._zoom(), 1e-6)
        s = 1.0 / z
        cx, cy = self._pos_px.x(), self._pos_px.y()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Soft badge disc
        painter.setPen(QPen(QColor("#1a73e8"), 1.2 * s))
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QPointF(cx, cy), 8.5 * s, 8.5 * s)
        # Anchor glyph inside disc
        pen = QPen(QColor("#1a73e8"), 1.4 * s)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy - 3.6 * s), 1.6 * s, 1.6 * s)
        painter.drawLine(QPointF(cx, cy - 2.0 * s), QPointF(cx, cy + 4.5 * s))
        painter.drawLine(QPointF(cx - 3.2 * s, cy - 0.3 * s), QPointF(cx + 3.2 * s, cy - 0.3 * s))
        arc = QPainterPath()
        arc.moveTo(cx - 4.0 * s, cy + 2.2 * s)
        arc.quadTo(cx, cy + 6.2 * s, cx + 4.0 * s, cy + 2.2 * s)
        painter.drawPath(arc)
        painter.restore()


class LayoutOptionsFlyout(QWidget):
    """Floating top-right Layout Options button + focus-safe wrap popover."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        on_wrap_selected: Callable[[str], None],
        on_fix_position_changed: Callable[[bool], None],
        on_see_more: Callable[[], None],
    ) -> None:
        super().__init__(parent)
        self._on_wrap_selected = on_wrap_selected
        self._on_fix_position_changed = on_fix_position_changed
        self._on_see_more = on_see_more
        self._current_wrap = "square"
        self._fixed_position = False
        self._theme_mode = "light"
        self._popover_open = False
        self._app_filter_installed = False
        self._touch_layout = False

        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._trigger = QPushButton(self)
        self._trigger.setObjectName("layout-options-trigger")
        self._trigger.setToolTip("Layout Options")
        self._trigger.setAccessibleName("Layout Options")
        self._trigger.setFixedSize(26, 26)
        self._trigger.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._trigger.clicked.connect(self.toggle_popover)

        self._popover = QFrame(parent)
        self._popover.setObjectName("layout-options-popover")
        self._popover.setAccessibleName("Layout Options")
        self._popover.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._popover.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._popover.setFrameShape(QFrame.Shape.StyledPanel)
        self._popover.hide()

        outer = QVBoxLayout(self._popover)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._scroll = QScrollArea(self._popover)
        self._scroll.setObjectName("layout-options-scroll")
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.viewport().setAutoFillBackground(False)
        self._scroll.setAutoFillBackground(False)
        outer.addWidget(self._scroll)

        self._content = QWidget(self._scroll)
        self._content.setObjectName("layout-options-content")
        self._content.setAutoFillBackground(False)
        self._scroll.setWidget(self._content)
        from solidwriting.ui.mobile_sheet import install_touch_scroll

        install_touch_scroll(self._scroll, horizontal=False, vertical=True)

        pop_layout = QVBoxLayout(self._content)
        pop_layout.setContentsMargins(10, 8, 10, 8)
        pop_layout.setSpacing(6)

        hdr = QLabel("Layout Options", self._content)
        hdr_font = hdr.font()
        hdr_font.setBold(True)
        hdr.setFont(hdr_font)
        pop_layout.addWidget(hdr)

        # Row 1: In Line with Text
        inline_row = QHBoxLayout()
        inline_row.setSpacing(6)
        self._wrap_buttons: dict[str, QPushButton] = {}
        inline_btn = self._make_wrap_button("inline", "In Line with Text")
        inline_row.addWidget(inline_btn)
        inline_lbl = QLabel("In Line with Text", self._content)
        inline_row.addWidget(inline_lbl)
        inline_row.addStretch(1)
        pop_layout.addLayout(inline_row)

        wrap_lbl = QLabel("With Text Wrapping", self._content)
        pop_layout.addWidget(wrap_lbl)

        grid = QGridLayout()
        grid.setSpacing(4)
        floating_modes = [m for m in WRAP_MODES if m[0] != "inline"]
        for idx, (mode_id, label, _icon_key) in enumerate(floating_modes):
            btn = self._make_wrap_button(mode_id, label)
            grid.addWidget(btn, idx // 3, idx % 3)
        pop_layout.addLayout(grid)

        self._rb_move = QRadioButton("Move with text", self._content)
        self._rb_move.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._rb_move.setChecked(True)
        self._rb_move.clicked.connect(lambda: self._emit_fix_position(False))
        pop_layout.addWidget(self._rb_move)

        self._rb_fix = QRadioButton("Fix position on page", self._content)
        self._rb_fix.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._rb_fix.clicked.connect(lambda: self._emit_fix_position(True))
        pop_layout.addWidget(self._rb_fix)

        self._see_more_btn = QPushButton("See more...", self._content)
        self._see_more_btn.setObjectName("layout-options-see-more")
        self._see_more_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._see_more_btn.setFlat(True)
        self._see_more_btn.clicked.connect(self._handle_see_more)
        pop_layout.addWidget(self._see_more_btn)

        self.setFixedSize(26, 26)
        self.apply_theme("light")
        self.hide()

    def _make_wrap_button(self, mode_id: str, label: str) -> QPushButton:
        btn = QPushButton(self._content)
        btn.setObjectName(f"wrap-mode-{mode_id}")
        btn.setToolTip(label)
        btn.setAccessibleName(label)
        btn.setCheckable(True)
        btn.setFixedSize(36, 30)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(lambda _checked=False, m=mode_id: self._select_wrap(m))
        self._wrap_buttons[mode_id] = btn
        return btn

    def _select_wrap(self, mode_id: str) -> None:
        self._current_wrap = mode_id
        self._sync_checked_buttons()
        self._on_wrap_selected(mode_id)
        self.close_popover()

    def _emit_fix_position(self, fixed: bool) -> None:
        if self._current_wrap == "inline":
            return
        self._fixed_position = fixed
        self._sync_checked_buttons()
        self._on_fix_position_changed(fixed)

    def _handle_see_more(self) -> None:
        self.close_popover()
        self._on_see_more()

    def _sync_checked_buttons(self) -> None:
        for mode_id, btn in self._wrap_buttons.items():
            active = mode_id == self._current_wrap
            btn.setChecked(active)
            btn.setProperty("active", active)
            btn.setProperty("aria_checked", "true" if active else "false")
            btn.update()
        floating = self._current_wrap != "inline"
        self._rb_move.setEnabled(floating)
        self._rb_fix.setEnabled(floating)
        tip = "" if floating else "Inline objects stay in the line of text."
        self._rb_move.setToolTip(tip)
        self._rb_fix.setToolTip(tip)
        self._rb_fix.setChecked(floating and self._fixed_position)
        self._rb_move.setChecked(not (floating and self._fixed_position))

    def _apply_touch_metrics(self, touch: bool) -> None:
        if touch == self._touch_layout:
            return
        self._touch_layout = touch
        target = 44 if touch else 26
        self.setFixedSize(target, target)
        self._trigger.setFixedSize(target, target)
        btn_size = 44 if touch else 36
        btn_h = 44 if touch else 30
        for btn in self._wrap_buttons.values():
            btn.setFixedSize(btn_size, btn_h)
        for radio in (self._rb_move, self._rb_fix):
            radio.setMinimumHeight(44 if touch else 0)
        self._see_more_btn.setMinimumHeight(44 if touch else 0)
        from solidwriting.ui.mobile_sheet import compact_mobile_typography

        if touch:
            compact_mobile_typography(self._popover)

    def apply_theme(self, mode: str = "light") -> None:
        self._theme_mode = mode
        theme_name = resolve_theme_name(mode)
        theme = tokens_for(theme_name)
        ink = theme.ink_primary
        set_control_icon(self._trigger, ICONS["wrapSquare"], 16, ink=ink)
        self._trigger.setStyleSheet(
            f"QPushButton {{ background: {theme.surface_card}; color: {ink}; "
            f"border: 1px solid {theme.border_strong}; border-radius: 5px; }}"
            f"QPushButton:hover {{ background: {theme.surface_hover}; "
            f"border-color: {theme.focus_ring}; }}"
            f"QPushButton:pressed {{ background: {theme.selection_fill}; "
            f"border-color: {theme.focus_ring}; }}"
        )
        self._popover.setStyleSheet(
            f"QFrame#layout-options-popover {{ background: {theme.surface_card}; color: {ink}; "
            f"border: 1px solid {theme.border_strong}; border-radius: 8px; }}"
            f"QScrollArea#layout-options-scroll, QWidget#layout-options-content {{ "
            f"background: transparent; border: none; }}"
            f"QLabel, QRadioButton {{ color: {ink}; background: transparent; spacing: 6px; }}"
            f"QRadioButton:disabled {{ color: {theme.ink_muted}; }}"
            f"QRadioButton::indicator {{ width: 13px; height: 13px; border-radius: 7px; "
            f"border: 1.5px solid {theme.ink_muted}; background: {theme.surface_subtle}; }}"
            f"QRadioButton::indicator:checked {{ border: 4px solid {theme.focus_ring}; "
            f"background: {theme.surface_card}; }}"
            f"QRadioButton::indicator:disabled {{ border-color: {theme.border_subtle}; "
            f"background: {theme.surface_subtle}; }}"
            f"QPushButton {{ background: {theme.surface_subtle}; color: {ink}; "
            f"border: 1px solid {theme.border_strong}; border-radius: 4px; }}"
            f"QPushButton:hover {{ background: {theme.surface_hover}; }}"
            f"QPushButton:checked {{ background: {theme.selection_fill}; color: {ink}; "
            f"border: 2px solid {theme.selection_ink}; }}"
            f"QPushButton#layout-options-see-more {{ border: none; background: transparent; "
            f"color: {theme.accent_text}; text-align: left; }}"
            f"QPushButton#layout-options-see-more:hover {{ background: {theme.surface_hover}; }}"
        )
        for mode_id, _label, icon_key in WRAP_MODES:
            btn = self._wrap_buttons.get(mode_id)
            if btn is not None and icon_key in ICONS:
                set_control_icon(btn, ICONS[icon_key], 16, ink=ink)
        self._rb_move.setPalette(palette_with(theme_name, {QPalette.ColorRole.WindowText: ink}))
        self._rb_fix.setPalette(palette_with(theme_name, {QPalette.ColorRole.WindowText: ink}))

    def sync_and_place(
        self,
        right_x: int,
        top_y: int,
        *,
        wrap_mode: str,
        fixed_position: bool,
        theme_mode: str = "light",
    ) -> None:
        parent = self.parentWidget()
        if parent is not None:
            from solidwriting.ui.mobile_sheet import is_mobile_viewport

            touch = is_mobile_viewport(parent.width(), parent.height(), parent)
            self._apply_touch_metrics(touch)
        self._current_wrap = wrap_mode
        self._fixed_position = bool(fixed_position)
        if theme_mode != self._theme_mode:
            self.apply_theme(theme_mode)
        self._sync_checked_buttons()
        x = right_x + 6
        y = top_y
        if parent is not None:
            pw, ph = parent.width(), parent.height()
            if pw > 0 and ph > 0 and (
                y < -20 or y > ph + 20 or x < -20 or x > pw + 20
            ):
                self.hide_all()
                return
            x = max(4, min(x, max(4, pw - self.width() - 6)))
            y = max(4, min(y, max(4, ph - self.height() - 6)))
        self.move(int(x), int(y))
        self.show()
        self.raise_()
        if self._popover_open:
            self._place_popover()

    def _place_popover(self) -> None:
        parent = self.parentWidget()
        self._content.adjustSize()
        hint = self._content.sizeHint()
        max_w = 240
        max_h = 360
        if parent is not None and parent.width() > 0 and parent.height() > 0:
            max_w = max(160, parent.width() - 8)
            max_h = max(160, parent.height() - 8)
        width = min(max(200, hint.width() + 4), max_w)
        height = min(max(120, hint.height() + 4), max_h)
        self._popover.setFixedSize(width, height)
        px = self.x() + self.width() + 6
        py = self.y()
        if parent is not None:
            if px + width > parent.width() - 4:
                px = max(4, self.x() - width - 6)
            px = max(4, min(px, max(4, parent.width() - width - 4)))
            py = max(4, min(py, max(4, parent.height() - height - 4)))
        self._popover.move(int(px), int(py))
        self._popover.show()
        self._popover.raise_()

    def toggle_popover(self) -> None:
        if self._popover_open:
            self.close_popover()
        else:
            self._popover_open = True
            self._place_popover()
            app = QApplication.instance()
            if app is not None and not self._app_filter_installed:
                app.installEventFilter(self)
                self._app_filter_installed = True

    def close_popover(self) -> None:
        self._popover_open = False
        self._popover.hide()
        if self._app_filter_installed:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._app_filter_installed = False

    def hide_all(self) -> None:
        self.close_popover()
        self.hide()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if not self._popover_open:
            return False
        etype = event.type()
        if (
            etype == QEvent.Type.KeyPress
            and getattr(event, "key", lambda: None)() == Qt.Key.Key_Escape
        ):
            self.close_popover()
            return True
        if etype in (QEvent.Type.MouseButtonPress, QEvent.Type.TouchBegin):
            pos = None
            if hasattr(event, "globalPosition"):
                try:
                    pos = event.globalPosition().toPoint()  # type: ignore[union-attr]
                except Exception:
                    pos = None
            if pos is None and hasattr(event, "position"):
                try:
                    pos = self.mapToGlobal(event.position().toPoint())  # type: ignore[union-attr]
                except Exception:
                    pos = None
            if pos is not None:
                pop_rect = QRect(
                    self._popover.mapToGlobal(QPoint(0, 0)), self._popover.size()
                )
                trig_rect = QRect(
                    self._trigger.mapToGlobal(QPoint(0, 0)), self._trigger.size()
                )
                if not pop_rect.contains(pos) and not trig_rect.contains(pos):
                    self.close_popover()
        return False

    @property
    def popover(self) -> QFrame:
        return self._popover

    @property
    def is_popover_open(self) -> bool:
        return self._popover_open
