# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A non-blocking overlay that makes every command reachable by name instead of hunting through
ribbon tabs. Only one palette can be open at a time: the module remembers the close callable
of the live palette, and opening a new one closes the previous first."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.dialog_shell import _viewport_bounds
from solidwriting.ui.i18n import tl
from solidwriting.ui.mobile_sheet import (
    SheetChrome,
    SwipeDismissFilter,
    compact_mobile_typography,
    install_touch_scroll,
    is_mobile_viewport,
    keyboard_bottom_inset,
    sheet_top_inset,
)
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    scrollbar_stylesheet,
)
from solidwriting.ui.responsive import clamp_dialog_size
from solidwriting.ui.surface_manager import (
    ManagedSurface,
    SurfaceHandle,
    handle_escape,
    open_surface,
)
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "CommandPaletteHandle",
    "PaletteCommand",
    "show_command_palette",
]

#: The backdrop fill - a dim charcoal at 28% alpha in both themes:
#: Qt reads an eight-digit hex as ``#AARRGGBB``, so alpha 71 (.28 * 255) leads.
_BACKDROP_COLOR: Final[str] = "#4714161a"

_BOX_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_INPUT_BASE: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_INPUT_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_HINT_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}
_HINT_TEXT_SEL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).selection_ink for theme in THEME_NAMES
}
_ROW_SELECTED: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).selection_fill for theme in THEME_NAMES
}
_ROW_SELECTED_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).selection_ink for theme in THEME_NAMES
}

#: Empty-state text, from the muted ink token on every theme.
_EMPTY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: An unselected row paints no colour of its own.
_TRANSPARENT: Final[str] = "#00000000"

ROW_CAP: int = 400

_active_palette_close: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PaletteCommand:

    id: str
    label: str
    hint: str | None = None
    run: Callable[[], None]


class _WidgetSurface:

    def __init__(self, widget: QWidget) -> None:
        self._widget = widget

    def set_z_index(self, z_index: int) -> None:
        del z_index
        self._widget.raise_()

    def is_connected(self) -> bool:
        """False once Qt has destroyed the palette."""
        return shiboken6.isValid(self._widget)


def _row_palette(theme: ThemeName, selected: bool) -> QPalette:
    """The palette a row fills itself with.

    The row paints its own ``Window`` (fully transparent when it is not the
    selection, so the box shows through; the selected fill when it is)
    and carries the box's ``WindowText`` so its labels keep reading on the
    painted surface.
    """
    fill = _ROW_SELECTED[theme] if selected else _TRANSPARENT
    ink = _ROW_SELECTED_TEXT[theme] if selected else _BOX_TEXT[theme]
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: fill,
            QPalette.ColorRole.WindowText: ink,
        },
    )


class _ItemRow(QWidget):
    """``mousedown`` → :attr:`pressed` ( ``run_at(i)``), ``mousemove`` →
    :attr:`hovered` ( ``set_sel(i)``); mouse tracking is on because Qt only
    delivers moves with it."""

    pressed = Signal(int)
    hovered = Signal(int)

    def __init__(self, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._index = index
        self.setMouseTracking(True)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit(self._index)  
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        del event
        self.hovered.emit(self._index)  


class _PaletteWindow(QDialog):

    backdrop_clicked = Signal()

    box: QWidget | None = None

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """Fill the translucent backdrop from the ``Window`` role.

        The window keeps ``WA_TranslucentBackground``, and a translucent
        top-level paints nothing by itself: the dimming colour reaches the
        screen only here.
        """
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.palette().color(QPalette.ColorRole.Window))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        local = QPoint(int(event.position().x()), int(event.position().y()))
        if self.box is not None and self.box.geometry().contains(local):
            super().mousePressEvent(event)
            return
        self.backdrop_clicked.emit()
        event.accept()


class _InputFilter(QObject):
    """Move the selection with ``ArrowDown``/``ArrowUp``, run it with ``Enter``,
    and defer to the surface manager on Escape. Handled keys are consumed so
    they never reach the editor."""

    def __init__(
        self,
        down: Callable[[], None],
        up: Callable[[], None],
        enter: Callable[[], None],
        escape: Callable[[], bool],
    ) -> None:
        super().__init__()
        self._down = down
        self._up = up
        self._enter = enter
        self._escape = escape

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        if event.type() != QEvent.Type.KeyPress or not isinstance(event, QKeyEvent):
            return False
        key = event.key()
        if key == Qt.Key.Key_Down:
            self._down()
        elif key == Qt.Key.Key_Up:
            self._up()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._enter()
        elif key in (Qt.Key.Key_Escape, Qt.Key.Key_Back):
            self._escape()  # the surface manager closes the topmost
        else:
            return False
        return True  # handled keys are consumed before the editor sees them


@dataclass(frozen=True, slots=True)
class CommandPaletteHandle:

    dialog: QDialog
    input: QLineEdit
    list_area: QScrollArea
    filtered: Callable[[], tuple[PaletteCommand, ...]]
    rows: Callable[[], tuple[QWidget, ...]]
    sel: Callable[[], int]
    empty_shown: Callable[[], bool]
    render: Callable[[], None]
    set_sel: Callable[[int], None]
    run_at: Callable[[int], None]
    close: Callable[..., None]


def _score(c: PaletteCommand, tokens: Sequence[str]) -> bool:
    hay = f"{c.label} {c.hint or ''}".lower()
    return all(token in hay for token in tokens)


def show_command_palette(
    commands: Sequence[PaletteCommand],
    *,
    on_close: Callable[[], None] | None = None,
    theme: ThemeName = "light",
    initial_query: str = "",
) -> CommandPaletteHandle:
    """
    Non-blocking; runs the chosen command and closes. Only one palette may be
    open at a time.
    """
    global _active_palette_close
    if _active_palette_close is not None:
        _active_palette_close()

    all_commands = tuple(commands)
    return_focus = QApplication.focusWidget()
    closed = False
    surface: SurfaceHandle | None = None

    window = _PaletteWindow()  # backdrop + box
    window.setWindowFlag(Qt.WindowType.FramelessWindowHint)
    window.setObjectName("sw-palette-backdrop")
    
    window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    window.setAccessibleName("Command palette")
    window.setPalette(palette_with(theme, {QPalette.ColorRole.Window: _BACKDROP_COLOR}))

    vx, vy, vw, vh = _viewport_bounds(window)
    window.setFixedSize(vw, vh)  # ``inset:0`` - the backdrop fills it
    window.move(vx, vy)
    mobile = is_mobile_viewport(vw, vh, window)

    box = QWidget(window)
    box.setObjectName("sw-palette")
    box.setProperty("role", "dialog")
    box.setAccessibleName("Command palette")
    window.box = box
    box_palette = palette_with(
        theme,
        {
            QPalette.ColorRole.Window: colors_for(theme).window,
            QPalette.ColorRole.WindowText: _BOX_TEXT[theme],
        },
    )
    box.setPalette(box_palette)
    box.setAutoFillBackground(True)
    box_font = box.font()
    box_font.setPixelSize(13)  # 13 px palette face
    box.setFont(box_font)

    box_lay = QVBoxLayout(box)
    box_lay.setContentsMargins(0, 0, 0, 0)
    box_lay.setSpacing(0)
    chrome: SheetChrome | None = None
    if mobile:
        chrome = SheetChrome(
            prefix="sw-palette",
            title=tl("Commands"),
            theme=theme,
            parent=box,
        )
        box_lay.addWidget(chrome)

    input_el = QLineEdit()
    input_el.setObjectName("sw-palette-input")
    input_el.setPlaceholderText(tl("Type a command…"))
    input_el.setAccessibleName("Type a command")
    input_el.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Base: _INPUT_BASE[theme],
                QPalette.ColorRole.Text: _INPUT_TEXT[theme],
            },
        )
    )
    input_font = input_el.font()
    input_font.setPixelSize(15)  # 15 px input face
    input_el.setFont(input_font)
    if mobile:
        input_el.setMinimumHeight(44)
    box_lay.addWidget(input_el)

    list_area = QScrollArea()  # ``sw-palette-list``
    list_area.setObjectName("sw-palette-list")
    list_area.setWidgetResizable(True)
    list_area.setFrameShape(QScrollArea.Shape.NoFrame)
    list_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    list_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    list_area.setPalette(box_palette)  # the viewport must not out-paint the box
    bar_qss = scrollbar_stylesheet(theme)
    list_area.verticalScrollBar().setStyleSheet(bar_qss)
    list_area.horizontalScrollBar().setStyleSheet(bar_qss)
    box_lay.addWidget(list_area, 1)
    container = QWidget()
    container.setPalette(box_palette)
    container.setAutoFillBackground(True)
    container.setMinimumWidth(0)
    container_lay = QVBoxLayout(container)
    container_lay.setContentsMargins(
        *( (4, 4, 4, 4) if mobile else (6, 6, 6, 6) )
    )
    container_lay.setSpacing(0)
    list_area.setWidget(container)
    if mobile:
        install_touch_scroll(list_area, vertical=True, horizontal=False)

    top = QVBoxLayout(window)
    top.setSpacing(0)
    if mobile:
        bottom_inset = keyboard_bottom_inset(window)
        max_w = max(1, vw - 16)
        max_h = max(160, vh - sheet_top_inset(vh) - 8 - bottom_inset)
        box_width, box_max_h = clamp_dialog_size(max_w, max_h, vw, vh, margin=16)
        box_width = max(1, min(box_width, max_w))
        box_max_h = max(160, min(box_max_h, max_h))
        box.setFixedWidth(box_width)
        box.setMaximumHeight(box_max_h)
        top.setContentsMargins(8, sheet_top_inset(vh), 8, 8 + bottom_inset)
        top.addWidget(box, 0)
        top.addStretch(1)
    else:
        box_max_h = max(180, int(vh * 0.64))
        box.setFixedWidth(min(560, int(vw * 0.92)))
        box.setMaximumHeight(box_max_h)
        top.setContentsMargins(0, int(vh * 0.12), 0, 0)
        top.addWidget(box, 0, Qt.AlignmentFlag.AlignHCenter)
        top.addStretch(1)

    empty_label: QLabel | None = None
    filtered_cmds: tuple[PaletteCommand, ...] = ()
    row_widgets: list[_ItemRow] = []
    sel_index = 0

    def close(restore_focus: bool = True) -> None:
        global _active_palette_close
        nonlocal closed, surface
        if closed:
            return
        closed = True
        if _active_palette_close is close:
            _active_palette_close = None
        if surface is not None:
            surface.release()
        window.close()
        window.deleteLater()
        if restore_focus and return_focus is not None and shiboken6.isValid(return_focus):
            return_focus.setFocus()
        if on_close is not None:
            on_close()

    _active_palette_close = close
    surface = open_surface(
        ManagedSurface(el=_WidgetSurface(window), close=close, kind="overlay")
    )
    if chrome is not None:
        chrome.close_button.clicked.connect(lambda: close())
        swipe_filter = SwipeDismissFilter(window, lambda: close())
        swipe_filter.attach(chrome.grip)
        swipe_filter.attach(chrome.header)
        swipe_filter.attach(chrome.title_label)
        chrome.installEventFilter(swipe_filter)

    def rows() -> tuple[QWidget, ...]:
        return tuple(row_widgets)

    def filtered() -> tuple[PaletteCommand, ...]:
        return filtered_cmds

    def sel() -> int:
        return sel_index

    def empty_shown() -> bool:
        return empty_label is not None

    def paint_row(row: _ItemRow, selected: bool) -> None:
        """Fills the row from its ``sel`` state and repaints its hint label.

        The ``.sel`` background and the darker ``.sel .hint`` text are one
        state, so they always move together.
        """
        row.setPalette(_row_palette(theme, selected))
        row.setAutoFillBackground(selected)  # an unselected row paints nothing
        hint_color = _HINT_TEXT_SEL[theme] if selected else _HINT_TEXT[theme]
        for lab in row.findChildren(QLabel):
            if lab.objectName() == "hint":
                lab.setPalette(
                    palette_with(theme, {QPalette.ColorRole.WindowText: hint_color})
                )

    def set_sel(i: int) -> None:
        nonlocal sel_index
        if i == sel_index or i < 0 or i >= len(filtered_cmds):
            return
        row_widgets[sel_index].setProperty("selected", False)
        paint_row(row_widgets[sel_index], False)
        sel_index = i
        row = row_widgets[sel_index]
        row.setProperty("selected", True)
        paint_row(row, True)
        list_area.ensureWidgetVisible(row)  # ``scrollIntoView``

    def run_at(i: int) -> None:
        cmd = filtered_cmds[i] if 0 <= i < len(filtered_cmds) else None
        # The command decides where focus belongs; restoring first
        # would steal it back.
        close(restore_focus=cmd is None)  # ``close({restoreFocus:!cmd})``
        if cmd is not None:
            cmd.run()  

    def _sync_box_height() -> None:
        """Fit the palette height tightly to visible results without leaving dead space."""
        pad_v = 8 if mobile else 12
        chrome_h = chrome.sizeHint().height() if chrome is not None else 0
        input_h = max(44 if mobile else 36, input_el.sizeHint().height())
        if empty_label is not None:
            list_h = max(40, empty_label.sizeHint().height() + pad_v + 12)
        else:
            sample = row_widgets[:12]
            if not sample:
                list_h = 44
            else:
                row_sum = sum(max(44 if mobile else 34, r.sizeHint().height()) for r in sample)
                if len(row_widgets) > len(sample):
                    list_h = box_max_h
                else:
                    list_h = row_sum + pad_v + 4
        target_h = min(box_max_h, max(chrome_h + input_h + 44, chrome_h + input_h + list_h + 4))
        box.setFixedHeight(target_h)

    def render() -> None:
        nonlocal filtered_cmds, sel_index, empty_label, row_widgets
        query = input_el.text().lower()
        tokens = [t for t in query.split() if t]
        if not tokens:
            filtered_cmds = all_commands[:ROW_CAP]
        else:
            filtered_cmds = tuple(c for c in all_commands if _score(c, tokens))[:ROW_CAP]
        sel_index = 0
        while container_lay.count():
            item = container_lay.takeAt(0)
            if item is not None and item.widget() is not None:
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
        empty_label = None
        row_widgets = []
        if len(filtered_cmds) == 0:
            empty_label = QLabel(tl("No matching commands."))
            empty_label.setObjectName("sw-palette-empty")
            empty_label.setPalette(
                palette_with(theme, {QPalette.ColorRole.WindowText: _EMPTY_TEXT[theme]})
            )
            empty_font = empty_label.font()
            empty_font.setPixelSize(12)  # 12.5 px floors to 12
            empty_label.setFont(empty_font)
            container_lay.addWidget(empty_label)
            _sync_box_height()
            return
        for i, c in enumerate(filtered_cmds):  
            row = _ItemRow(i)
            row.setObjectName("sw-palette-item")
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            row.setMinimumWidth(0)
            if mobile:
                row.setMinimumHeight(44)
            row.setProperty("selected", i == sel_index)  
            line = QVBoxLayout(row)
            line.setContentsMargins(
                *( (8, 6, 8, 6) if mobile else (10, 8, 10, 8) )
            )
            line.setSpacing(0)
            lbl = QLabel(c.label)  
            lbl.setObjectName("lbl")
            lbl.setMinimumWidth(0)
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            # The ribbon carries titles up to 128 chars (the Page layout one);
            # an unwrapped QLabel would clip them mid-word. Elide at the box's
            # DESIGN width (box.width() is not laid out yet at first render)
            # and keep the full text in a tooltip: one line, no layout growth.
            design_width = (vw - 16) if mobile else min(560, int(vw * 0.92))
            available = max(80, design_width - 46)
            # Measure with the BOX font (13px, set before render): the label's
            # own construction-time metrics predate font propagation and
            # under-report by ~10%, which let the widest titles clip.
            metrics = box.fontMetrics()
            if metrics.horizontalAdvance(c.label) > available:
                elided = metrics.elidedText(
                    c.label, Qt.TextElideMode.ElideRight, available
                )
                lbl.setText(elided)
                lbl.setToolTip(c.label)
            line.addWidget(lbl)
            if c.hint:  
                hint = QLabel(c.hint)
                hint.setObjectName("hint")
                hint.setMinimumWidth(0)
                hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                hint_font = hint.font()
                hint_font.setPixelSize(11)  # 11.5 px floors to 11
                hint.setFont(hint_font)
                line.addWidget(hint)
            paint_row(row, i == sel_index)
            row.pressed.connect(run_at)  # ``mousedown`` → ``run_at(i)````
            row.hovered.connect(set_sel)  # ``mousemove`` → ``set_sel(i)````
            row_widgets.append(row)
            container_lay.addWidget(row)
        container_lay.addStretch(1)
        _sync_box_height()

    input_filter = _InputFilter(
        lambda: set_sel(min(sel_index + 1, len(filtered_cmds) - 1)),  
        lambda: set_sel(max(sel_index - 1, 0)),  
        lambda: run_at(sel_index),
        handle_escape,  # the surface manager closes the topmost
    )
    input_filter.setParent(input_el)  # keep the filter alive with the input
    input_el.installEventFilter(input_filter)
    input_el.textChanged.connect(lambda _t: render())
    window.backdrop_clicked.connect(lambda: close())

    if initial_query:
        input_el.setText(initial_query)
    else:
        render()
    if mobile:
        compact_mobile_typography(box)
    window.show()
    input_el.setFocus()

    return CommandPaletteHandle(
        dialog=window,
        input=input_el,
        list_area=list_area,
        filtered=filtered,
        rows=rows,
        sel=sel,
        empty_shown=empty_shown,
        render=render,
        set_sel=set_sel,
        run_at=run_at,
        close=close,
    )
