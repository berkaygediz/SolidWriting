# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Focus-safe in-window Floating Mini-Toolbar companion for text & table context menus.

Renders as a child overlay inside the editor viewport (never a focus-stealing
top-level ``Tool`` window) using palette-driven native Qt controls and theme
tokens from :mod:`solidwriting.ui.ui_tokens`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Final

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QPushButton,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import (
    apply_named_style,
    clear_char_formatting,
    toggle_highlight,
    toggle_list,
)
from solidwriting.model.units import pt_to_px, px_to_pt
from solidwriting.ui.floating_format_bar import SIZE_PRESETS, ToggleKey
from solidwriting.ui.icons import ICONS
from solidwriting.ui.native_theme import ThemeName, palette_with
from solidwriting.ui.ribbon_widgets import set_control_icon
from solidwriting.ui.ui_tokens import tokens_for

if TYPE_CHECKING:  # pragma: no cover - typing only
    from solidwriting.ui.main_window import EditorApp

__all__ = [
    "FloatingMiniToolbar",
    "MiniToolbarHandle",
    "show_mini_toolbar",
]

_BAR_RADIUS: Final[float] = 8.0
_BTN_RADIUS: Final[float] = 4.0
_BTN_PX: Final[int] = 26
_ICON_PX: Final[int] = 14


def _btn_palette(theme: ThemeName, *, hover: bool = False, active: bool = False) -> QPalette:
    t = tokens_for(theme)
    if active:
        # ``accent_fill`` is the button fill; its readable partner on the
        # subtle accent surface is ``accent_text`` across every theme.
        bg, fg = t.accent_subtle, t.accent_text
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


class _MiniButton(QPushButton):
    """Flat rounded palette button for the Mini-Toolbar (no QSS, no focus steal)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoFillBackground(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._active = False
        self._hovered = False

    def set_visual_state(self, theme: ThemeName, *, active: bool | None = None) -> None:
        if active is not None:
            self._active = active
        self.setPalette(_btn_palette(theme, hover=self._hovered, active=self._active))
        self.update()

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


class _HoverFilter(QObject):
    def __init__(self, btn: _MiniButton, get_theme: Callable[[], ThemeName]) -> None:
        super().__init__(btn)
        self._btn = btn
        self._get_theme = get_theme
        btn.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        del obj
        et = event.type()
        if et == QEvent.Type.Enter:
            self._btn._hovered = True
            self._btn.set_visual_state(self._get_theme())
        elif et == QEvent.Type.Leave:
            self._btn._hovered = False
            self._btn.set_visual_state(self._get_theme())
        return False


class FloatingMiniToolbar(QWidget):
    """Compact two-row formatting strip hosted as an in-window viewport child."""

    def __init__(self, app: EditorApp, *, theme: ThemeName = "light") -> None:
        parent = app.view.viewport()
        super().__init__(parent)
        self._app = app
        self._theme: ThemeName = theme
        self._syncing = False
        self.setObjectName("sw-mini-toolbar")
        self.setAccessibleName("Formatting mini toolbar")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setVisible(False)

        self._buttons: dict[str, _MiniButton] = {}
        self._icon_keys: dict[str, str] = {}
        self._font_combo = QComboBox(self)
        self._size_combo = QComboBox(self)
        self._build_ui()
        self.apply_theme(theme)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 5, 6, 5)
        outer.setSpacing(3)

        # Row 1: Font family, Size, Grow, Shrink, Clear formatting
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(3)

        self._font_combo.setObjectName("sw-mini-font")
        self._font_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._font_combo.setFixedWidth(124)
        self._font_combo.setToolTip("Font family")
        from solidwriting.ui.floating_toolbars import _font_choices

        for choice in _font_choices(self._app):
            self._font_combo.addItem(choice.label, choice.value)
        self._font_combo.activated.connect(self._on_font_activated)
        row1.addWidget(self._font_combo)

        self._size_combo.setObjectName("sw-mini-size")
        self._size_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._size_combo.setFixedWidth(54)
        self._size_combo.setToolTip("Font size (pt)")
        for pt in SIZE_PRESETS:
            self._size_combo.addItem(str(pt), float(pt))
        self._size_combo.activated.connect(self._on_size_activated)
        row1.addWidget(self._size_combo)

        row1.addWidget(
            self._make_text_btn("grow", "A+", "Grow font", lambda: self._step_size(+1.0))
        )
        row1.addWidget(
            self._make_text_btn("shrink", "A\u2212", "Shrink font", lambda: self._step_size(-1.0))
        )
        row1.addWidget(
            self._make_icon_btn("clear", "clearFormat", "Clear all formatting", self._clear_format)
        )
        row1.addStretch(1)
        outer.addLayout(row1)

        # Row 2: B, I, U, S, Highlight, Bullets, Numbering, Styles, Comment
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(2)

        row2.addWidget(
            self._make_toggle_btn("bold", "B", "Bold (Ctrl+B)", "bold", bold=True)
        )
        row2.addWidget(
            self._make_toggle_btn("italic", "I", "Italic (Ctrl+I)", "italic", italic=True)
        )
        row2.addWidget(
            self._make_toggle_btn(
                "underline", "U", "Underline (Ctrl+U)", "underline", underline=True
            )
        )
        row2.addWidget(
            self._make_toggle_btn(
                "strikethrough", "S", "Strikethrough", "strikethrough", strike=True
            )
        )
        row2.addWidget(
            self._make_icon_btn(
                "highlight", "highlight", "Highlight yellow", self._toggle_highlight
            )
        )
        row2.addWidget(
            self._make_icon_btn(
                "bullets", "bullets", "Bulleted list", lambda: self._toggle_list("bullet")
            )
        )
        row2.addWidget(
            self._make_icon_btn(
                "numbering", "numbering", "Numbered list", lambda: self._toggle_list("decimal")
            )
        )
        row2.addWidget(
            self._make_icon_btn("styles", "stylePencil", "Styles\u2026", self._open_styles)
        )
        row2.addWidget(
            self._make_icon_btn("comment", "comment", "New comment", self._new_comment)
        )
        row2.addStretch(1)
        outer.addLayout(row2)

    def _make_text_btn(
        self,
        key: str,
        label: str,
        tooltip: str,
        on_click: Callable[[], None],
    ) -> _MiniButton:
        btn = _MiniButton(self)
        btn.setObjectName(f"sw-mini-{key}")
        btn.setText(label)
        btn.setToolTip(tooltip)
        btn.setAccessibleName(tooltip)
        btn.setFixedSize(_BTN_PX, _BTN_PX)
        font = btn.font()
        font.setPixelSize(12)
        btn.setFont(font)
        btn.clicked.connect(lambda _checked=False, fn=on_click: self._run(fn))
        _HoverFilter(btn, lambda: self._theme)
        self._buttons[key] = btn
        return btn

    def _make_toggle_btn(
        self,
        key: ToggleKey,
        label: str,
        tooltip: str,
        toggle_key: ToggleKey,
        *,
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
        strike: bool = False,
    ) -> _MiniButton:
        btn = self._make_text_btn(key, label, tooltip, lambda: self._toggle_style(toggle_key))
        font = btn.font()
        font.setBold(bold)
        font.setItalic(italic)
        font.setUnderline(underline)
        font.setStrikeOut(strike)
        btn.setFont(font)
        return btn

    def _make_icon_btn(
        self,
        key: str,
        icon_key: str,
        tooltip: str,
        on_click: Callable[[], None],
    ) -> _MiniButton:
        btn = _MiniButton(self)
        btn.setObjectName(f"sw-mini-{key}")
        btn.setToolTip(tooltip)
        btn.setAccessibleName(tooltip)
        btn.setFixedSize(_BTN_PX, _BTN_PX)
        if icon_key in ICONS:
            ink = tokens_for(self._theme).ink_primary
            set_control_icon(btn, ICONS[icon_key].replace("currentColor", ink), _ICON_PX)
            self._icon_keys[key] = icon_key
        btn.clicked.connect(lambda _checked=False, fn=on_click: self._run(fn))
        _HoverFilter(btn, lambda: self._theme)
        self._buttons[key] = btn
        return btn

    def _run(self, fn: Callable[[], None]) -> None:
        fn()
        self.sync_from_caret()
        self._app.focus_editor()

    def _toggle_style(self, key: ToggleKey) -> None:
        self._app.runtime.toggle_style(key)

    def _on_font_activated(self, index: int) -> None:
        if self._syncing or index < 0:
            return
        val = self._font_combo.itemData(index)
        if isinstance(val, str) and val:
            self._app.set_char_style({"font_family": val})
            self._app.focus_editor()

    def _on_size_activated(self, index: int) -> None:
        if self._syncing or index < 0:
            return
        val = self._size_combo.itemData(index)
        if isinstance(val, (int, float)):
            self._app.set_char_style({"font_size_px": min(96.0, max(6.0, pt_to_px(float(val))))})
            self._app.focus_editor()

    def _step_size(self, delta_pt: float) -> None:
        size_px = float(self._app.current_format().font_size_px or 16.0)
        cur_pt = round(px_to_pt(size_px) * 2) / 2
        nxt = max(6.0, min(72.0, cur_pt + delta_pt))
        self._app.set_char_style({"font_size_px": pt_to_px(nxt)})

    def _toggle_highlight(self) -> None:
        self._app.runtime.dispatch(toggle_highlight("#fff176"))

    def _toggle_list(self, kind: str) -> None:
        if kind in ("bullet", "decimal"):
            self._app.runtime.dispatch(toggle_list(kind))  # type: ignore[arg-type]

    def _clear_format(self) -> None:
        self._app.runtime.dispatch(clear_char_formatting())
        self._app.runtime.dispatch(apply_named_style("Normal"))

    def _open_styles(self) -> None:
        self.hide()
        self._app.open_style_manager(None)

    def _new_comment(self) -> None:
        self.hide()
        self._app.new_comment()

    @property
    def buttons(self) -> dict[str, _MiniButton]:
        return self._buttons

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        t = tokens_for(theme)
        pal = palette_with(
            theme,
            {
                QPalette.ColorRole.Window: t.surface_card,
                QPalette.ColorRole.Base: t.surface_window,
                QPalette.ColorRole.Button: t.surface_card,
                QPalette.ColorRole.WindowText: t.ink_primary,
                QPalette.ColorRole.ButtonText: t.ink_primary,
                QPalette.ColorRole.Text: t.ink_primary,
            },
        )
        self.setPalette(pal)
        self._font_combo.setPalette(pal)
        self._size_combo.setPalette(pal)
        for key, btn in self._buttons.items():
            btn.set_visual_state(theme)
            ik = self._icon_keys.get(key)
            if ik and ik in ICONS:
                set_control_icon(
                    btn, ICONS[ik].replace("currentColor", t.ink_primary), _ICON_PX
                )
        self.update()

    def sync_from_caret(self) -> None:
        """Mirror the active caret format into buttons and combos."""
        fmt = self._app.current_format()
        self._syncing = True
        try:
            fam_lo = (fmt.font_family or "").strip().lower()
            for i in range(self._font_combo.count()):
                data = str(self._font_combo.itemData(i) or "").strip().lower()
                if data == fam_lo:
                    self._font_combo.setCurrentIndex(i)
                    break
            cur_pt = round(px_to_pt(float(fmt.font_size_px or 16.0)) * 2) / 2
            for i in range(self._size_combo.count()):
                val = self._size_combo.itemData(i)
                if isinstance(val, (int, float)) and abs(float(val) - cur_pt) < 0.25:
                    self._size_combo.setCurrentIndex(i)
                    break
        finally:
            self._syncing = False
        self._buttons["bold"].set_visual_state(self._theme, active=bool(fmt.bold))
        self._buttons["italic"].set_visual_state(self._theme, active=bool(fmt.italic))
        self._buttons["underline"].set_visual_state(self._theme, active=bool(fmt.underline))
        self._buttons["strikethrough"].set_visual_state(
            self._theme, active=bool(fmt.strikethrough)
        )
        self._buttons["highlight"].set_visual_state(
            self._theme, active=bool(fmt.highlight)
        )
        self._buttons["bullets"].set_visual_state(
            self._theme, active=(fmt.list_kind == "bullet")
        )
        self._buttons["numbering"].set_visual_state(
            self._theme, active=(fmt.list_kind == "number")
        )

    def show_above_global(self, global_x: int, global_y: int) -> None:
        """Position as an in-window viewport child cleanly above ``(global_x, global_y)``."""
        parent = self.parentWidget()
        if parent is None:
            return
        self.apply_theme(self._app.theme_name)
        self.sync_from_caret()
        self.adjustSize()
        size = self.sizeHint()
        local = parent.mapFromGlobal(QPoint(global_x, global_y))
        margin = 8
        gap = 8
        vw = max(1, parent.width())
        vh = max(1, parent.height())
        left = max(margin, min(local.x(), vw - size.width() - margin))
        top = local.y() - size.height() - gap
        if top < margin:
            top = min(vh - size.height() - margin, local.y() + gap)
        top = max(margin, top)
        self.resize(size)
        self.move(int(left), int(top))
        self.raise_()
        self.show()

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

    def destroy_bar(self) -> None:
        self.hide()
        if shiboken6.isValid(self):
            self.deleteLater()


class MiniToolbarHandle:
    """Lifecycle handle returned by :func:`show_mini_toolbar`."""

    __slots__ = ("bar", "__weakref__")

    def __init__(self, bar: FloatingMiniToolbar) -> None:
        self.bar = bar

    def close(self) -> None:
        if shiboken6.isValid(self.bar):
            self.bar.hide()


def show_mini_toolbar(
    app: EditorApp,
    global_x: int,
    global_y: int,
    *,
    theme: ThemeName | None = None,
) -> MiniToolbarHandle:
    """Reuse or create the app's viewport-hosted Mini-Toolbar and place it above the click."""
    existing = getattr(app, "_mini_toolbar", None)
    if existing is None or not shiboken6.isValid(existing):
        existing = FloatingMiniToolbar(app, theme=theme or app.theme_name)
        app._mini_toolbar = existing  # type: ignore[attr-defined]
        app.register_cleanup(existing.destroy_bar)
    if theme is not None:
        existing.apply_theme(theme)
    existing.show_above_global(global_x, global_y)
    return MiniToolbarHandle(existing)
