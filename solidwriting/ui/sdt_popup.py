# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""The SDT chooser popup."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

import shiboken6
from PySide6.QtCore import QDate, QEvent, QObject, QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDateEdit,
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


def format_date_text(fmt: str, year: int, month: int, day: int) -> str:
    """
    ``yyyy → MM → M → dd → d``, each an eager global replace. ``M(?!M)`` and
    ``d(?!d)`` need no lookahead here: the ``MM``/``dd`` pass before them has
    already consumed every adjacent pair, so only isolated letters remain.
    """
    out = fmt.replace("yyyy", str(year))
    out = out.replace("MM", f"{month:02d}")
    out = out.replace("M", str(month))
    out = out.replace("dd", f"{day:02d}")
    out = out.replace("d", str(day))
    return out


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
        sdt_id = sdt_at_position(doc, pos)
        props = doc.sdts.get(sdt_id) if (sdt_id and doc.sdts) else None
        if not sdt_id or props is None:
            return False
        if props.type == "checkbox":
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
        rect = caret_rect(
            self._deps.get_tree(),
            DocPosition(block_id=first.block_id, offset=first.start),
            None,  # ``scope`` - no story scope exists here
        )
        if rect is None:
            return
        at = self._deps.caret_to_container(rect)
        if at is None:
            return
        scroll_x, scroll_y = self._deps.scroll_offset()
        container = self._deps.container
        view_w, view_h = max(1, container.width()), max(1, container.height())
        mobile = is_mobile_viewport(view_w, view_h, container)
        panel = QFrame()
        panel.setWindowFlag(Qt.WindowType.Popup)
        panel.setAccessibleName("Content control chooser")
        palette = _panel_palette(self._deps.theme)
        panel.setPalette(palette)
        panel.setAutoFillBackground(True)  # the theme ground
        font = panel.font()
        font.setPixelSize(_PANEL_FONT_PX)
        panel.setFont(font)
        panel.setMinimumWidth(_PANEL_MIN_WIDTH_PX)
        panel.setMaximumHeight(_PANEL_MAX_HEIGHT_PX)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(
            _PANEL_PADDING_PX, _PANEL_PADDING_PX, _PANEL_PADDING_PX, _PANEL_PADDING_PX
        )
        layout.setSpacing(0)
        if props.type == "date":
            layout.addWidget(self._date_editor(sdt_id, props, mobile=mobile))
        else:
            layout.addWidget(self._item_list(sdt_id, props, mobile=mobile))
        if mobile:
            compact_mobile_typography(panel)
            screen = container.screen() or QApplication.primaryScreen()
            avail = screen.availableGeometry() if screen is not None else None
            if avail is not None:
                panel.setMinimumWidth(min(_PANEL_MIN_WIDTH_PX + 80, max(180, avail.width() - 16)))
                panel.setMaximumHeight(min(_PANEL_MAX_HEIGHT_PX, max(140, avail.height() - 32)))
        panel.adjustSize()
        # ``left / top + rect.height + 4`` - the height stays in layout
        anchor = container.mapToGlobal(
            QPoint(
                round(at[0] - scroll_x),
                round(at[1] - scroll_y + rect.height + _PANEL_GAP_PX),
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
                above = anchor.y() - panel.height() - round(rect.height) - 2 * _PANEL_GAP_PX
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

    def _item_list(self, sdt_id: str, props: SdtProps, *, mobile: bool = False) -> QWidget:
        items = props.list_items or ()
        theme = self._deps.theme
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
        self, sdt_id: str, props: SdtProps, *, mobile: bool = False
    ) -> QWidget:
        theme = self._deps.theme
        edit = QDateEdit()
        edit.setAccessibleName("Pick a date")
        edit.setCalendarPopup(True)
        edit.setDisplayFormat(_ISO_DATE_FORMAT)  # ``<input type=date>``
        # ``background``/``color``/``border`` of the ``QDateEdit`` rule.
        edit.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Window: theme_pick(_DATE_SURFACE, theme),
                    QPalette.ColorRole.Base: theme_pick(_DATE_SURFACE, theme),
                    QPalette.ColorRole.Text: theme_pick(_PANEL_TEXT, theme),
                    QPalette.ColorRole.Light: theme_pick(_BORDER, theme),
                    QPalette.ColorRole.Dark: theme_pick(_BORDER, theme),
                },
            )
        )
        edit.setAutoFillBackground(True)
        if mobile:
            edit.setMinimumHeight(44)
        edit_font = edit.font()
        edit_font.setPixelSize(_PANEL_FONT_PX)
        edit.setFont(edit_font)
        seed = self._seed_date(sdt_id, props)
        edit.setDate(seed)  

        def commit(day: QDate) -> None:
            fmt = props.date_format or _DEFAULT_DATE_FORMAT
            text = format_date_text(fmt, day.year(), day.month(), day.day())
            self._deps.dispatch(set_sdt_content(sdt_id, text))

        def finish(day: QDate) -> None:  # closes the popover
            commit(day)
            self.close()
            self._deps.focus_proxy()

        # 1c. Qt raises ``dateChanged`` for every segment the user
        # completes, whereas the host widget raised ``change`` only once the whole
        # value was valid. Closing on that signal tore the panel away under
        # the first digit typed, so the control could not be filled in at all
        # (measured: the second distinct date change destroyed the panel).
        # Typing therefore applies live and a real pick or a confirm closes.
        edit.dateChanged.connect(commit)
        calendar = edit.calendarWidget()
        if calendar is not None:
            calendar.clicked.connect(finish)
        line = edit.lineEdit()
        if line is not None:
            line.returnPressed.connect(lambda: finish(edit.date()))
        return edit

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
