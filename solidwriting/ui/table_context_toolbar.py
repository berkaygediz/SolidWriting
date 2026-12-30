# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Table context toolbar - the Qt body."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt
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

from solidwriting.ui.context_toolbar import BUILTIN_CONTEXT_TOOLBAR_PRIORITIES, ContextToolbar
from solidwriting.ui.floating_bar_position import AnchorRect, BarSize, Viewport, place_selection_bar
from solidwriting.ui.icons import ICONS
from solidwriting.ui.native_theme import THEME_NAMES, ThemeName, palette_with, theme_pick
from solidwriting.ui.ribbon_widgets import set_control_icon
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "TableContextToolbar",
    "TableContextToolbarActions",
    "TableContextToolbarDeps",
    "create_table_context_toolbar",
]

#: Bar ground, frame edge and text, per theme. The frame is the one
#: piece no palette role paints, so it rides the bar's stylesheet.
_BAR_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}
_BAR_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_BAR_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: Button hover ground, per theme.
_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}

#: Danger button hover ground and ink.
_DANGER_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_fill for theme in THEME_NAMES
}
_DANGER_HOVER_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_ink for theme in THEME_NAMES
}

#: Separator ground, per theme.
_SEP_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}

_ICON_BUTTON_PX: Final = 28
_TOUCH_BUTTON_PX: Final = 44
_ICON_PX: Final = 16
_TOUCH_ICON_PX: Final = 18
_SEP_WIDTH: Final = 1
_SEP_HEIGHT: Final = 18

#: ``(action id, ICONS key, tooltip, danger)``; ``None`` is a separator. The
#: action ids are the ``TableContextToolbarActions`` field names, so the
#: buttons dict keys and the action seam stay one vocabulary - the ICONS keys
_TABLE_BAR_ITEMS: Final[tuple[tuple[str, str, str, bool] | None, ...]] = (
    ("merge_cells", "mergeCells", "Merge cells", False),
    None,
    ("insert_row_above", "rowAbove", "Insert row above", False),
    ("insert_row_below", "rowBelow", "Insert row below", False),
    ("insert_column_left", "colLeft", "Insert column left", False),
    ("insert_column_right", "colRight", "Insert column right", False),
    None,
    ("delete_row", "deleteRow", "Delete rows", True),
    ("delete_column", "deleteCol", "Delete columns", True),
)


#: The bar frame paints its own ground and edge; no palette role carries a border.
_BAR_RADIUS: Final = 6.0
#: The icon button face paints its own rounded ground.
_BUTTON_RADIUS: Final = 4.0


class _Bar(QWidget):
    """The ``sw-ctxbar sw-iconbar`` host: a rounded ground with an edge stroke."""

    __slots__ = ("_fill", "_edge")

    def __init__(self, fill: str, edge: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fill = QColor(fill)
        self._edge = QColor(edge)

    def set_colors(self, fill: str, edge: str) -> None:
        self._fill = QColor(fill)
        self._edge = QColor(edge)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), _BAR_RADIUS, _BAR_RADIUS
        )
        painter.fillPath(path, self._fill)
        painter.setPen(self._edge)
        painter.drawPath(path)


class _BarButton(QPushButton):
    """A bar button face with a rounded ground from its palette."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(
            QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), _BUTTON_RADIUS, _BUTTON_RADIUS
        )
        painter.fillPath(path, self.palette().color(QPalette.ColorRole.Button))
        option = QStyleOptionButton()
        self.initStyleOption(option)
        self.style().drawControl(QStyle.ControlElement.CE_PushButtonLabel, option, painter, self)


@dataclass(frozen=True, slots=True, kw_only=True)
class TableContextToolbarActions:
    """``TableContextToolbarActions`` - one callable per button."""

    merge_cells: Callable[[], None]
    insert_row_above: Callable[[], None]
    insert_row_below: Callable[[], None]
    insert_column_left: Callable[[], None]
    insert_column_right: Callable[[], None]
    delete_row: Callable[[], None]
    delete_column: Callable[[], None]
    split_cells: Callable[[], None] | None = None
    repeat_header: Callable[[], None] | None = None
    table_properties: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class TableContextToolbarDeps:
    """``TableContextToolbarDeps`` plus the focus seam (format bar's act)."""

    #: Viewport rect of the table cell(s) selection, or ``None`` (``anchorRect``).
    anchor_rect: Callable[[], AnchorRect | None]
    #: The action dispatchers.
    actions: TableContextToolbarActions
    #: Return caret focus to the editor after an action ran.
    focus: Callable[[], None]
    #: Optional predicate telling whether multiple cells are selected (enables Merge).
    is_multi_cell: Callable[[], bool] | None = None
    #: Optional live theme getter so the bar tracks runtime Light/Dark switches.
    get_theme: Callable[[], ThemeName] | None = None


def _button_palette(theme: ThemeName, *, hover: bool = False, danger: bool = False) -> QPalette:
    """One bar button's ground and ink.

    The resting button uses the bar's own ground; the hover states swap in
    their fills.
    """
    if hover and danger:
        ground, ink = theme_pick(_DANGER_HOVER_FILL, theme), theme_pick(_DANGER_HOVER_TEXT, theme)
    elif hover:
        ground, ink = theme_pick(_HOVER_FILL, theme), theme_pick(_BAR_TEXT, theme)
    else:
        ground, ink = theme_pick(_BAR_FILL, theme), theme_pick(_BAR_TEXT, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
        },
    )


def _window_viewport() -> Viewport:
    """The format bar's default viewport - the primary screen (its DEV 9)."""
    screen = QApplication.primaryScreen()
    if screen is None:  # pragma: no cover - offscreen Qt always has a screen
        return Viewport(width=1024.0, height=768.0)
    geo = screen.availableGeometry()
    return Viewport(width=float(geo.width()), height=float(geo.height()))


class _CtxHover(QObject):
    """Button hover, including the danger variant, as an event filter.

    The format bar uses the same idiom; no pressed state is needed.
    """

    def __init__(
        self,
        button: QPushButton,
        get_theme: Callable[[], ThemeName],
        danger: bool,
    ) -> None:
        super().__init__(button)
        self._button = button
        self._get_theme = get_theme
        self._danger = danger
        button.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter:
            self._button.setPalette(
                _button_palette(self._get_theme(), hover=True, danger=self._danger)
            )
            return False
        if etype == QEvent.Type.Leave:
            self._button.setPalette(_button_palette(self._get_theme()))
            return False
        return False


class _TableBar:
    """The ``sw-ctxbar sw-iconbar`` strip: show-measure-place, hide, destroy.

    Same shape as the format bar's private ``_FloatingBar`` (show → measure →
    :func:`place_selection_bar`), with the ctxbar's rounded frame painted by
    one small stylesheet - the only chrome no palette role carries.
    """

    __slots__ = ("_lay", "_shown", "el")

    def __init__(
        self,
        *,
        aria_label: str,
        theme: ThemeName,
        parent: QWidget | None = None,
    ) -> None:
        el = _Bar(theme_pick(_BAR_FILL, theme), theme_pick(_BAR_EDGE, theme), parent)
        if parent is None:
            el.setWindowFlags(
                Qt.WindowType.Tool
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowDoesNotAcceptFocus
            )
            el.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        el.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        el.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        el.setObjectName("sw-ctxbar")
        el.setProperty("role", "toolbar")
        el.setAccessibleName(aria_label)
        el.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # never steal the selection
        el.setVisible(False)
        lay = QHBoxLayout(el)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        bar_font = el.font()
        bar_font.setFamilies(["Arial", "sans-serif"])
        bar_font.setPixelSize(13)
        el.setFont(bar_font)
        self.el = el
        self._lay = lay
        self._shown = False

    @property
    def layout(self) -> QHBoxLayout:
        """The button row (the builder adds into it)."""
        return self._lay

    def place(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        """Show, measure, and position cleanly (as viewport child when parented)."""
        parent = self.el.parentWidget()
        mobile = parent is not None and 0 < parent.width() < 560
        btn_px = _TOUCH_BUTTON_PX if mobile else _ICON_BUTTON_PX
        icon_px = _TOUCH_ICON_PX if mobile else _ICON_PX
        for btn in self.el.findChildren(QPushButton, "sw-iconbtn"):
            if btn.width() != btn_px or btn.height() != btn_px:
                btn.setFixedSize(btn_px, btn_px)
                btn.setIconSize(QSize(icon_px, icon_px))
        self._lay.activate()
        self.el.adjustSize()
        size = self.el.sizeHint()
        if parent is not None:
            max_w = max(120, parent.width() - 16)
            eff_w = min(size.width(), max_w)
            if mobile:
                left = max(8, (parent.width() - eff_w) // 2)
                top = max(8, parent.height() - size.height() - 10)
                self.el.resize(eff_w, size.height())
                self.el.move(int(left), int(top))
                self.el.raise_()
                self.el.show()
                self._shown = True
                return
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
                BarSize(width=float(eff_w), height=float(size.height())),
                local_vp,
                gap=8.0,
                margin=8.0,
                top_guard=8.0,
                mode="above",
            )
            self.el.resize(eff_w, size.height())
            self.el.move(int(placement.left), int(placement.top))
            self.el.raise_()
            self.el.show()
            self._shown = True
            return
        self.el.show()
        self._shown = True
        placement = place_selection_bar(
            anchor,
            BarSize(width=float(size.width()), height=float(size.height())),
            viewport if viewport is not None else _window_viewport(),
            gap=8.0,
            margin=8.0,
            top_guard=56.0,
            mode="above",
        )
        self.el.move(int(placement.left), int(placement.top))

    def hide(self) -> None:
        """Idempotent, as the format bar's."""
        if not self._shown:
            return
        self._shown = False
        self.el.hide()

    def destroy(self) -> None:
        """Hide + deferred delete."""
        self._shown = False
        self.el.hide()
        if shiboken6.isValid(self.el):
            self.el.deleteLater()


@dataclass(frozen=True, slots=True, kw_only=True)
class TableContextToolbar:

    id: str
    priority: int
    deps: TableContextToolbarDeps
    fb: _TableBar
    #: The bar host widget (``fb.el``).
    bar: QWidget
    #: Built buttons by action id (the ``TableContextToolbarActions`` fields).
    buttons: Mapping[str, QPushButton]
    #: The ``.sep`` dividers in build order.
    separators: tuple[QFrame, ...]
    #: Action id -> icon key so live theme switches re-tint SVG glyphs cleanly.
    icon_keys: Mapping[str, str] = MappingProxyType({})
    #: Mutable 1-element list holding the bar's currently painted theme.
    _active_theme: list[ThemeName] = None  # type: ignore[assignment]

    def resolve(self) -> AnchorRect | None:
        """The live cell(s) selection rect, or ``None``."""
        return self.deps.anchor_rect()

    def apply_theme(self, theme: ThemeName) -> None:
        """Update bar fill, border, button palettes, separator ink, and SVG glyphs."""
        self.fb.el.set_colors(theme_pick(_BAR_FILL, theme), theme_pick(_BAR_EDGE, theme))
        pal = _button_palette(theme)
        for action_id, btn in self.buttons.items():
            btn.setPalette(pal)
            icon_key = self.icon_keys.get(action_id)
            if icon_key and icon_key in ICONS:
                ink = theme_pick(_BAR_TEXT, theme)
                set_control_icon(btn, ICONS[icon_key].replace("currentColor", ink), _ICON_PX)
        sep_pal = palette_with(theme, {QPalette.ColorRole.Window: theme_pick(_SEP_FILL, theme)})
        for s in self.separators:
            s.setPalette(sep_pal)
        if self._active_theme is not None:
            self._active_theme[0] = theme

    def show(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        """Place above the cell pick, sync theme, and reflect multi-cell merge availability."""
        if self.deps.get_theme is not None and self._active_theme is not None:
            want = self.deps.get_theme()
            if want != self._active_theme[0]:
                self.apply_theme(want)
        merge_btn = self.buttons.get("merge_cells")
        if merge_btn is not None and self.deps.is_multi_cell is not None:
            merge_btn.setEnabled(bool(self.deps.is_multi_cell()))
        self.fb.place(anchor, viewport)

    def hide(self) -> None:
        self.fb.hide()

    def destroy(self) -> None:
        self.fb.destroy()


def _conforms(toolbar: TableContextToolbar) -> ContextToolbar:
    """Structural conformance to ``ContextToolbar``."""
    return toolbar


def create_table_context_toolbar(
    deps: TableContextToolbarDeps,
    *,
    theme: ThemeName = "light",
    parent: QWidget | None = None,
) -> TableContextToolbar:
    fb = _TableBar(aria_label="Table", theme=theme, parent=parent)
    bar = fb.el
    lay = fb.layout

    active_theme: list[ThemeName] = [theme]
    live_theme = deps.get_theme or (lambda: active_theme[0])

    def act(run: Callable[[], None]) -> None:
        """Run one edit, then hand focus back to the editor."""
        run()
        deps.focus()

    icon_keys: dict[str, str] = {}

    def button(action_id: str, icon_key: str, title: str, danger: bool) -> QPushButton:
        """An icon-only button face."""
        b = _BarButton()
        b.setObjectName("sw-iconbtn")
        b.setProperty("danger", bool(danger))
        b.setToolTip(title)
        b.setFixedSize(_ICON_BUTTON_PX, _ICON_BUTTON_PX)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setAutoFillBackground(True)
        b.setPalette(_button_palette(theme))
        _CtxHover(b, live_theme, danger)
        set_control_icon(
            b, ICONS[icon_key].replace("currentColor", theme_pick(_BAR_TEXT, theme)), _ICON_PX
        )
        icon_keys[action_id] = icon_key
        action = getattr(deps.actions, action_id)
        b.clicked.connect(lambda _checked=False, fn=action: act(fn))
        lay.addWidget(b)
        return b

    def sep() -> QFrame:
        """The separator divider."""
        s = QFrame()
        s.setObjectName("sep")
        s.setFixedSize(_SEP_WIDTH, _SEP_HEIGHT)
        s.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        s.setAutoFillBackground(True)
        s.setPalette(palette_with(theme, {QPalette.ColorRole.Window: theme_pick(_SEP_FILL, theme)}))
        lay.addWidget(s)
        return s

    buttons: dict[str, QPushButton] = {}
    separators: list[QFrame] = []
    for item in _TABLE_BAR_ITEMS:
        if item is None:
            separators.append(sep())
            continue
        action_id, icon_key, title, danger = item
        buttons[action_id] = button(action_id, icon_key, title, danger)

    extra_specs: tuple[tuple[str, str, str], ...] = (
        ("split_cells", "splitCells", "Split cells\u2026"),
        ("repeat_header", "repeatHeader", "Repeat header row"),
        ("table_properties", "settings", "Table properties\u2026"),
    )
    has_extra = any(getattr(deps.actions, aid, None) is not None for aid, _ik, _t in extra_specs)
    if has_extra:
        separators.append(sep())
        for action_id, icon_key, title in extra_specs:
            if getattr(deps.actions, action_id, None) is not None:
                buttons[action_id] = button(action_id, icon_key, title, False)

    built = TableContextToolbar(
        id="table",
        priority=BUILTIN_CONTEXT_TOOLBAR_PRIORITIES["table"],  # (28)
        deps=deps,
        fb=fb,
        bar=bar,
        buttons=MappingProxyType(buttons),
        separators=tuple(separators),
        icon_keys=MappingProxyType(icon_keys),
        _active_theme=active_theme,
    )
    _conforms(built)  # the ContextToolbar contract is satisfied
    return built
