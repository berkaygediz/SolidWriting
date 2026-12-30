# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""The SDT chooser popup."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

import shiboken6
from PySide6.QtCore import QDate, QEvent, QObject, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import (
    find_sdt_ranges,
    sdt_at_position,
    set_sdt_content,
    toggle_sdt_checkbox,
)
from solidwriting.editor.state import Command
from solidwriting.layout.geometry import CaretRect, caret_rect
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.document import Document
from solidwriting.model.ops import slice_runs
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtProps, SdtType
from solidwriting.model.text import block_by_id, text_of_runs
from solidwriting.ui.mobile_sheet import (
    compact_mobile_typography,
    install_touch_scroll,
    is_mobile_viewport,
)
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    theme_pick,
)
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "SdtPopup",
    "SdtPopupDeps",
    "format_date_text",
]

_CHOOSER_TYPES: Final[tuple[SdtType, ...]] = ("dropDown", "comboBox", "date")

_PANEL_GAP_PX: Final = 4

_PANEL_MAX_HEIGHT_PX: Final = 240

_PANEL_MIN_WIDTH_PX: Final = 160

_PANEL_PADDING_PX: Final = 4

#: Empty-state label text, per theme.
_EMPTY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: List-row hover fill, per theme.
_ITEM_HOVER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}

#: Panel text: near-black in the light theme and the chrome ink in the
#: dark theme.
_PANEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: ``QFrame``/``QDateEdit`` border colour, per theme (a ``Light``/``Dark``
#: role: Qt paints no border on a frameless-shape ``QFrame``, but the hex
#: stays reachable on the palette the dialog design named it for).
_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: ``QDateEdit`` surface, per theme.
_DATE_SURFACE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}

_PANEL_FONT_PX: Final = 13

_DEFAULT_DATE_FORMAT: Final = "M/d/yyyy"

#: stand-in shows the same shape before a pick is made.
_ISO_DATE_FORMAT: Final = "yyyy-MM-dd"

#: in order when seeding the ``QDateEdit``.
_DATE_SEED_FORMATS: Final[tuple[str, ...]] = (
    _ISO_DATE_FORMAT,
    _DEFAULT_DATE_FORMAT,
    "MM/dd/yyyy",
    "yyyy/M/d",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SdtPopupDeps:

    #: the canvas viewport, whose local origin is the container's visible one.
    container: QWidget
    caret_to_container: Callable[[CaretRect], tuple[float, float] | None]
    #: The container's scroll offset - subtracted to reach viewport px.
    scroll_offset: Callable[[], tuple[float, float]]
    #: Live document (reassigned on every edit, so a getter not a value).
    get_doc: Callable[[], Document]
    #: Live layout tree (reassigned on every relayout).
    get_tree: Callable[[], LayoutTree]
    dispatch: Callable[[Command], None]
    focus_proxy: Callable[[], None]
    theme: ThemeName = "light"
    get_theme: Callable[[], ThemeName] | None = None
    get_scope: Callable[[DocPosition], Any] | None = None
    get_zoom: Callable[[], float] | None = None


_MONTH_FULL = (
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
_MONTH_ABBR = (
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)
_WEEKDAY_FULL = (
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
)
_WEEKDAY_ABBR = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_DATE_TOKEN_RE = re.compile(r"'[^']*'|yyyy|yy|MMMM|MMM|MM|M|dddd|ddd|dd|d")


def format_date_text(fmt: str, year: int, month: int, day: int) -> str:
    """Single-pass OOXML date picture formatter (handles yyyy, yy, MMMM..M, dddd..d)."""
    import datetime as _dt

    try:
        wd = _dt.date(year, month, day).weekday()
    except ValueError:
        wd = 0

    def _sub(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok.startswith("'") and tok.endswith("'"):
            return tok[1:-1]
        if tok == "yyyy":
            return f"{year:04d}"
        if tok == "yy":
            return f"{year % 100:02d}"
        if tok == "MMMM":
            return _MONTH_FULL[month] if 1 <= month <= 12 else str(month)
        if tok == "MMM":
            return _MONTH_ABBR[month] if 1 <= month <= 12 else str(month)
        if tok == "MM":
            return f"{month:02d}"
        if tok == "M":
            return str(month)
        if tok == "dddd":
            return _WEEKDAY_FULL[wd]
        if tok == "ddd":
            return _WEEKDAY_ABBR[wd]
        if tok == "dd":
            return f"{day:02d}"
        if tok == "d":
            return str(day)
        return tok

    return _DATE_TOKEN_RE.sub(_sub, fmt)


def _panel_palette(theme: ThemeName) -> QPalette:
    """``QFrame`` - ``background`` (the theme ground) + ``color`` + border.

    The border hexes land on ``Light``/``Dark``, the two roles a frame edge
    resolves through when a style draws one.
    """
    return palette_with(
        theme,
        {
            QPalette.ColorRole.WindowText: theme_pick(_PANEL_TEXT, theme),
            QPalette.ColorRole.Light: theme_pick(_BORDER, theme),
            QPalette.ColorRole.Dark: theme_pick(_BORDER, theme),
        },
    )


class _ItemHover(QObject):
    """The list-row hover fill, tracked by hand.

    An item view paints its rows itself, so a plain widget's ``Enter``/``Leave``
    palette swap cannot reach them. This filter watches the list's own
    ``itemEntered`` and clears the fill when the pointer leaves the viewport -
    the same two moments the hover state covered.
    """

    def __init__(self, listing: QListWidget, hover: QColor) -> None:
        super().__init__(listing)
        self._hover = QBrush(hover)
        self._current: QListWidgetItem | None = None
        listing.setMouseTracking(True)
        listing.itemEntered.connect(self._enter)
        listing.viewport().installEventFilter(self)

    def _enter(self, item: QListWidgetItem) -> None:
        if item is self._current:
            return
        if self._current is not None:
            self._current.setBackground(QBrush())
        self._current = item
        item.setBackground(self._hover)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        if event.type() == QEvent.Type.Leave and self._current is not None:
            self._current.setBackground(QBrush())
            self._current = None
        return False


class SdtPopup:

    def __init__(self, deps: SdtPopupDeps) -> None:
        self._deps = deps
        self._panel: QFrame | None = None

    @property
    def panel(self) -> QFrame | None:
        return self._panel

    @property
    def is_open(self) -> bool:
        """Whether a chooser is showing."""
        return self._panel is not None

    def close(self) -> None:
        panel = self._panel
        self._panel = None
        if panel is not None:
            panel.hide()
            panel.deleteLater()

    def handle_press(self, pos: DocPosition) -> bool:
        """
        Returns ``True`` when the press was consumed (a checkbox toggle), which
        is what makes the selection controller skip placing a caret.
        """
        self.close()
        doc = self._deps.get_doc()
        from solidwriting.editor.commands import sdt_boundary_at_position

        before_sdt, after_sdt = sdt_boundary_at_position(doc, pos)
        sdt_id = sdt_at_position(doc, pos)
        props = doc.sdts.get(sdt_id) if (sdt_id and doc.sdts) else None
        if not sdt_id or props is None:
            return False
        if props.type == "checkbox":
            # Only toggle when clicking directly on the checkbox glyph itself,
            # not when clicking to the right of it to type adjacent text.
            if after_sdt != sdt_id and before_sdt == sdt_id:
                return False
            self._deps.dispatch(toggle_sdt_checkbox(sdt_id))
            return True  # consume: the click IS the toggle
        if props.type in _CHOOSER_TYPES:
            # controller has placed the caret.
            self._defer_open(sdt_id)
        return False

    def open(self, sdt_id: str) -> None:
        self.close()
        doc = self._deps.get_doc()
        props = doc.sdts.get(sdt_id) if doc.sdts else None
        ranges = find_sdt_ranges(doc, sdt_id)
        if props is None or not ranges:
            return
        first = ranges[0]
        pos = DocPosition(block_id=first.block_id, offset=first.start)
        scope = self._deps.get_scope(pos) if self._deps.get_scope is not None else None
        rect = caret_rect(
            self._deps.get_tree(),
            pos,
            scope,
        )
        if rect is None:
            return
        at = self._deps.caret_to_container(rect)
        if at is None:
            return
        zoom = self._deps.get_zoom() if self._deps.get_zoom is not None else 1.0
        theme = self._resolve_theme()
        scroll_x, scroll_y = self._deps.scroll_offset()
        container = self._deps.container
        view_w, view_h = max(1, container.width()), max(1, container.height())
        mobile = is_mobile_viewport(view_w, view_h, container)
        panel = QFrame()
        panel.setWindowFlag(Qt.WindowType.Popup)
        panel.setAccessibleName("Content control chooser")
        palette = _panel_palette(theme)
        panel.setPalette(palette)
        panel.setAutoFillBackground(True)  # the theme ground
        font = panel.font()
        font.setPixelSize(_PANEL_FONT_PX)
        panel.setFont(font)
        panel.setMinimumWidth(_PANEL_MIN_WIDTH_PX)
        panel.setMaximumHeight(
            max(_PANEL_MAX_HEIGHT_PX, 360)
            if props.type == "date"
            else _PANEL_MAX_HEIGHT_PX
        )
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(
            _PANEL_PADDING_PX, _PANEL_PADDING_PX, _PANEL_PADDING_PX, _PANEL_PADDING_PX
        )
        layout.setSpacing(0)
        if props.type == "date":
            layout.addWidget(self._date_editor(sdt_id, props, mobile=mobile, theme=theme))
        else:
            layout.addWidget(self._item_list(sdt_id, props, mobile=mobile))
        self._last_zoom = zoom
        if mobile:
            compact_mobile_typography(panel)
            screen = container.screen() or QApplication.primaryScreen()
            avail = screen.availableGeometry() if screen is not None else None
            if avail is not None:
                panel.setMinimumWidth(min(_PANEL_MIN_WIDTH_PX + 120, max(220, avail.width() - 16)))
                max_h = 440 if props.type == "date" else 340
                panel.setMaximumHeight(min(max_h, max(200, avail.height() - 32)))
        panel.adjustSize()
        rect_h = rect.height * zoom
        anchor = container.mapToGlobal(
            QPoint(
                round(at[0] - scroll_x),
                round(at[1] - scroll_y + rect_h + _PANEL_GAP_PX),
            )
        )
        px, py = anchor.x(), anchor.y()
        screen = container.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            margin = 8
            max_x = max(avail.left() + margin, avail.right() - panel.width() - margin + 1)
            max_y = max(avail.top() + margin, avail.bottom() - panel.height() - margin + 1)
            px = max(avail.left() + margin, min(px, max_x))
            if py + panel.height() > avail.bottom() - margin + 1:
                above = anchor.y() - panel.height() - round(rect_h) - 2 * _PANEL_GAP_PX
                py = above if above >= avail.top() + margin else max_y
            py = max(avail.top() + margin, min(py, max_y))
        panel.move(int(px), int(py))
        self._panel = panel
        panel.show()

    # --- internals ------------------------------------------------------------

    def _defer_open(self, sdt_id: str) -> None:
        """Defer the open to the next turn of the Qt loop."""
        container = self._deps.container

        def run() -> None:
            # The ``_later`` guard: the host may be gone by the time it fires.
            if shiboken6.isValid(container):
                self.open(sdt_id)

        QTimer.singleShot(0, run)

    def _resolve_theme(self) -> ThemeName:
        if self._deps.theme != "light":
            return self._deps.theme
        if self._deps.get_theme is not None:
            return self._deps.get_theme()
        return self._deps.theme

    def _item_list(self, sdt_id: str, props: SdtProps, *, mobile: bool = False) -> QWidget:
        items = props.list_items or ()
        theme = self._resolve_theme()
        if not items:
            empty = QLabel("(no list items)")
            empty.setObjectName("sw-sdt-pop-empty")
            empty.setPalette(
                palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(_EMPTY_TEXT, theme)})
            )
            return empty
        listing = QListWidget()
        listing.setFrameShape(QFrame.Shape.NoFrame)
        # The list is transparent and shows the panel's own ground,
        # so its viewport paints the panel colour rather than a Base of its own.
        listing.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Window: colors_for(theme).window,
                    QPalette.ColorRole.Base: colors_for(theme).window,
                    QPalette.ColorRole.Text: theme_pick(_PANEL_TEXT, theme),
                },
            )
        )
        for item in items:
            row = QListWidgetItem(item.display, listing)
            if mobile:
                row.setSizeHint(QSize(0, 44))
        if mobile:
            listing.setMinimumHeight(min(_PANEL_MAX_HEIGHT_PX - 16, 44 * len(items) + 4))
        _ItemHover(listing, QColor(theme_pick(_ITEM_HOVER, theme)))  # row hover fill
        install_touch_scroll(listing, vertical=True, horizontal=False)

        def pick(row: QListWidgetItem) -> None:
            self._deps.dispatch(set_sdt_content(sdt_id, row.text()))
            self.close()
            self._deps.focus_proxy()

        listing.itemClicked.connect(pick)
        return listing

    def _date_editor(
        self,
        sdt_id: str,
        props: SdtProps,
        *,
        mobile: bool = False,
        theme: ThemeName | None = None,
    ) -> QWidget:
        from PySide6.QtWidgets import QCalendarWidget, QDateEdit, QHBoxLayout, QPushButton

        active_theme = theme or self._resolve_theme()
        host = QWidget()
        vlay = QVBoxLayout(host)
        vlay.setContentsMargins(2, 2, 2, 2)
        vlay.setSpacing(6)

        seed = self._seed_date(sdt_id, props)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        edit = QDateEdit(seed, host)
        edit.setCalendarPopup(True)
        edit.setDisplayFormat("yyyy-MM-dd")
        edit.setAccessibleName("Date value")
        if mobile:
            edit.setMinimumHeight(44)
        today_btn = QPushButton("Today", host)
        today_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if mobile:
            today_btn.setMinimumHeight(44)
        top.addWidget(edit, 1)
        top.addWidget(today_btn)
        vlay.addLayout(top)

        cal = QCalendarWidget(host)
        cal.setAccessibleName("Pick a date")
        cal.setGridVisible(True)
        cal.setSelectedDate(seed)
        cal.setPalette(_panel_palette(active_theme))
        vlay.addWidget(cal)

        def apply_day(day: QDate) -> None:
            fmt = props.date_format or _DEFAULT_DATE_FORMAT
            text = format_date_text(fmt, day.year(), day.month(), day.day())
            self._deps.dispatch(set_sdt_content(sdt_id, text))

        def finish(day: QDate) -> None:
            apply_day(day)
            self.close()
            self._deps.focus_proxy()

        def on_edit_changed(day: QDate) -> None:
            if cal.selectedDate() != day:
                cal.setSelectedDate(day)
            apply_day(day)

        def _close_popup(_d: QDate) -> None:
            self.close()
            self._deps.focus_proxy()

        edit.dateChanged.connect(on_edit_changed)
        popup_cal = edit.calendarWidget()
        if popup_cal is not None:
            popup_cal.clicked.connect(_close_popup)
        cal.clicked.connect(finish)
        cal.activated.connect(finish)
        today_btn.clicked.connect(lambda: finish(QDate.currentDate()))
        return host

    def _seed_date(self, sdt_id: str, props: SdtProps) -> QDate:
        text = self._current_text(sdt_id)
        if not text:
            return QDate.currentDate()
        chain = (props.date_format or _DEFAULT_DATE_FORMAT, *_DATE_SEED_FORMATS)
        for fmt in chain:
            if not fmt:
                continue
            parsed = QDate.fromString(text, fmt)
            if parsed.isValid():
                return parsed
        return QDate.currentDate()

    def _current_text(self, sdt_id: str) -> str:
        """The control's present content (``data.text``'s single-range case)."""
        doc = self._deps.get_doc()
        ranges = find_sdt_ranges(doc, sdt_id)
        if not ranges:
            return ""
        block = block_by_id(doc, ranges[0].block_id)
        if block is None:
            return ""
        return text_of_runs(slice_runs(block.runs, ranges[0].start, ranges[0].end))
