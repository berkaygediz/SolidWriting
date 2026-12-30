# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Reusable focus-safe in-window floating overlay toolbars for contextual actions.

Replaces the legacy ``_StagedBar`` placeholders in ``floating_toolbars.py`` with
real, theme-aware, viewport-hosted Qt child overlays that never steal focus,
never detach from the main window, and clamp cleanly inside the editor viewport.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QStyle,
    QStyleOptionButton,
    QWidget,
)

from solidwriting.ui.floating_bar_position import AnchorRect, BarSize, Viewport, place_selection_bar
from solidwriting.ui.icons import ICONS
from solidwriting.ui.native_theme import THEME_NAMES, ThemeName, palette_with
from solidwriting.ui.ribbon_widgets import set_control_icon
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "OverlayActionItem",
    "OverlayActionToolbar",
    "create_overlay_action_toolbar",
]

_BAR_RADIUS: Final[float] = 7.0
_BTN_RADIUS: Final[float] = 4.0
_BTN_PX: Final[int] = 28
_MOBILE_BTN_PX: Final[int] = 44
_ICON_PX: Final[int] = 15
_MOBILE_ICON_PX: Final[int] = 18
_SEP_W: Final[int] = 1
_SEP_H: Final[int] = 18


@dataclass(frozen=True, slots=True)
class OverlayActionItem:
    """One button (or separator when ``id == ''``) in an overlay toolbar."""

    id: str
    tooltip: str
    on_click: Callable[[], None]
    icon_key: str | None = None
    label: str = ""
    danger: bool = False


_DANGER_BG: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_fill for theme in THEME_NAMES
}
_DANGER_FG: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_ink for theme in THEME_NAMES
}


def _btn_palette(theme: ThemeName, *, hover: bool = False, danger: bool = False) -> QPalette:
    t = tokens_for(theme)
    if hover and danger:
        bg, fg = _DANGER_BG[theme], _DANGER_FG[theme]
    elif hover:
        bg, fg = t.surface_hover, t.ink_primary
    else:
        bg, fg = t.surface_subtle, t.ink_primary
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: bg,
            QPalette.ColorRole.Button: bg,
            QPalette.ColorRole.WindowText: fg,
            QPalette.ColorRole.ButtonText: fg,
            QPalette.ColorRole.Mid: t.border_subtle,
        },
    )


class _OverlayFrame(QWidget):
    def __init__(self, theme: ThemeName, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme: ThemeName = theme

    def set_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        t = tokens_for(self._theme)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), _BAR_RADIUS, _BAR_RADIUS
        )
        painter.fillPath(path, QColor(t.surface_card))
        painter.setPen(QColor(t.border_strong))
        painter.drawPath(path)


class _OverlayButton(QPushButton):
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), _BTN_RADIUS, _BTN_RADIUS
        )
        painter.fillPath(path, self.palette().color(QPalette.ColorRole.Button))
        painter.setPen(self.palette().color(QPalette.ColorRole.Mid))
        painter.drawPath(path)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        self.style().drawControl(QStyle.ControlElement.CE_PushButtonLabel, opt, painter, self)


class _OverlayHover(QObject):
    def __init__(
        self, button: QPushButton, get_theme: Callable[[], ThemeName], danger: bool
    ) -> None:
        super().__init__(button)
        self._btn = button
        self._get_theme = get_theme
        self._danger = danger
        button.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        del obj
        et = event.type()
        if et == QEvent.Type.Enter:
            self._btn.setPalette(_btn_palette(self._get_theme(), hover=True, danger=self._danger))
        elif et == QEvent.Type.Leave:
            self._btn.setPalette(_btn_palette(self._get_theme()))
        return False


def _default_viewport() -> Viewport:
    screen = QApplication.primaryScreen()
    if screen is None:  # pragma: no cover
        return Viewport(width=1024.0, height=768.0)
    geo = screen.availableGeometry()
    return Viewport(width=float(geo.width()), height=float(geo.height()))


class OverlayActionToolbar:
    """``ContextToolbar``-conformant focus-safe child-overlay action bar."""

    __slots__ = (
        "_id",
        "_priority",
        "_resolve",
        "_focus",
        "_get_theme",
        "_theme",
        "_shown",
        "_icon_keys",
        "bar",
        "buttons",
        "shown_at",
    )

    def __init__(
        self,
        *,
        bar_id: str,
        priority: int,
        aria_label: str,
        resolve: Callable[[], AnchorRect | None],
        items: Sequence[OverlayActionItem | None],
        focus: Callable[[], None],
        parent: QWidget | None = None,
        theme: ThemeName = "light",
        get_theme: Callable[[], ThemeName] | None = None,
    ) -> None:
        self._id = bar_id
        self._priority = priority
        self._resolve = resolve
        self._focus = focus
        self._get_theme = get_theme or (lambda: self._theme)
        self._theme: ThemeName = theme
        self._shown = False
        self.shown_at: AnchorRect | None = None

        bar = _OverlayFrame(theme, parent)
        if parent is None:
            bar.setWindowFlags(
                Qt.WindowType.Tool
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowDoesNotAcceptFocus
            )
            bar.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        bar.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        bar.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        bar.setObjectName(f"sw-ctxbar-{bar_id}")
        bar.setProperty("role", "toolbar")
        bar.setAccessibleName(aria_label)
        bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bar.setVisible(False)

        lay = QHBoxLayout(bar)
        lay.setContentsMargins(4, 3, 4, 3)
        lay.setSpacing(2)

        built: dict[str, QPushButton] = {}
        icon_keys: dict[str, str] = {}
        t = tokens_for(theme)
        for spec in items:
            if spec is None:
                sep = QFrame(bar)
                sep.setObjectName("sep")
                sep.setFixedSize(_SEP_W, _SEP_H)
                sep.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                sep.setAutoFillBackground(True)
                sep.setPalette(palette_with(theme, {QPalette.ColorRole.Window: t.border_subtle}))
                lay.addWidget(sep)
                continue
            btn = _OverlayButton(bar)
            btn.setObjectName(f"sw-ctxbtn-{spec.id}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
            btn.setToolTip(spec.tooltip)
            btn.setAccessibleName(spec.tooltip)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setAutoFillBackground(False)
            btn.setPalette(_btn_palette(theme))
            _OverlayHover(btn, self._get_theme, spec.danger)
            if spec.icon_key and spec.icon_key in ICONS:
                set_control_icon(
                    btn, ICONS[spec.icon_key].replace("currentColor", t.ink_primary), _ICON_PX
                )
                icon_keys[spec.id] = spec.icon_key
            if spec.label:
                btn.setText(spec.label)
                font = btn.font()
                font.setPixelSize(11)
                btn.setFont(font)
                btn.setFixedHeight(_BTN_PX)
            else:
                btn.setFixedSize(_BTN_PX, _BTN_PX)
            fn = spec.on_click
            btn.clicked.connect(lambda _checked=False, run=fn: self._act(run))
            lay.addWidget(btn)
            built[spec.id] = btn

        self._icon_keys: Mapping[str, str] = MappingProxyType(icon_keys)
        self.bar: QWidget = bar
        self.buttons: Mapping[str, QPushButton] = MappingProxyType(built)

    @property
    def id(self) -> str:
        return self._id

    @property
    def priority(self) -> int:
        return self._priority

    def _act(self, run: Callable[[], None]) -> None:
        run()
        self._focus()

    def resolve(self) -> AnchorRect | None:
        return self._resolve()

    def show(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        self.shown_at = anchor
        if not shiboken6.isValid(self.bar):
            return
        cur_theme = self._get_theme()
        if cur_theme != self._theme:
            self._theme = cur_theme
            t = tokens_for(cur_theme)
            if isinstance(self.bar, _OverlayFrame):
                self.bar.set_theme(cur_theme)
            for bid, btn in self.buttons.items():
                btn.setPalette(_btn_palette(cur_theme))
                ik = self._icon_keys.get(bid)
                if ik and ik in ICONS:
                    set_control_icon(
                        btn, ICONS[ik].replace("currentColor", t.ink_primary), _ICON_PX
                    )
        parent = self.bar.parentWidget()
        mobile = False
        if parent is not None:
            from solidwriting.ui.mobile_sheet import is_mobile_viewport

            mobile = (
                parent.width() < 600
                or is_mobile_viewport(parent.width(), parent.height(), parent)
            )
        btn_px = _MOBILE_BTN_PX if mobile else _BTN_PX
        icon_px = _MOBILE_ICON_PX if mobile else _ICON_PX
        t_cur = tokens_for(self._theme)
        for bid, btn in self.buttons.items():
            ik = self._icon_keys.get(bid)
            if ik and ik in ICONS:
                set_control_icon(
                    btn, ICONS[ik].replace("currentColor", t_cur.ink_primary), icon_px
                )
            if btn.text():
                btn.setFixedHeight(btn_px)
                btn.setMinimumWidth(btn_px)
            else:
                btn.setFixedSize(btn_px, btn_px)
        self.bar.adjustSize()
        size = self.bar.sizeHint()
        if parent is not None:
            if mobile:
                # Mobile: dock cleanly as a non-occluding bottom strip above the
                # keyboard inset so the active bullet/list line stays 100% tappable.
                bar_w = min(max(1, parent.width() - 16), size.width())
                bar_h = max(_MOBILE_BTN_PX + 6, size.height())
                left = max(8, (parent.width() - bar_w) // 2)
                top = max(8, parent.height() - bar_h - 10)
                self.bar.resize(bar_w, bar_h)
                self.bar.move(int(left), int(top))
                self.bar.raise_()
            else:
                # Map global anchor coordinates cleanly into viewport child coordinates.
                origin = parent.mapFromGlobal(QPoint(int(anchor.left), int(anchor.top)))
                local_anchor = AnchorRect(
                    left=float(origin.x()),
                    top=float(origin.y()),
                    width=anchor.width,
                    height=anchor.height,
                )
                local_vp = Viewport(
                    width=float(max(1, parent.width())),
                    height=float(max(1, parent.height())),
                    top=0.0,
                )
                placement = place_selection_bar(
                    local_anchor,
                    BarSize(width=float(size.width()), height=float(size.height())),
                    local_vp,
                    gap=8.0,
                    margin=8.0,
                    top_guard=8.0,
                    mode="above",
                )
                self.bar.resize(size)
                self.bar.move(int(placement.left), int(placement.top))
                self.bar.raise_()
        else:
            placement = place_selection_bar(
                anchor,
                BarSize(width=float(size.width()), height=float(size.height())),
                viewport if viewport is not None else _default_viewport(),
                gap=8.0,
                margin=8.0,
                top_guard=56.0,
                mode="above",
            )
            self.bar.move(int(placement.left), int(placement.top))
        self.bar.show()
        self._shown = True

    def hide(self) -> None:
        self.shown_at = None
        if not self._shown:
            return
        self._shown = False
        if shiboken6.isValid(self.bar):
            self.bar.hide()

    def destroy(self) -> None:
        self._shown = False
        self.shown_at = None
        if shiboken6.isValid(self.bar):
            self.bar.hide()
            self.bar.deleteLater()


def create_overlay_action_toolbar(
    *,
    bar_id: str,
    priority: int,
    aria_label: str,
    resolve: Callable[[], AnchorRect | None],
    items: Sequence[OverlayActionItem | None],
    focus: Callable[[], None],
    parent: QWidget | None = None,
    theme: ThemeName = "light",
    get_theme: Callable[[], ThemeName] | None = None,
) -> OverlayActionToolbar:
    """Create a focus-safe contextual overlay toolbar."""
    return OverlayActionToolbar(
        bar_id=bar_id,
        priority=priority,
        aria_label=aria_label,
        resolve=resolve,
        items=items,
        focus=focus,
        parent=parent,
        theme=theme,
        get_theme=get_theme,
    )
