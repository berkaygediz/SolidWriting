# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Popup menu rendering with items, separators, groups and one submenu level."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QWidget,
    QWidgetAction,
)

from solidwriting.ui.native_theme import THEME_NAMES, ThemeName, build_palette, colors_for
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "ContextMenuHandle",
    "MenuEntry",
    "MenuHeader",
    "MenuItem",
    "MenuSeparator",
    "MenuSubmenu",
    "build_context_menu",
    "place_at",
    "show_context_menu",
]

_PANEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}
_DANGER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_fill for theme in THEME_NAMES
}
_DANGER_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_ink for theme in THEME_NAMES
}
_DISABLED_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).disabled_ink for theme in THEME_NAMES
}
_ICON_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}
_ACCENT_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}
_SEPARATOR_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}
_HEADER_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}


@dataclass(frozen=True, slots=True)
class MenuItem:

    kind: Literal["item"]
    label: str
    #: Runs on activation.
    on_click: Callable[[], None]
    #: SVG markup for a 16px glyph.
    icon: str | None = None
    shortcut: str | None = None
    disabled: bool = False
    danger: bool = False


@dataclass(frozen=True, slots=True)
class MenuSubmenu:

    kind: Literal["submenu"]
    label: str
    items: tuple[MenuEntry, ...]
    icon: str | None = None


@dataclass(frozen=True, slots=True)
class MenuSeparator:

    kind: Literal["sep"]


@dataclass(frozen=True, slots=True)
class MenuHeader:

    kind: Literal["header"]
    label: str


MenuEntry = MenuItem | MenuSubmenu | MenuSeparator | MenuHeader


@dataclass(frozen=True, slots=True)
class ContextMenuHandle:

    menu: QMenu
    close: Callable[[], None]


def place_at(
    x: int,
    y: int,
    *,
    width: int,
    height: int,
    viewport_width: int,
    viewport_height: int,
    avoid_left: int | None = None,
) -> tuple[int, int]:
    """Flips horizontally and clamps vertically to keep the panel on-screen; returns
    the ``(left, top)`` viewport coordinates."""
    left = x
    top = y
    if left + width > viewport_width - 6:
        # - ``avoid`` rect flips a submenu left of its parent row.
        left = (avoid_left - width + 4) if avoid_left is not None else viewport_width - width - 6
    if top + height > viewport_height - 6:
        top = max(6, viewport_height - height - 6)  
    return (max(6, left), max(6, top))  


def _with_ink(icon: str, ink: str | None = None) -> str:
    """Pin ``currentColor`` to ``ink`` (the palette's text) before rendering.
    An SVG on its own has no cascade, so ``currentColor`` would paint black and
    the glyph would vanish on the dark theme's chrome. A missing ``ink`` falls
    back to the application palette, which is what the row's label uses."""
    if ink is None:
        app = QApplication.instance()
        ink = (
            app.palette().color(QPalette.ColorRole.WindowText).name()
            if isinstance(app, QApplication)
            else "#000000"
        )
    return icon.replace("currentColor", ink)


def _svg_pixmap(icon: str, size: int = 16, ink: str | None = None) -> QPixmap | None:
    """Render SVG glyph markup to a 16px pixmap (``None`` if invalid).
    ``currentColor`` has no cascade outside a document, so without ``ink`` the
    renderer paints black and the glyph disappears on dark chrome. ``ink``
    defaults to the application palette's text colour, which is what the row
    beside the glyph paints its label with."""
    source = _with_ink(icon, ink)
    renderer = QSvgRenderer(QByteArray(source.encode("utf-8")))
    if not renderer.isValid():
        return None
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    renderer.render(painter)
    painter.end()
    return pix


def _viewport_origin() -> tuple[QPoint, int, int]:
    """Usable screen size and origin for popup placement."""
    screen = QApplication.primaryScreen()
    if screen is None:  # pragma: no cover - headless Qt always has a screen
        return (QPoint(0, 0), 1024, 768)
    geo = screen.availableGeometry()
    return (geo.topLeft(), geo.width(), geo.height())


def _uniform_palette(theme: ThemeName, recolour: Mapping[QPalette.ColorRole, str]) -> QPalette:
    """The theme's palette with some roles repainted in EVERY color group.

    The dialog design painted a selector's colour whatever state the element
    was in, so the palette mirrors that: no group is left to the theme's own
    muted disabled text.
    """
    palette = build_palette(theme)
    for group in (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    ):
        for role, value in recolour.items():
            palette.setColor(group, role, QColor(value))
    return palette


def _panel_palette(theme: ThemeName) -> QPalette:
    """The menu panel's background, text, and hover highlight roles."""
    bg = colors_for(theme).window
    pal = _uniform_palette(
        theme,
        {
            QPalette.ColorRole.Window: bg,
            QPalette.ColorRole.Base: bg,
            QPalette.ColorRole.WindowText: _PANEL_TEXT[theme],
            QPalette.ColorRole.Highlight: _HOVER_FILL[theme],
            QPalette.ColorRole.HighlightedText: _PANEL_TEXT[theme],
        },
    )
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, QColor(bg))
    pal.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.HighlightedText,
        QColor(_DISABLED_TEXT[theme]),
    )
    return pal


class _SubmenuHost:
    """The single submenu slot used by ``show_context_menu``.
    One submenu is open at a time: opening replaces the current panel and
    closing hides it."""

    def __init__(self) -> None:
        self.current: QMenu | None = None

    def close(self) -> None:
        """Hide and drop the current submenu."""
        if self.current is not None:
            self.current.hide()
            self.current = None

    def open(self, menu: QMenu) -> None:
        """Replace the current submenu with ``menu``."""
        self.close()
        self.current = menu


class _RowFilter(QObject):
    """Hover and activation handling for one menu row.

    Enter on a submenu row opens its panel; Enter on a root non-submenu row
    closes any open submenu. A mouse press keeps focus on the menu, and a
    mouse release dismisses the panel before running ``on_click``; disabled
    rows do not activate. Hover has no palette role on a plain widget, so
    Enter swaps the row's palette to the hover fill and Leave restores it
    (the disabled row never hovers)."""

    def __init__(
        self,
        row: QWidget,
        entry: MenuItem | MenuSubmenu,
        *,
        rest: QPalette,
        hover: QPalette,
        dismiss: Callable[[], None],
        is_root: bool,
        host: _SubmenuHost,
        theme: ThemeName,
        build: Callable[..., QMenu],
    ) -> None:
        super().__init__(row)
        self._row = row
        self._entry = entry
        self._rest = rest
        self._hover = hover
        self._dismiss = dismiss
        self._is_root = is_root
        self._host = host
        self._theme = theme
        self._build = build
        #: The submenu panel this row opened last (rebuild only when hidden).
        self._submenu_panel: QMenu | None = None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter:
            disabled = isinstance(self._entry, MenuItem) and self._entry.disabled
            if self._row.isEnabled() and not disabled:
                self._row.setPalette(self._hover)
                self._row.setAutoFillBackground(True)
            if isinstance(self._entry, MenuSubmenu):
                if self._submenu_panel is None or not self._submenu_panel.isVisible():
                    self._open_submenu()  # ``mouseenter``
            elif self._is_root:
                self._host.close()
            return False
        if etype == QEvent.Type.Leave:
            self._row.setPalette(self._rest)
            self._row.setAutoFillBackground(False)
            return False
        if etype == QEvent.Type.MouseMove and isinstance(self._entry, MenuSubmenu):
            # Second hover signal: Enter only fires on a widget crossing, and
            # the menu can OPEN with the cursor already inside a row (no
            # crossing ever happens until the pointer leaves and comes back).
            # With mouse tracking on, a move inside the row opens the panel
            # exactly like a native menu's hover. The move is CONSUMED: the
            # row fully owns it, so QMenu's own tracking never re-acts on a
            # move over a widget-action row once the panel is open.
            if self._submenu_panel is None or not self._submenu_panel.isVisible():
                self._open_submenu()
            return True
        if etype == QEvent.Type.MouseButtonPress:
            if isinstance(self._entry, MenuSubmenu) and (
                self._submenu_panel is None or not self._submenu_panel.isVisible()
            ):
                self._open_submenu()  # a click opens it too, never only it
            return True  # - no focus steal
        if etype == QEvent.Type.MouseButtonRelease:
            entry = self._entry
            if isinstance(entry, MenuItem) and not entry.disabled:
                self._dismiss()  # ``dismiss``
                entry.on_click()  # ``entry.onClick``
                return True
        return False

    def _open_submenu(self) -> None:
        assert isinstance(self._entry, MenuSubmenu)
        submenu = self._build(
            self._entry.items,
            theme=self._theme,
            dismiss=self._dismiss,
            is_root=False,
            host=self._host,
        )
        origin, vw, vh = _viewport_origin()
        top_left = self._row.mapToGlobal(QPoint(0, 0))
        size = submenu.sizeHint()
        # Anchor the submenu just above and left of the row's right edge.
        left, top = place_at(
            top_left.x() + self._row.width() - 4 - origin.x(),
            top_left.y() - 5 - origin.y(),
            width=size.width(),
            height=size.height(),
            viewport_width=vw,
            viewport_height=vh,
            avoid_left=top_left.x() - origin.x(),
        )
        submenu.setMaximumHeight(max(24, vh - 12))
        # Use non-grabbing ToolTip flags on the submenu so the root QMenu keeps
        # the popup mouse grab: moving the pointer back to sibling rows in the
        # parent menu still delivers Enter/Hover events instead of trapping the
        # cursor inside the submenu.
        submenu.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        submenu.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        submenu.move(origin + QPoint(left, top))
        submenu.show()
        self._host.open(submenu)
        self._submenu_panel = submenu


def _separator_row(theme: ThemeName) -> QWidget:
    outer = QWidget()
    lay = QHBoxLayout(outer)
    lay.setContentsMargins(8, 5, 8, 5)
    lay.setSpacing(0)
    line = QWidget()
    line.setObjectName("sw-menu-sep")
    line.setFixedHeight(1)
    line.setPalette(_uniform_palette(theme, {QPalette.ColorRole.Window: _SEPARATOR_FILL[theme]}))
    line.setAutoFillBackground(True)  # the hairline is the row's own fill
    lay.addWidget(line)
    return outer


def _header_row(label: str, theme: ThemeName) -> QWidget:
    row = QWidget()
    row.setObjectName("sw-menu-header")
    lay = QHBoxLayout(row)
    lay.setContentsMargins(10, 5, 10, 2)
    lay.setSpacing(0)
    text = QLabel(label)
    text.setPalette(_uniform_palette(theme, {QPalette.ColorRole.WindowText: _HEADER_TEXT[theme]}))
    font = text.font()
    font.setPixelSize(11)
    font.setCapitalization(QFont.Capitalization.AllUppercase)  # ``text-transform``
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104.0)  # ``.04em``
    text.setFont(font)
    lay.addWidget(text)
    return row


def _item_row(
    entry: MenuItem | MenuSubmenu, theme: ThemeName
) -> tuple[QWidget, QPalette, QPalette]:
    row = QWidget()
    row.setObjectName("sw-menu-item")
    row.setAttribute(Qt.WidgetAttribute.WA_Hover, True)  # hover events drive the fill
    row.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # rows never focus
    lay = QHBoxLayout(row)
    lay.setContentsMargins(10, 6, 10, 6)
    lay.setSpacing(9)

    danger = isinstance(entry, MenuItem) and entry.danger
    disabled = isinstance(entry, MenuItem) and entry.disabled
    bg = colors_for(theme).window
    rest_text = _DISABLED_TEXT[theme] if disabled else _PANEL_TEXT[theme]
    rest = _uniform_palette(
        theme,
        {
            QPalette.ColorRole.Window: bg,
            QPalette.ColorRole.WindowText: rest_text,
        },
    )
    hover = _uniform_palette(
        theme,
        {
            QPalette.ColorRole.Window: _DANGER_FILL[theme] if danger else _HOVER_FILL[theme],
            QPalette.ColorRole.WindowText: _DANGER_TEXT[theme] if danger else rest_text,
        },
    )

    ico = QLabel()
    ico.setObjectName("sw-menu-ico")
    ico.setFixedSize(16, 16)
    ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
    icon_ink = _DISABLED_TEXT[theme] if disabled else _ICON_TEXT[theme]
    ico.setPalette(_uniform_palette(theme, {QPalette.ColorRole.WindowText: icon_ink}))
    if entry.icon:
        pix = _svg_pixmap(entry.icon, ink=icon_ink)
        if pix is not None:
            ico.setPixmap(pix)
        row.setProperty("sw_icon", entry.icon)  # source kept
    lay.addWidget(ico)

    lbl = QLabel(entry.label)
    lbl.setObjectName("sw-menu-lbl")
    lay.addWidget(lbl, 1)

    if isinstance(entry, MenuSubmenu):  
        arrow = QLabel("›")
        arrow.setObjectName("sw-menu-arrow")
        arrow.setContentsMargins(1, 0, 0, 0)
        arrow.setPalette(
            _uniform_palette(theme, {QPalette.ColorRole.WindowText: _ACCENT_TEXT[theme]})
        )
        lay.addWidget(arrow)
    else:
        if entry.shortcut:  # - displayed text, never a shortcut
            acc = QLabel(entry.shortcut)
            acc.setObjectName("sw-menu-acc")
            acc.setContentsMargins(5, 0, 0, 0)
            acc.setPalette(
                _uniform_palette(theme, {QPalette.ColorRole.WindowText: _ACCENT_TEXT[theme]})
            )
            acc_font = acc.font()
            acc_font.setPixelSize(12)
            acc.setFont(acc_font)
            lay.addWidget(acc)
        if disabled:
            row.setObjectName("sw-menu-item")
            row.setEnabled(False)
        if entry.danger:   
            row.setProperty("sw_danger", True)
    row.setPalette(rest)
    return (row, rest, hover)


def _populate(
    menu: QMenu,
    entries: Sequence[MenuEntry],
    *,
    theme: ThemeName,
    dismiss: Callable[[], None],
    is_root: bool,
    host: _SubmenuHost,
) -> None:
    palette = _panel_palette(theme)
    menu.setPalette(palette)
    menu.setAutoFillBackground(True)
    font = menu.font()
    font.setPixelSize(13)
    menu.setFont(font)
    menu.setMinimumWidth(200)
    menu.setMaximumWidth(320)
    prev_was_sep = True
    for entry in entries:
        if entry.kind == "sep":
            if prev_was_sep:
                continue
            prev_was_sep = True
            widget = _separator_row(theme)
            filter_ = None
        elif entry.kind == "header":
            prev_was_sep = False
            widget = _header_row(entry.label, theme)
            filter_ = None
        else:
            prev_was_sep = False
            widget, rest, hover = _item_row(entry, theme)  
            widget.setMouseTracking(True)  # hover Move reaches the filter
            filter_ = _RowFilter(
                widget,
                entry,
                rest=rest,
                hover=hover,
                dismiss=dismiss,
                is_root=is_root,
                host=host,
                theme=theme,
                build=_build_panel,
            )
            widget.installEventFilter(filter_)
        action = QWidgetAction(menu)
        action.setDefaultWidget(widget)
        menu.addAction(action)


class _SubmenuForwarder(QObject):
    """Route pointer hover/click events from root QMenu into an open ToolTip submenu."""

    def __init__(self, root_menu: QMenu, host: _SubmenuHost) -> None:
        super().__init__(root_menu)
        self._root = root_menu
        self._host = host
        self._hovered_row: QWidget | None = None

    @staticmethod
    def _row_at(submenu: QMenu, global_pt: QPoint) -> QWidget | None:
        local = submenu.mapFromGlobal(global_pt)
        if not submenu.rect().contains(local):
            return None
        w = submenu.childAt(local)
        while w is not None and w is not submenu:
            if w.objectName() == "sw-menu-item":
                return w
            w = w.parentWidget()
        return None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        del obj
        host = getattr(self, "_host", None)
        if host is None:
            return False
        sub = host.current
        if sub is None or not sub.isVisible():
            self._hovered_row = None
            return False
        etype = event.type()
        if etype not in (
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
        ):
            return False
        from PySide6.QtGui import QMouseEvent

        if not isinstance(event, QMouseEvent):
            return False
        gp = event.globalPosition().toPoint()
        if not sub.rect().contains(sub.mapFromGlobal(gp)):
            if self._hovered_row is not None:
                QApplication.sendEvent(self._hovered_row, QEvent(QEvent.Type.Leave))
                self._hovered_row = None
            return False
        row = self._row_at(sub, gp)
        if etype == QEvent.Type.MouseMove:
            if row is not self._hovered_row:
                if self._hovered_row is not None:
                    QApplication.sendEvent(self._hovered_row, QEvent(QEvent.Type.Leave))
                self._hovered_row = row
                if row is not None:
                    QApplication.sendEvent(row, QEvent(QEvent.Type.Enter))
            return True
        if row is not None:
            QApplication.sendEvent(row, event)
        return True


def _build_panel(
    entries: Sequence[MenuEntry],
    *,
    theme: ThemeName,
    dismiss: Callable[[], None],
    is_root: bool,
    host: _SubmenuHost,
) -> QMenu:
    menu = QMenu()
    menu.setObjectName("sw-menu")  
    _populate(
        menu,
        entries,
        theme=theme,
        dismiss=dismiss,
        is_root=is_root,
        host=host,
    )
    if is_root:
        # Hiding the root closes the submenu and drops its listeners.
        menu.aboutToHide.connect(host.close)
        menu._sw_host = host  # type: ignore[attr-defined]
        fwd = _SubmenuForwarder(menu, host)
        menu.installEventFilter(fwd)
        menu._sw_sub_fwd = fwd  # type: ignore[attr-defined]
    return menu


class _RootHolder:
    """Carries the root panel's ``close`` to rows built before the root exists.

    The panel assigns itself onto the holder once built, so row handlers can
    close the whole menu without keeping a reference to the panel itself.
    """

    def __init__(self) -> None:
        self.menu: QMenu | None = None

    def close(self) -> None:
        if self.menu is not None:
            self.menu.close()


def build_context_menu(
    entries: Sequence[MenuEntry],
    *,
    theme: ThemeName = "light",
) -> QMenu:
    """Returns the not-yet-shown root panel (``show_context_menu`` popups it);
    and callers can still find them, and the panel/row colours come from
    QPalettes built for ``theme``."""
    host = _SubmenuHost()
    root = _RootHolder()
    menu = _build_panel(
        entries,
        theme=theme,
        dismiss=root.close,  # a callback that closes the enclosing scope
        is_root=True,
        host=host,
    )
    root.menu = menu
    return menu


def show_context_menu(
    client_x: int,
    client_y: int,
    entries: Sequence[MenuEntry],
    *,
    theme: ThemeName = "light",
) -> ContextMenuHandle:
    """Renders ``entries`` at ``(client_x, client_y)`` through a non-blocking
    ``QMenu.popup`` and returns the close handle."""
    menu = build_context_menu(entries, theme=theme)
    origin, vw, vh = _viewport_origin()
    menu.setMaximumHeight(max(24, vh - 12))  
    menu_layout = menu.layout()
    if menu_layout is not None:
        menu_layout.activate()
    size = menu.sizeHint()
    left, top = place_at(
        client_x - origin.x(),
        client_y - origin.y(),
        width=size.width(),
        height=size.height(),
        viewport_width=vw,
        viewport_height=vh,
    )
    menu.popup(origin + QPoint(left, top))  # non-blocking
    def _close() -> None:
        menu.close()

    return ContextMenuHandle(menu=menu, close=_close)
