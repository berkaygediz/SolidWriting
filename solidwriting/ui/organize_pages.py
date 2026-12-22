# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Floating page-group organizer with live thumbnails."""

# ruff: noqa: E501 - the dialog design literal is kept byte-verbatim for tests.
from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Final, Protocol, runtime_checkable

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QFocusEvent,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QLayout,
    QLayoutItem,
    QListView,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import (
    delete_page_group_cmd,
    pin_page_break_before_cmd,
    reorder_page_group_cmd,
)
from solidwriting.editor.state import Command
from solidwriting.layout.custom_registry import CustomFontRegistry
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.layout.page_groups import PageGroup, compute_page_groups
from solidwriting.model.document import Document
from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    palette_with,
    theme_pick,
)
from solidwriting.ui.paint_layer import PaintLayerOptions
from solidwriting.ui.paragraph_dialog import _BorderFrame
from solidwriting.ui.scene import PaintView
from solidwriting.ui.theme import ResolvedTheme
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "DRAG_THRESHOLD",
    "EMPTY",
    "HINT",
    "MAX_THUMBS",
    "THUMB_W",
    "OrganizePagesEditor",
    "OrganizePagesHandle",
    "OrganizePagesOptions",
    "show_organize_pages",
]


#: The hint / empty-state ink.
_MUTED_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}
#: Page number captions under each thumbnail.
_NUM_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The panel body ground and the group card chrome, all from theme tokens.
_GRID_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}
_GROUP_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}
_GROUP_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}
_GROUP_HOVER_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_FOCUS_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).focus_ring for theme in THEME_NAMES
}

#: The ``linked`` card ground/edge (the multi-page group), per theme.
_LINKED_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_subtle for theme in THEME_NAMES
}
_LINKED_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}

#: The thumbnail frame ground/edge and its placeholder ink.
_THUMB_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}
_THUMB_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}
_THUMB_PH_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: The delete-button ground (rest and hover), edge and danger ink.
_DEL_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}
_DEL_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_fill for theme in THEME_NAMES
}
_DEL_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_DEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_ink for theme in THEME_NAMES
}

#: The accent - badge, marker and primary button ground.
_ACCENT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_BADGE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}

#: The footer button ground/edge/ink, per theme.
_BUTTON_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}
_BUTTON_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_BUTTON_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The primary footer button ground/ink (the accent pair).
_PRIMARY_FILL: Final[dict[ThemeName, str]] = _ACCENT
_PRIMARY_TEXT: Final[dict[ThemeName, str]] = _BADGE_TEXT

#: The dialog design's font ladder, in pixels (the panel is 13px).
_PANEL_FONT_PX = 13
_HINT_FONT_PX = 12
_NUM_FONT_PX = 12
_PH_FONT_PX = 12
_BADGE_FONT_PX = 10
_DEL_FONT_PX = 13
_BTN_FONT_PX = 13

THUMB_W: Final = 120

DRAG_THRESHOLD: Final = 5

MAX_THUMBS: Final = 150

#: Documents above this page count switch to a virtualized QListView icon grid
#: so opening Organize Pages stays O(1) (< 30 ms) even at 500–50,000+ pages.
_VIRTUAL_THRESHOLD: Final = 60

#: Maximum thumbnails painted synchronously during ``rebuild()``; additional
#: thumbnails up to ``MAX_THUMBS`` paint incrementally via idle ticks so opening
#: Organize Pages on multi-hundred-page documents stays responsive.
_SYNC_THUMB_BATCH: Final = 24


class _VirtualPageGroupModel(QAbstractListModel):
    """Lightweight O(1)-init list model of PageGroups for large documents."""

    def __init__(
        self,
        units: list[PageGroup],
        tree: LayoutTree,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._units = units
        self._tree = tree

    def rowCount(  # noqa: N802 - Qt API
        self, parent: QModelIndex | QPersistentModelIndex | None = None
    ) -> int:
        if parent is not None and parent.isValid():
            return 0
        return len(self._units)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object:
        if not index.isValid() or not (0 <= index.row() < len(self._units)):
            return None
        unit = self._units[index.row()]
        pages = self._tree.pages
        nums = [pages[pi].number for pi in unit.page_indices if 0 <= pi < len(pages)]
        if role == Qt.ItemDataRole.DisplayRole:
            if len(nums) > 1:
                return f"Pages {nums[0]}-{nums[-1]}"
            if len(nums) == 1:
                return f"Page {nums[0]}"
            return f"Section {unit.index + 1}"
        if role == Qt.ItemDataRole.UserRole:
            return (unit.index, len(nums), nums[0] if nums else 0)
        return None


class _VirtualPageGroupDelegate(QStyledItemDelegate):
    """Paints virtualized page-group cards on demand for visible viewport items only."""

    def __init__(self, theme: ThemeName, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._theme = theme

    def sizeHint(
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:  # noqa: N802 - Qt API
        return QSize(THUMB_W + 24, round(THUMB_W * 1.29) + 38)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        meta = index.data(Qt.ItemDataRole.UserRole)
        count = meta[1] if isinstance(meta, tuple) and len(meta) >= 2 else 1
        linked = count > 1
        label = str(index.data(Qt.ItemDataRole.DisplayRole) or "")

        card = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        fill = theme_pick(_LINKED_FILL, self._theme) if linked else theme_pick(_GROUP_FILL, self._theme)
        edge = theme_pick(_ACCENT, self._theme) if selected else (
            theme_pick(_LINKED_EDGE, self._theme) if linked else theme_pick(_GROUP_EDGE, self._theme)
        )
        painter.setBrush(QColor(fill))
        painter.setPen(QPen(QColor(edge), 2.0 if selected else 1.0))
        painter.drawRoundedRect(card, 6, 6)

        # Inner page miniature card
        thumb = card.adjusted(8, 8, -8, -26)
        painter.setBrush(QColor(theme_pick(_THUMB_FILL, self._theme)))
        painter.setPen(QPen(QColor(theme_pick(_THUMB_EDGE, self._theme)), 1.0))
        painter.drawRoundedRect(thumb, 2, 2)

        # Page number watermark inside miniature
        painter.setPen(QColor(theme_pick(_THUMB_PH_TEXT, self._theme)))
        num_font = QFont(option.font)
        num_font.setPixelSize(16)
        num_font.setBold(True)
        painter.setFont(num_font)
        page_num = meta[2] if isinstance(meta, tuple) and len(meta) >= 3 else index.row() + 1
        painter.drawText(thumb, Qt.AlignmentFlag.AlignCenter, str(page_num))

        # Caption below miniature
        caption_rect = QRect(card.left() + 6, thumb.bottom() + 4, card.width() - 12, 18)
        painter.setPen(QColor(theme_pick(_NUM_TEXT, self._theme)))
        cap_font = QFont(option.font)
        cap_font.setPixelSize(_NUM_FONT_PX)
        cap_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(cap_font)
        painter.drawText(caption_rect, Qt.AlignmentFlag.AlignCenter, label)

        # Linked badge for multi-page groups
        if linked:
            badge_rect = QRect(card.right() - 42, card.top() + 4, 38, 16)
            painter.setBrush(QColor(theme_pick(_ACCENT, self._theme)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge_rect, 8, 8)
            painter.setPen(QColor(theme_pick(_BADGE_TEXT, self._theme)))
            b_font = QFont(option.font)
            b_font.setPixelSize(_BADGE_FONT_PX)
            b_font.setBold(True)
            painter.setFont(b_font)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, f"{count}p")
        painter.restore()
_IDLE_THUMB_CHUNK: Final = 8

HINT: Final = (
    "Drag to reorder, or focus a page and press Ctrl+Arrow. "
    "Double-click to jump. Linked pages move together."
)

EMPTY: Final = "This document has no pages to organize."


def _label_palette(theme: ThemeName, hexes: dict[ThemeName, str]) -> QPalette:
    """One text role: the ink on the inherited ground."""
    return palette_with(
        theme,
        {
            QPalette.ColorRole.WindowText: theme_pick(hexes, theme),
            QPalette.ColorRole.Text: theme_pick(hexes, theme),
        },
    )


def _ground_palette(theme: ThemeName, fill: str, ink: str | None = None) -> QPalette:
    """One inactive ground, optionally with its own ink on top."""
    roles: dict[QPalette.ColorRole, str] = {
        QPalette.ColorRole.Window: fill,
        QPalette.ColorRole.Base: fill,
    }
    if ink is not None:
        roles[QPalette.ColorRole.WindowText] = ink
        roles[QPalette.ColorRole.Text] = ink
    return palette_with(theme, roles)


def _stamp_ground(
    widget: QWidget, theme: ThemeName, fill: str, ink: str | None = None
) -> None:
    """Paint one inactive ground (and its ink) and let Qt fill the widget."""
    widget.setPalette(_ground_palette(theme, fill, ink))
    widget.setAutoFillBackground(True)


def _stamp_label(
    label: QLabel,
    theme: ThemeName,
    hexes: dict[ThemeName, str],
    *,
    font_px: int | None = None,
    weight: QFont.Weight | None = None,
) -> None:
    """Paint one inactive text colour, optionally with its own size/weight."""
    if font_px is not None or weight is not None:
        font = label.font()
        if font_px is not None:
            font.setPixelSize(font_px)
        if weight is not None:
            font.setWeight(weight)
        label.setFont(font)
    label.setPalette(_label_palette(theme, hexes))


def _button_palette(theme: ThemeName, *, primary: bool) -> QPalette:
    """One footer button: the ground/edge/ink triple, or the primary."""
    if primary:
        ground, ink, edge = (
            theme_pick(_PRIMARY_FILL, theme),
            theme_pick(_PRIMARY_TEXT, theme),
            theme_pick(_PRIMARY_FILL, theme),
        )
    else:
        ground, ink, edge = (
            theme_pick(_BUTTON_FILL, theme),
            theme_pick(_BUTTON_TEXT, theme),
            theme_pick(_BUTTON_EDGE, theme),
        )
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
            QPalette.ColorRole.Text: ink,
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Mid: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )


def _del_palette(theme: ThemeName, *, hover: bool) -> QPalette:
    """The delete-button triple, at rest or on hover."""
    ground = theme_pick(_DEL_HOVER_FILL, theme) if hover else theme_pick(_DEL_FILL, theme)
    edge = theme_pick(_DEL_EDGE, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: theme_pick(_DEL_TEXT, theme),
            QPalette.ColorRole.ButtonText: theme_pick(_DEL_TEXT, theme),
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Mid: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )


def _stamp_button(
    btn: QPushButton, theme: ThemeName, *, primary: bool, font_px: int
) -> None:
    """Paint one inactive footer button (the design gives it no hover twin)."""
    font = btn.font()
    font.setPixelSize(font_px)
    btn.setFont(font)
    btn.setPalette(_button_palette(theme, primary=primary))
    btn.setAutoFillBackground(True)


def _stamp_del(btn: QPushButton, theme: ThemeName, *, font_px: int) -> None:
    """Paint one inactive delete button, hover ground included."""
    font = btn.font()
    font.setPixelSize(font_px)
    btn.setFont(font)
    rest = _del_palette(theme, hover=False)
    btn.setPalette(rest)
    btn.setAutoFillBackground(True)
    _HoverSwap(btn, rest, _del_palette(theme, hover=True))


class _HoverSwap(QObject):
    """Swap one widget between its rest and its hover palette.

    Qt has no hover palette role, so the widget carries two palettes and
    swaps between them on ``Enter`` and ``Leave``.
    """

    def __init__(self, widget: QWidget, rest: QPalette, hover: QPalette) -> None:
        super().__init__(widget)
        self._widget = widget
        self._rest = rest
        self._hover = hover
        self._auto_fill = widget.autoFillBackground()
        widget.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter:
            self._widget.setPalette(self._hover)
            self._widget.setAutoFillBackground(True)
            return False
        if etype == QEvent.Type.Leave:
            self._widget.setPalette(self._rest)
            self._widget.setAutoFillBackground(self._auto_fill)
            return False
        return False


@runtime_checkable
class OrganizePagesEditor(Protocol):

    def get_document(self) -> Document:
        """Return the document being organized."""

    def get_layout_tree(self) -> LayoutTree:
        """Return the layout tree the thumbnails paint from."""

    def dispatch(self, cmd: Command) -> None:
        """Run one editor command."""

    def reveal_block(self, block_id: str) -> None:
        """Scroll the editor to one block."""


@dataclass(frozen=True, slots=True, kw_only=True)
class OrganizePagesOptions:

    editor: OrganizePagesEditor
    #: This editor instance's font registry (thumbnails render with its fonts).
    font_registry: CustomFontRegistry | None = None
    #: This editor instance's theme (page colours etc.).
    theme: ResolvedTheme | None = None
    #: Called once when the panel closes, after the thumbs tear down.
    on_close: Callable[[], None] | None = None


class _FlowLayout(QLayout):
    """One pass places items row by row, wrapping when the row is full.

    The spacing carries the grid's 16 px gap and the group's 6 px gap, whose
    parent carries no padding. ``wrap_width`` fixes the ``sizeHint`` width for
    the grid, whose widget width is the viewport's; a group without it reports
    the single-row width, capped per row by ``_arrange``. ``minimumSize`` is
    the componentwise maximum: ``sizeHint`` alone would pin the widget to a
    single row and defeat wrapping.
    """

    def __init__(self, parent: QWidget | None = None, *, wrap_width: int | None = None) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._wrap_width = wrap_width

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802 - Qt API
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 - Qt API
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 - Qt API
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        return self._arrange(QRect(0, 0, width, 1 << 24), test_only=True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        m = self.contentsMargins()
        if self._wrap_width is not None:
            w = self._wrap_width
        else:
            w = sum(it.sizeHint().width() for it in self._items)
            w += self.spacing() * max(0, len(self._items) - 1)
            w += m.left() + m.right()
        return QSize(w, self.heightForWidth(w))

    def minimumSize(self) -> QSize:  # noqa: N802 - Qt API
        m = self.contentsMargins()
        w = max((it.minimumSize().width() for it in self._items), default=0)
        h = max((it.minimumSize().height() for it in self._items), default=0)
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 - Qt API
        super().setGeometry(rect)
        self._arrange(rect, test_only=False)

    def _arrange(self, rect: QRect, *, test_only: bool) -> int:
        """Wrap pass - returns the height ``rect``'s width demands (HFW)."""
        m = self.contentsMargins()
        gap = self.spacing()
        left = rect.x() + m.left()
        right = rect.x() + rect.width() - m.right()
        x = left
        y = rect.y() + m.top()
        line_h = 0
        for item in self._items:
            sz = item.sizeHint()
            if x > left and x + sz.width() > right:  # wrap to the next row
                x = left
                y += line_h + gap
                line_h = 0
            w = min(sz.width(), max(1, right - x))  # the row cap
            h = item.heightForWidth(w)
            if h <= 0:  # non-HFW items answer 0/-1 - use the plain hint
                h = sz.height()
            if not test_only:
                item.setGeometry(QRect(x, y, w, h))
            x += sz.width() + gap
            line_h = max(line_h, h)
        return y + line_h + m.bottom() - rect.y()


class _BodyScroll(QScrollArea):
    """
    ``QScrollArea::sizeHint`` is bounded to 36×24 (qscrollarea.cpp), which
    would break the dialog hug; report the inner content hint instead
    (probe_flow).
    """

    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        inner = self.widget()
        if inner is None:
            return super().sizeHint()
        return inner.sizeHint()


class _GroupFrame(_BorderFrame):
    """
    Keyboard focusable, it carries the tiles' flow layout, the programmatic
    ``dragging`` class and the unmanaged delete and badge overlays.
    Mouse press/move/release drive the grid's drag state; Ctrl/Meta+Arrow
    moves the unit. The card border and ground are painted by
    :class:`solidwriting.ui.paragraph_dialog._BorderFrame`, and the 9px
    content margin is the 8px padding plus the 1px border the layout box
    sat inside.
    """

    def __init__(self, grid: _OrganizeGrid, group_index: int, *, linked: bool) -> None:
        theme = grid.dialog_theme
        fill = theme_pick(_LINKED_FILL, theme) if linked else theme_pick(_GROUP_FILL, theme)
        edge = theme_pick(_LINKED_EDGE, theme) if linked else theme_pick(_GROUP_EDGE, theme)
        super().__init__(
            width_px=1.0, style="solid", color=edge, ground=fill, radius_px=8
        )
        self._grid = grid
        self._group_index = group_index
        self._linked = linked
        self._edge = edge
        self._hover_edge = edge if linked else theme_pick(_GROUP_HOVER_EDGE, theme)
        self._focus_edge = theme_pick(_FOCUS_EDGE, theme)
        self._dragging = False
        self._hovered = False
        self._focused = False
        self._badge: QLabel | None = None
        self._del: QPushButton | None = None
        self._handle: QLabel | None = None
        self.setObjectName("sw-orgpg-group")
        self.setProperty("linked", bool(linked))
        self.setProperty("group", group_index)
        self.setProperty("role", "listitem")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # keyboard focus
        self.setCursor(Qt.CursorShape.OpenHandCursor)  # grab cursor
        lay = _FlowLayout(self)
        lay.setSpacing(6)  # the group gap
        lay.setContentsMargins(9, 18, 9, 9)  # top strip holds grip and delete
        handle = QLabel("\u22ee\u22ee", self)
        handle.setObjectName("sw-orgpg-handle")
        handle.setToolTip("Drag to reorder")
        handle.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        _stamp_label(handle, theme, _MUTED_TEXT, font_px=11)
        handle.show()
        self._handle = handle
        self._position_overlays()

    @property
    def group_index(self) -> int:
        """The unit's index in ``units`` (the group's data value)."""
        return self._group_index

    @property
    def grid(self) -> _OrganizeGrid:
        return self._grid

    def set_dragging(self, on: bool) -> None:
        """Set the ``dragging`` flag (the visual is the cursor)."""
        self._dragging = on
        self.setProperty("dragging", bool(on))
        # The grabbing/grab cursors have no palette form.
        self.setCursor(
            Qt.CursorShape.ClosedHandCursor if on else Qt.CursorShape.OpenHandCursor
        )

    def set_badge(self, badge: QLabel) -> None:
        """Attach the linked-pages badge as an unmanaged child."""
        self._badge = badge
        badge.setParent(self)
        self._position_overlays()

    def set_del(self, button: QPushButton) -> None:
        """Attach the delete button as an unmanaged child."""
        self._del = button
        button.setParent(self)
        self._position_overlays()

    def _position_overlays(self) -> None:
        w, h = self.width(), self.height()
        del h
        if self._handle is not None:
            self._handle.setGeometry(max(8, w - 44), 2, 20, 14)
        if self._del is not None:
            self._del.setGeometry(w - 20, 0, 20, 20)
        if self._badge is not None:
            sz = self._badge.sizeHint()
            self._badge.setGeometry(8, 2, sz.width(), sz.height())

    def _sync_del(self) -> None:
        """Reveal the delete button on hover or while the group has focus."""
        if self._del is None:
            return
        fw = self.window().focusWidget()
        focused = fw is self or (fw is not None and self.isAncestorOf(fw))
        self._del.setVisible(self._hovered or focused)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._position_overlays()

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt API
        super().enterEvent(event)
        self._hovered = True  # the hover half of the del reveal
        if not self._focused:
            self.set_border(1.0, "solid", self._hover_edge)
        self._sync_del()

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        super().leaveEvent(event)
        self._hovered = False
        if not self._focused:
            self.set_border(1.0, "solid", self._edge)
        self._sync_del()

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt API
        super().focusInEvent(event)
        self._focused = True
        self.set_border(2.0, "solid", self._focus_edge)
        self._sync_del()  # the focus-within half of the del reveal

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt API
        super().focusOutEvent(event)
        self._focused = False
        self.set_border(1.0, "solid", self._hover_edge if self._hovered else self._edge)
        self._sync_del()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        # the target/modifier guard, read off window focus.
        fw = self.window().focusWidget()
        mods = event.modifiers()
        if fw is not self or not (
            mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        ):
            super().keyPressEvent(event)
            return
        key = event.key()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Left) and self._group_index > 0:
            self._grid.move_unit(self._group_index, self._group_index - 1, refocus=True)
            event.accept()
        elif (
            key in (Qt.Key.Key_Down, Qt.Key.Key_Right)
            and self._group_index < len(self._grid.units) - 1
        ):
            self._grid.move_unit(self._group_index, self._group_index + 2, refocus=True)
            event.accept()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        # Left button only: a press on the group starts its drag.
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._grid.begin_drag(self, event.position())
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        # A move reaches the pressed group through the implicit mouse grab.
        if self._grid.drag is None:
            super().mouseMoveEvent(event)
            return
        self._grid.move_drag(self, event.position())
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        # Same routing for the release: the grab delivers it here.
        if self._grid.drag is None:
            super().mouseReleaseEvent(event)
            return
        self._grid.end_drag()
        event.accept()


class _Tile(QFrame):
    """One page tile: a column of thumb + page number, 4px apart."""

    def __init__(self, grid: _OrganizeGrid) -> None:
        super().__init__()
        self._grid = grid
        self.setObjectName("sw-orgpg-tile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)  # the tile gap

    @property
    def grid(self) -> _OrganizeGrid:
        return self._grid

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """A double-click on the tile reveals its block (grid-level jump)."""
        self._grid.tile_dblclick(self)
        event.accept()


@dataclass(frozen=True, slots=True)
class _DragState:
    """One press's drag record (``started`` flips once the threshold is met)."""

    group_index: int
    group: _GroupFrame
    start: QPointF
    started: bool


class _OrganizeGrid(QFrame):
    """
    Owns the marker child, the units list, the render budget/painters and the
    rebuild/drag/keyboard/repair logic.
    """

    def __init__(
        self, o: OrganizePagesOptions, *, wrap_width: int, theme: ThemeName
    ) -> None:
        super().__init__()
        self._editor = o.editor
        self._font_registry = o.font_registry
        self._theme = o.theme
        self._dialog_theme = theme
        self._units: list[PageGroup] = []
        self._painters: list[PaintView] = []
        self._thumb_queue: deque[tuple[QFrame, LayoutTree, int, int]] = deque()
        self._deferred_thumbs: dict[int, tuple[QFrame, LayoutTree, int, int]] = {}
        self._rebuild_gen = 0
        self._render_budget = 0
        self._sync_budget = 0
        self._drag: _DragState | None = None
        self._pending_slot: int | None = None
        self._hug: Callable[[], None] | None = None
        self._ensure_visible_cb: Callable[[QWidget], None] | None = None
        self._on_rebuilt_cb: Callable[[int], None] | None = None
        self.setObjectName("sw-orgpg-grid")
        self.setProperty("role", "list")  # the ARIA list role
        self.setAccessibleName("Document pages")  # the ARIA list name
        _stamp_ground(self, theme, theme_pick(_GRID_FILL, theme))
        lay = _FlowLayout(self, wrap_width=wrap_width)
        lay.setSpacing(16)  # the grid gap
        # The body padding lives on the grid, so the
        # scroll clip box spans the full body rect (marker coordinate unchanged).
        lay.setContentsMargins(14, 12, 14, 20)
        self._marker = QWidget(self)
        self._marker.setObjectName("sw-orgpg-marker")
        self._marker.setFixedWidth(3)  # the marker width
        _stamp_ground(self._marker, theme, theme_pick(_ACCENT, theme))  # the accent bar
        self._marker.hide()
        self._virtual_view: QListView | None = None

    # --- seams ---------------------------------------------------------------
    @property
    def units(self) -> tuple[PageGroup, ...]:
        """The movable units of the last rebuild."""
        return tuple(self._units)

    @property
    def marker(self) -> QWidget:
        """The insertion marker - unmanaged child of the grid."""
        return self._marker

    @property
    def drag(self) -> _DragState | None:
        """Current drag record."""
        return self._drag

    @property
    def thumb_views(self) -> tuple[PaintView, ...]:
        """Live thumbnail paint layers (the name ``painters`` is taken by
        ``QPaintDevice.painters`` on QWidget)."""
        return tuple(self._painters)

    @property
    def dialog_theme(self) -> ThemeName:
        """The theme the panel's own chrome (ground, ink, edges) paints from."""
        return self._dialog_theme

    def set_hug(self, hug: Callable[[], None]) -> None:
        """Install the dialog re-hug, called at the end of every ``rebuild()``."""
        self._hug = hug

    def set_ensure_visible(self, cb: Callable[[QWidget], None]) -> None:
        """Install the scroll helper that keeps a focused group in view."""
        self._ensure_visible_cb = cb

    def set_on_rebuilt(self, cb: Callable[[int], None]) -> None:
        """Notify the footer page-jump control when the page count changes."""
        self._on_rebuilt_cb = cb

    def _ensure_visible(self, widget: QWidget) -> None:
        if self._ensure_visible_cb is not None:
            self._ensure_visible_cb(widget)

    def group_widgets(self) -> list[_GroupFrame]:
        """The group elements, in ``units`` order."""
        out: list[_GroupFrame] = []
        for i in range(self._flow.count()):
            item = self._flow.itemAt(i)
            wid = item.widget() if item is not None else None
            if isinstance(wid, _GroupFrame):
                out.append(wid)
        return out

    @property
    def _flow(self) -> _FlowLayout:
        lay = self.layout()
        assert isinstance(lay, _FlowLayout)
        return lay

    # --- thumbnails ----------------------------------------------------------
    def teardown_thumbs(self) -> None:
        """Destroy every thumbnail's paint layer and cancel deferred renders."""
        self._rebuild_gen += 1
        self._thumb_queue.clear()
        self._deferred_thumbs.clear()
        for view in self._painters:
            view.layer.destroy()
            view.close()
        self._painters.clear()

    def _schedule_thumb_drain(self) -> None:
        if not self._thumb_queue:
            return
        gen = self._rebuild_gen
        QTimer.singleShot(0, lambda g=gen: self._drain_thumb_queue(g))

    def _drain_thumb_queue(self, gen: int) -> None:
        if gen != self._rebuild_gen or not self._thumb_queue:
            return
        rendered = 0
        while self._thumb_queue and rendered < _IDLE_THUMB_CHUNK:
            host, tree, pi, h = self._thumb_queue.popleft()
            if self._deferred_thumbs.pop(pi, None) is None:
                continue  # already rendered on demand
            self.render_thumb(host, tree, pi, h)
            rendered += 1
        if self._thumb_queue:
            self._schedule_thumb_drain()

    def focus_page_number(self, page_number: int) -> bool:
        """Scroll to and focus the group containing ``page_number`` (1-based)."""
        tree = self._editor.get_layout_tree()
        if self._virtual_view is not None:
            model = self._virtual_view.model()
            if model is not None:
                for i, unit in enumerate(self._units):
                    for pi in unit.page_indices:
                        if 0 <= pi < len(tree.pages) and tree.pages[pi].number == page_number:
                            idx = model.index(i, 0)
                            self._virtual_view.setCurrentIndex(idx)
                            self._virtual_view.scrollTo(idx)
                            self._virtual_view.setFocus()
                            return True
            return False
        widgets = self.group_widgets()
        for i, unit in enumerate(self._units):
            for pi in unit.page_indices:
                if 0 <= pi < len(tree.pages) and tree.pages[pi].number == page_number:
                    deferred = self._deferred_thumbs.pop(pi, None)
                    if deferred is not None:
                        host, d_tree, d_pi, d_h = deferred
                        self.render_thumb(host, d_tree, d_pi, d_h)
                    if i < len(widgets):
                        widgets[i].setFocus()
                        self._ensure_visible(widgets[i])
                        return True
        return False

    def render_thumb(self, host: QFrame, tree: LayoutTree, page_index: int, h: int) -> None:
        """One paint layer per thumbnail (a page bitmap at thumb scale).

        ``h`` is the tile's thumb content height
        (``round(page.heightPx * (THUMB_W / page.widthPx))``).
        """
        if not (0 <= page_index < len(tree.pages)):
            return  # a page index outside the tree renders nothing
        page = tree.pages[page_index]
        scale = THUMB_W / page.width_px
        single = LayoutTree(
            pages=(replace(page, index=0),),
            page_width_px=page.width_px,
            page_height_px=page.height_px,
            margin_px=page.margin_px,
        )
        # The zoom floor is lowered so the small scale is not clamped to the
        # 0.25 default the paint layer starts from.
        view = PaintView(
            opts=PaintLayerOptions(
                chrome=False,
                zoom_min=min(0.05, scale),
                theme=self._theme,
                font_registry=self._font_registry,
            )
        )
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view.setFixedSize(THUMB_W, h)  # the design's width and inline height
        lay = host.layout()
        if lay is not None:
            lay.addWidget(view)
        view.layer.set_tree(single)  # the single-page clone paints the thumb
        view.layer.set_zoom(scale)
        view.layer.flush()
        self._painters.append(view)

    # --- rebuild -------------------------------------------------------------
    def rebuild(self) -> None:
        """Tear down thumbs, drain children (marker persists), recompute the
        groups and rebuild the tiles (or mount the virtualized QListView for
        large documents)."""
        self.teardown_thumbs()
        self._virtual_view = None
        while (item := self._flow.takeAt(0)) is not None:  # the marker persists
            wid = item.widget()
            if wid is not None:
                wid.setParent(None)
        doc = self._editor.get_document()
        tree = self._editor.get_layout_tree()
        groups = compute_page_groups(doc, tree)
        self._units = list(groups)
        if not groups or not tree.pages:
            empty = QLabel(EMPTY)
            empty.setObjectName("sw-orgpg-empty")
            empty.setAlignment(Qt.AlignmentFlag.AlignHCenter)  # centred text
            empty.setWordWrap(True)
            empty.setMargin(24)  # the empty-state padding
            _stamp_label(empty, self._dialog_theme, _MUTED_TEXT)
            self._flow.addWidget(empty)
        elif len(tree.pages) > _VIRTUAL_THRESHOLD:
            lv = QListView(self)
            lv.setObjectName("sw-orgpg-virtual")
            lv.setViewMode(QListView.ViewMode.IconMode)
            lv.setResizeMode(QListView.ResizeMode.Adjust)
            lv.setMovement(QListView.Movement.Static)
            lv.setUniformItemSizes(True)
            lv.setSpacing(8)
            lv.setFrameShape(QFrame.Shape.NoFrame)
            wrap_w = self._flow._wrap_width if self._flow._wrap_width is not None else 600
            lv.setMinimumSize(max(200, wrap_w - 40), 420)
            lv.setModel(_VirtualPageGroupModel(self._units, tree, lv))
            lv.setItemDelegate(_VirtualPageGroupDelegate(self._dialog_theme, lv))
            self._virtual_view = lv
            self._flow.addWidget(lv)
        else:
            self._render_budget = MAX_THUMBS
            self._sync_budget = min(MAX_THUMBS, _SYNC_THUMB_BATCH)
            for g in groups:
                self.build_group(g, tree, len(groups))
        self._flow.activate()
        if self.isVisible():  # Qt hides dynamically added widgets
            for i in range(self._flow.count()):
                item = self._flow.itemAt(i)
                wid = item.widget() if item is not None else None
                if wid is not None:
                    wid.show()  
        for grp in self.group_widgets():
            grp._position_overlays()
        if self._on_rebuilt_cb is not None:
            self._on_rebuilt_cb(len(tree.pages))
        if self._hug is not None:
            self._hug()  # the live version re-hugs through flex
        if self._thumb_queue:
            self._schedule_thumb_drain()

    def build_group(self, g: PageGroup, tree: LayoutTree, group_count: int) -> None:
        """One group frame with its tiles, badge and delete button."""
        theme = self._dialog_theme
        grp = _GroupFrame(self, g.index, linked=len(g.page_indices) > 1)
        nums = [tree.pages[pi].number for pi in g.page_indices]
        if len(nums) > 1:
            label = f"Pages {nums[0]}–{nums[-1]}"
        elif len(nums) == 1:
            label = f"Page {nums[0]}"
        else:
            label = "Page"
        # The focus policy makes it keyboard reachable; the accessible name goes here.
        grp.setAccessibleName(f"{label}. Use Ctrl plus arrow keys to move it.")
        pages = g.page_indices if g.page_indices else (-1,)
        for pi in pages:
            tile = _Tile(self)
            tile.setProperty("page", pi)  # the tile's page index (or -1)
            thumb = _BorderFrame(
                width_px=1.0,
                style="solid",
                color=theme_pick(_THUMB_EDGE, theme),
                ground=theme_pick(_THUMB_FILL, theme),
                radius_px=2,
            )
            thumb.setObjectName("sw-orgpg-thumb")
            tl = QVBoxLayout(thumb)
            tl.setContentsMargins(1, 1, 1, 1)  # the 1px thumb border
            tl.setSpacing(0)
            if pi >= 0:
                page = tree.pages[pi]
                h = round(page.height_px * (THUMB_W / page.width_px))
                thumb.setFixedSize(THUMB_W + 2, h + 2)  # the thumbnail border
                thumb.setProperty("page", pi)  # the thumb's page index
                if page.blocks:
                    tile.setProperty("block", page.blocks[0].block_id)
                if self._render_budget > 0:
                    if self._sync_budget > 0:
                        self.render_thumb(thumb, tree, pi, h)
                        self._sync_budget -= 1
                    else:
                        item_spec = (thumb, tree, pi, h)
                        self._thumb_queue.append(item_spec)
                        self._deferred_thumbs[pi] = item_spec
                    self._render_budget -= 1
                else:
                    # Keep out-of-budget tiles ready for on-demand jump rendering.
                    self._deferred_thumbs[pi] = (thumb, tree, pi, h)
                num = QLabel(str(page.number))
            else:
                thumb.setProperty("ph", True)  # the placeholder
                thumb.setFixedSize(THUMB_W + 2, round(THUMB_W * 1.294) + 2)
                ph = QLabel("—")
                ph.setAlignment(Qt.AlignmentFlag.AlignCenter)
                _stamp_label(ph, theme, _THUMB_PH_TEXT, font_px=_PH_FONT_PX)
                tl.addWidget(ph)
                num = QLabel("—")
            num.setObjectName("sw-orgpg-num")
            _stamp_label(
                num,
                theme,
                _NUM_TEXT,
                font_px=_NUM_FONT_PX,
                weight=QFont.Weight.DemiBold,
            )
            tile_lay = tile.layout()
            if isinstance(tile_lay, QVBoxLayout):
                tile_lay.addWidget(thumb, 0, Qt.AlignmentFlag.AlignHCenter)
                tile_lay.addWidget(num, 0, Qt.AlignmentFlag.AlignHCenter)
            g_lay = grp.layout()
            if g_lay is not None:
                g_lay.addWidget(tile)
        if len(g.page_indices) > 1:  # the linked badge: first page – last page
            first = tree.pages[g.page_indices[0]].number
            last = tree.pages[g.page_indices[-1]].number
            badge = QLabel(f"Pages {first}–{last}")
            badge.setObjectName("sw-orgpg-badge")
            badge.setToolTip("These pages have no break between them, so they move together.")
            badge_font = badge.font()  # badge type
            badge_font.setPixelSize(_BADGE_FONT_PX)
            badge_font.setWeight(QFont.Weight.DemiBold)
            badge.setFont(badge_font)
            badge.setContentsMargins(6, 1, 6, 1)  # badge padding
            _stamp_ground(badge, theme, theme_pick(_ACCENT, theme), theme_pick(_BADGE_TEXT, theme))
            grp.set_badge(badge)
        if group_count > 1:  # never offer emptying the document
            button = QPushButton("×")
            button.setObjectName("sw-orgpg-del")
            button.setToolTip(
                "Delete these pages" if len(g.page_indices) > 1 else "Delete this page"
            )
            button.hide()  # revealed while the group is hovered
            _stamp_del(button, theme, font_px=_DEL_FONT_PX)
            button.setFixedSize(20, 20)  # a 20 px circular hit target
            # The delete button sits outside the drag handle, so a click only
            # deletes and never starts a group drag.
            button.clicked.connect(
                lambda _checked=False, a=g.block_ids[0], b=g.block_ids[-1]: self.delete_group(
                    a, b
                )
            )
            grp.set_del(button)
        self._flow.addWidget(grp)

    def delete_group(self, first: str, last: str) -> None:
        """A delete click: delete, repair, rebuild, and keep focus near the slot."""
        prev_idx = next(
            (i for i, u in enumerate(self._units) if u.block_ids and u.block_ids[0] == first),
            0,
        )
        self._editor.dispatch(delete_page_group_cmd(first, last))
        self.repair_pagination()
        self.rebuild()
        widgets = self.group_widgets()
        if widgets:
            target = widgets[min(prev_idx, len(widgets) - 1)]
            target.setFocus()
            self._ensure_visible(target)

    # --- pagination repair ---------------------------------------------------
    def repair_pagination(self) -> None:
        """Pin an explicit break on merged (zero-page) groups until the layout
        is clean; bounded at 12 iterations, stops when the document stops
        changing (identity comparison)."""
        for _ in range(12):
            groups = compute_page_groups(
                self._editor.get_document(), self._editor.get_layout_tree()
            )
            merged = next((g for g in groups if not g.page_indices and g.block_ids), None)
            if merged is None:
                return
            before = self._editor.get_document()
            self._editor.dispatch(pin_page_break_before_cmd(merged.block_ids[0]))
            if self._editor.get_document() is before:  # couldn't repair
                return

    # --- keyboard reorder ----------------------------------------------------
    def move_unit(self, from_index: int, to_slot: int, *, refocus: bool) -> None:
        """Move a unit to an insertion slot, rebuild, then refocus it."""
        if not (0 <= from_index < len(self._units)):
            return  # an index outside the units is a no-op
        moved = self._units[from_index]
        if not moved.block_ids:
            return
        anchor = self._units[to_slot] if 0 <= to_slot < len(self._units) else None
        anchor_id = anchor.block_ids[0] if anchor is not None else None
        moved_first = moved.block_ids[0]
        self._editor.dispatch(
            reorder_page_group_cmd(moved_first, moved.block_ids[-1], anchor_id)
        )
        self.repair_pagination()
        self.rebuild()
        if refocus:  # the refocus lands on the unit's NEW position
            for i, u in enumerate(self._units):
                if u.block_ids and u.block_ids[0] == moved_first:
                    widgets = self.group_widgets()
                    if i < len(widgets):
                        widgets[i].setFocus()
                        self._ensure_visible(widgets[i])
                    break

    # --- pointer drag --------------------------------------------------------
    def begin_drag(self, group: _GroupFrame, pos: QPointF) -> None:
        """A press on a group: record the drag (not yet started)."""
        self._drag = _DragState(
            group_index=group.group_index, group=group, start=pos, started=False
        )
        self._pending_slot = None

    def move_drag(self, group: _GroupFrame, pos: QPointF) -> None:
        """A move: cross the threshold, then resolve the slot and the marker."""
        st = self._drag
        if st is None:
            return
        if not st.started:
            if math.hypot(pos.x() - st.start.x(), pos.y() - st.start.y()) < DRAG_THRESHOLD:
                return  # still just a press
            st = replace(st, started=True)
            self._drag = st
            st.group.set_dragging(True)
        gp = st.group.mapTo(self, QPoint(round(pos.x()), round(pos.y())))
        self._pending_slot = self._slot_at(gp.x(), gp.y())
        self.show_marker(self._pending_slot)

    def end_drag(self) -> None:
        """The release: hide the marker, drop the class, conditionally move."""
        st = self._drag
        if st is None:
            return
        self._drag = None
        self._marker.hide()
        st.group.set_dragging(False)
        if st.started and self._pending_slot is not None:
            self.move_unit(st.group_index, self._pending_slot, refocus=False)
        self._pending_slot = None

    def _slot_at(self, x: float, y: float) -> int:
        """The insertion slot nearest to ``(x, y)`` - a tie breaks to the right."""
        els = self.group_widgets()
        best = len(els)
        best_d = math.inf
        for i, el in enumerate(els):
            r = el.geometry()
            cx = r.x() + r.width() / 2
            cy = r.y() + r.height() / 2
            d = math.hypot(x - cx, y - cy)
            if d < best_d:
                best_d = d
                best = i if x < cx else i + 1
        return best

    def show_marker(self, slot: int) -> None:
        """Show the insertion marker 8px left of the slot's group (5px right
        of the last one), matching its top and height."""
        els = self.group_widgets()
        if not els:
            return
        if slot < len(els):
            r = els[slot].geometry()
            x = r.x() - 8
        else:
            r = els[-1].geometry()
            x = r.x() + r.width() + 5
        self._marker.setGeometry(x, r.y(), 3, r.height())
        self._marker.show()
        self._marker.raise_()  # the marker paints above the groups

    # --- double-click jump ---------------------------------------------------
    def tile_dblclick(self, tile: _Tile) -> None:
        """Reveal the tile's first block (the panel stays open)."""
        if self._drag is not None:  # a press is in flight - swallow the click
            return
        block = tile.property("block")
        if isinstance(block, str) and block:
            self._editor.reveal_block(block)


@dataclass(frozen=True, slots=True)
class OrganizePagesHandle:
    """
    The panel exposes only ``close`` in the live version; the widget seams
    (``shell``/``hint``/``grid``/``marker``/``done``) are the Qt-side structure
    for tests.
    """

    shell: DialogShell
    hint: QLabel
    grid: _OrganizeGrid
    marker: QWidget
    done: QPushButton
    close: Callable[[], None]


def show_organize_pages(
    o: OrganizePagesOptions, *, theme: ThemeName = "light"
) -> OrganizePagesHandle:
    """
    Builds shell → hint → grid/marker → Done, then ``rebuild()``, shows, and
    hugs the dialog height (the Qt seams and the layout fixes are in the
    module docstring).
    """
    screen = QApplication.primaryScreen()
    if screen is not None:
        geo = screen.availableGeometry()
        vw, vh = geo.width(), geo.height()
    else:  # pragma: no cover - headless Qt always has a screen
        vw, vh = 1024, 768
    width = min(880, int(vw * 0.92))  # at most 92% of the viewport
    max_height = int(vh * 0.86)  # at most 86% of the viewport

    grid = _OrganizeGrid(o, wrap_width=width, theme=theme)

    def on_close() -> None:
        grid.teardown_thumbs()
        if o.on_close is not None:
            o.on_close()

    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-orgpg",
            title="Organize Pages",
            # the body scrolls, it never drags (objectName match)
            extra_no_drag=("sw-orgpg-body",),
            width=width,  # the viewport width
            head_gap=8,  # the head gap
            on_close=on_close,
            theme=theme,
            mobile_fullscreen=True,
        )
    )
    # The viewport height, plus the 1px top/bottom frame border
    # the content box sat inside.
    shell.dialog.setMaximumHeight(max_height + 2)
    # The foot padding and the panel's font ladder.
    shell.foot_layout.setContentsMargins(14, 10, 14, 10)
    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)
    shell.dialog.setFont(panel_font)

    hint = QLabel(HINT)
    hint.setObjectName("sw-orgpg-hint")
    hint.setWordWrap(True)
    hint.setContentsMargins(14, 8, 14, 0)  # the hint padding
    _stamp_label(hint, theme, _MUTED_TEXT, font_px=_HINT_FONT_PX)
    root = shell.dialog.layout()
    if isinstance(root, QVBoxLayout):
        # Native title bar: there is no head row any more, so the hint takes
        # the slot it would sit in - right above the body (earlier "between
        # the head and the body").
        root.insertWidget(0, hint)

    scroll = _BodyScroll()  # the ``overflow:auto`` body
    scroll.setWidget(grid)
    shell.body_layout.addWidget(scroll)

    jump_label = QLabel("Go to page:")
    jump_label.setObjectName("sw-orgpg-jump-label")
    _stamp_label(jump_label, theme, _MUTED_TEXT, font_px=_HINT_FONT_PX)
    jump_spin = QSpinBox()
    jump_spin.setObjectName("sw-orgpg-jump-spin")
    jump_spin.setMinimum(1)
    jump_spin.setMaximum(1)
    jump_spin.setFixedWidth(72)
    jump_spin.setAccessibleName("Go to page number")
    jump_btn = QPushButton("Go")
    jump_btn.setObjectName("sw-orgpg-jump-btn")
    _stamp_button(jump_btn, theme, primary=False, font_px=_BTN_FONT_PX)

    def _jump_to_spin() -> None:
        grid.focus_page_number(jump_spin.value())

    jump_btn.clicked.connect(_jump_to_spin)
    jump_spin.editingFinished.connect(_jump_to_spin)

    def _sync_jump_bounds(page_count: int) -> None:
        has_pages = page_count > 0
        jump_label.setVisible(has_pages)
        jump_spin.setVisible(has_pages)
        jump_btn.setVisible(has_pages)
        if has_pages:
            jump_spin.setMaximum(page_count)

    shell.foot_layout.addWidget(jump_label)
    shell.foot_layout.addWidget(jump_spin)
    shell.foot_layout.addWidget(jump_btn)
    shell.foot_layout.addStretch(1)

    done = QPushButton("Done")
    done.setObjectName("sw-orgpg-btn")
    done.setProperty("primary", True)
    _stamp_button(done, theme, primary=True, font_px=_BTN_FONT_PX)
    done.clicked.connect(shell.close)
    shell.foot_layout.addWidget(done)

    grid.set_ensure_visible(scroll.ensureWidgetVisible)
    grid.set_on_rebuilt(_sync_jump_bounds)

    def hug() -> None:
        if not shell.dialog.isVisible():
            return
        lay = shell.dialog.layout()
        if lay is None:
            return
        # refresh the nested heightForWidth cache; no event loop
        # propagates the grid's invalidation upward. probe_hug5: both halves
        # are needed - scroll.updateGeometry() clears the item-level cache,
        # body_layout.activate() then recomputes (root.activate()/invalidate()
        # and either half alone stay stale at 569 → 363 only together).
        item = shell.body_layout.itemAt(0)
        inner = item.widget() if item is not None else None
        if inner is not None:
            inner.updateGeometry()
        shell.body_layout.activate()
        if lay.hasHeightForWidth():
            h = lay.heightForWidth(width)
        else:
            h = lay.sizeHint().height()
        shell.dialog.resize(width, h)  # clamped by setMaximumHeight

    grid.set_hug(hug)
    grid.rebuild()
    shell.show()
    hug()
    return OrganizePagesHandle(
        shell=shell,
        hint=hint,
        grid=grid,
        marker=grid.marker,
        done=done,
        close=shell.close,
    )
