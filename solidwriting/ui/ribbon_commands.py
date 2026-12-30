# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The ribbon command table: tabs, groups, controls and their actions."""

# ruff: noqa: E501

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, cast

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
    QPen,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QBoxLayout,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QStylePainter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid as shiboken_valid
from unified_libs.math.math_ast import MathEquation
from unified_libs.math.mathml.serialize import serialize_mathml
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import (
    edit_equation_cmd,
    edit_inline_equation_cmd,
    find_sdt_ranges,
    insert_equation,
    insert_inline_equation,
    insert_symbol_cmd,
    sdt_at_position,
    set_char_style,
    set_para_props,
)
from solidwriting.editor.state import Command
from solidwriting.model.document import Block, CharStyle, Document, Paragraph
from solidwriting.model.ops import container_blocks, container_of, slice_runs
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.stylesheet import Stylesheet, default_stylesheet
from solidwriting.model.text import block_by_id, locate_paragraph, paragraph_at, text_of_runs
from solidwriting.model.units import px_to_pt
from solidwriting.ui.context_menu import (
    show_context_menu,  # noqa: F401 - the minibar resolves it through this module so tests can patch it
)
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.equation_editor import EquationEditorOptions, show_equation_editor
from solidwriting.ui.equation_target import EquationEdit
from solidwriting.ui.font_dialog import FontDialogInitial, FontDialogOptions, show_font_dialog
from solidwriting.ui.i18n import locale_options, tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.input_dialog import (
    show_input_dialog,  # noqa: F401 - the call site resolves it through this module so tests can patch it
)
from solidwriting.ui.mobile_sheet import (
    configure_mobile_combo_popup,
    install_touch_scroll,
)
from solidwriting.ui.native_theme import (
    build_palette,
    colors_for,
    format_shortcut,
    palette_with,
    pin_text_ink_deep,
)
from solidwriting.ui.organize_pages import (
    OrganizePagesEditor,
    OrganizePagesOptions,
    show_organize_pages,
)
from solidwriting.ui.page_layout import PageLayoutEditor, PageLayoutOptions, show_page_layout
from solidwriting.ui.paragraph_dialog import (
    ParagraphDialogCallbacks,
    ParagraphDialogInit,
    show_paragraph_dialog,
)
from solidwriting.ui.preference_store import preference_store
from solidwriting.ui.prefs import read_pref, write_pref
from solidwriting.ui.recent_list import push_recent, read_recent
from solidwriting.ui.ribbon import (
    CustomizeRibbon,
    RibbonAnchor,
    RibbonButtonSpec,
    RibbonGroupSpec,
    RibbonMoveTarget,
    RibbonTabSpec,
    anchor_before_id,
)
from solidwriting.ui.ribbon_chrome import OverflowMixin, PaletteShortcutMixin, QatMixin
from solidwriting.ui.ribbon_tab_chart import ChartTabMixin
from solidwriting.ui.ribbon_tab_collapse import CollapseMixin
from solidwriting.ui.ribbon_tab_design import DesignTabMixin
from solidwriting.ui.ribbon_tab_diagram import DiagramTabMixin
from solidwriting.ui.ribbon_tab_equation import EquationTabMixin
from solidwriting.ui.ribbon_tab_extra import (
    DrawTabMixin,
    HelpTabMixin,
)
from solidwriting.ui.ribbon_tab_file import FileTabMixin
from solidwriting.ui.ribbon_tab_header_footer import HeaderFooterTabMixin
from solidwriting.ui.ribbon_tab_home import HomeTabMixin
from solidwriting.ui.ribbon_tab_insert import InsertTabMixin
from solidwriting.ui.ribbon_tab_minibar import MinibarMixin
from solidwriting.ui.ribbon_tab_misc import (
    DeveloperTabMixin,
    LayoutTabMixin,
    TableTabMixin,
    ViewTabMixin,
)
from solidwriting.ui.ribbon_tab_references import ReferencesTabMixin
from solidwriting.ui.ribbon_tab_review import ReviewTabMixin
from solidwriting.ui.ribbon_tab_zoom import ZoomMixin
from solidwriting.ui.ribbon_widgets import (
    _CAT_FONT_PX,
    _MENU_MIN_WIDTH,
    _POP_FONT_PX,
    CARET_GLYPH,
    CHROME_PREF_KEY,
    COLOR_RECENT_KEY,
    PALETTE,
    SDT_INSERT_FLASH,  # noqa: F401 - re-exported for the test import surface
    SHAPE_DASHES,
    SHAPE_STROKE_WIDTHS,
    SIZE_PRESETS,
    SPACINGS,
    THEME_COLORS,
    THEME_UI_OFFERED,
    EnableBinding,
    MenuItem,
    RibbonAction,
    _apply_face_style,
    _class_with,
    _insert_widget,
    _paint_pop_label,
    _paint_pop_row,
    _pct,
    _pop_action_rule,
    _sep_palette,
    _toolbar_fonts,
    current_format,
    rib_slug,
    rib_unique_id,
    set_control_icon,
    text_value,
)
from solidwriting.ui.sdt_inspector import SdtInspectorData, SdtInspectorOptions, show_sdt_inspector
from solidwriting.ui.settings_dialog import (
    THEME_OPTIONS,
    SettingsGroup,
    SettingsSegmentedRow,
    normalize_theme_value,
)
from solidwriting.ui.settings_window import (
    SettingsWindow,
    SettingsWindowHandle,
    SettingsWindowOptions,
    show_settings_window,
)
from solidwriting.ui.style_manager import (
    ChildContent,
    ChildPreview,
    ChildRenderOptions,
    SampleSpec,
    StyleKind,
    StyleManagerEditor,
    StyleManagerOptions,
    sample_spec,
    show_style_manager,
    style_sample_char,
)
from solidwriting.ui.symbol_picker import SymbolPickerOptions, show_symbol_picker
from solidwriting.ui.ui_tokens import tokens_for

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from solidwriting.ui.main_window import EditorApp

__all__ = [
    "PALETTE",
    "SHAPE_DASHES",
    "SHAPE_STROKE_WIDTHS",
    "SIZE_PRESETS",
    "SPACINGS",
    "THEME_COLORS",
    "RibbonController",
    "build_ribbon",
    "current_format",
    "current_para_style",
]


class _RibbonDropButton(QToolButton):
    """Ribbon tool button that paints a clean vector drop-down chevron."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._drop_caret = False
        self._caret_only = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_drop_caret(self, enabled: bool, *, caret_only: bool = False) -> None:
        if self._drop_caret == enabled and self._caret_only == caret_only:
            return
        self._drop_caret = enabled
        self._caret_only = caret_only
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt widget API
        sz = super().sizeHint()
        if self._drop_caret and not self._caret_only:
            return QSize(sz.width() + 12, sz.height())
        return sz

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt widget API
        sz = super().minimumSizeHint()
        if self._drop_caret and not self._caret_only:
            return QSize(sz.width() + 12, sz.height())
        return sz

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt widget API
        del event
        from solidwriting.ui.native_theme import resolve_theme_name

        win = self.window()
        raw_theme = win.property("sw_theme") if win is not None else None
        theme_key = resolve_theme_name(raw_theme if isinstance(raw_theme, str) else "light")
        tok = tokens_for(theme_key)
        active = self.property("active") is True
        if active:
            sp = QStylePainter(self)
            sp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            opt = QStyleOptionToolButton()
            self.initStyleOption(opt)
            border = QColor(tok.accent_fill)
            fill = QColor(tok.accent_subtle)
            text_ink = QColor(tok.accent_text)
            if not self.isEnabled():
                border.setAlpha(110)
                fill.setAlpha(110)
                text_ink = QColor(tok.disabled_ink)
            rect = self.rect().adjusted(1, 1, -1, -1)
            sp.setPen(QPen(border, 1.25))
            sp.setBrush(fill)
            sp.drawRoundedRect(rect, 5.0, 5.0)
            bar_pen = QPen(
                border,
                2.0,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            sp.setPen(bar_pen)
            sp.drawLine(
                rect.left() + 5, rect.bottom() - 1, rect.right() - 5, rect.bottom() - 1
            )
            opt.palette.setColor(QPalette.ColorRole.ButtonText, text_ink)
            opt.palette.setColor(QPalette.ColorRole.WindowText, text_ink)
            opt.state &= ~QStyle.StateFlag.State_On
            opt.state &= ~QStyle.StateFlag.State_Sunken
            opt.state &= ~QStyle.StateFlag.State_Raised
            sp.drawControl(QStyle.ControlElement.CE_ToolButtonLabel, opt)
            sp.end()
        else:
            opt = QStyleOptionToolButton()
            self.initStyleOption(opt)
            sp = QStylePainter(self)
            sp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            is_sunken = bool(
                opt.state & (QStyle.StateFlag.State_Sunken | QStyle.StateFlag.State_On)
            )
            is_hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
            if self.isEnabled() and (is_sunken or is_hover):
                rect = self.rect().adjusted(1, 1, -1, -1)
                fill = QColor(tok.accent_subtle if is_sunken else tok.surface_hover)
                border = QColor(tok.accent_fill if is_sunken else tok.border_subtle)
                sp.setPen(QPen(border, 1.0))
                sp.setBrush(fill)
                sp.drawRoundedRect(rect, 5.0, 5.0)
            if (
                self._drop_caret
                and self.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
                and self.text()
            ):
                opt.rect = self.rect().adjusted(0, -1, 0, -9)
            opt.state &= ~(
                QStyle.StateFlag.State_On
                | QStyle.StateFlag.State_Sunken
                | QStyle.StateFlag.State_Raised
            )
            sp.drawControl(QStyle.ControlElement.CE_ToolButtonLabel, opt)
            sp.end()
        if not self._drop_caret:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        role = QPalette.ColorRole.ButtonText
        group = QPalette.ColorGroup.Normal if self.isEnabled() else QPalette.ColorGroup.Disabled
        color = QColor(self.palette().color(group, role))
        if self.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon and self.text():
            cx = self.width() * 0.5
            cy = self.height() - 4.0
        else:
            cx = (
                self.width() * 0.5
                if self._caret_only
                else max(self.width() - 7.5, self.width() * 0.5)
            )
            cy = self.height() * 0.5 + 0.5
        pen = QPen(
            color,
            1.35,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        path = QPainterPath()
        path.moveTo(cx - 2.8, cy - 1.3)
        path.lineTo(cx, cy + 1.5)
        path.lineTo(cx + 2.8, cy - 1.3)
        painter.drawPath(path)
        painter.end()


class _SwatchButton(_RibbonDropButton):
    """Split colour button face that paints the live colour bar inside its own bounds."""

    def __init__(self, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._swatch_color = QColor(color)
        self._fill = self._swatch_color

    def set_colour(self, color: str) -> None:
        self._swatch_color = QColor(color)
        self._fill = self._swatch_color
        self.update()

    def swatch_color_hex(self) -> str:
        return self._swatch_color.name().lower()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bar_w = min(20.0, max(12.0, float(self.width()) - 10.0))
        bar_h = 3.0
        bx = (self.width() - bar_w) / 2.0
        by = max(4.0, self.height() - bar_h - 4.0)
        fill = QColor(self._swatch_color)
        if not self.isEnabled():
            fill.setAlpha(120)
        path = QPainterPath()
        path.addRoundedRect(QRectF(bx, by, bar_w, bar_h), 1.5, 1.5)
        painter.fillPath(path, fill)
        if fill.lightness() > 215 and self.isEnabled():
            painter.setPen(QPen(QColor(0, 0, 0, 70), 0.75))
            painter.drawPath(path)
        painter.end()


class _SelectMenuButton(_RibbonDropButton):
    """Ribbon menu button backing preset choices with a drop-down menu."""

    currentIndexChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._items: list[tuple[str, Any]] = []
        self._index: int = -1

    def addItem(self, label: str, data: Any = None) -> None:  # noqa: N802 - Qt combo parity
        self._items.append((label, data))
        if self._index < 0:
            self._index = 0

    def count(self) -> int:
        return len(self._items)

    def itemText(self, index: int) -> str:  # noqa: N802 - Qt combo parity
        return self._items[index][0] if 0 <= index < len(self._items) else ""

    def itemData(self, index: int) -> Any:  # noqa: N802 - Qt combo parity
        return self._items[index][1] if 0 <= index < len(self._items) else None

    def findData(self, value: Any) -> int:  # noqa: N802 - Qt combo parity
        for i, (_lbl, data) in enumerate(self._items):
            if data == value:
                return i
        return -1

    def currentIndex(self) -> int:  # noqa: N802 - Qt combo parity
        return self._index

    def currentData(self) -> Any:  # noqa: N802 - Qt combo parity
        return self.itemData(self._index)

    def currentText(self) -> str:  # noqa: N802 - Qt combo parity
        return self.itemText(self._index)

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 - Qt combo parity
        if not (0 <= index < len(self._items)):
            return
        self._index = index
        if not self.signalsBlocked():
            self.currentIndexChanged.emit(index)


def _split_face(face: str) -> tuple[str, str, str]:
    match = re.search(r"<span([^>]*)>(.*?)</span>", face, re.S | re.DOTALL)
    if match is None:
        return face.strip(), "", ""
    head = face[: match.start()].strip()
    attrs = match.group(1)
    label = re.sub(r"<[^>]+>", "", match.group(2))
    style_match = re.search(r'style="([^"]*)"', attrs)
    style = style_match.group(1) if style_match else ""
    if not head.startswith("<svg"):
        return "", label, style
    return head, label, style



def _anchor_of(
    spec: RibbonTabSpec | RibbonGroupSpec | RibbonButtonSpec,
) -> RibbonAnchor:
    """The anchor half of a spec.

    ``solidwriting/ui/ribbon.py`` repeats ``before``/``after`` on each spec instead of
    subclassing (that module is read-only for this phase), so the widening
    happens at the three call sites.
    """
    return RibbonAnchor(before=spec.before, after=spec.after)


def _append_before_fill(layout: QLayout, widget: QWidget) -> None:
    """Append a widget to a row, before the trailing filler.
    A ribbon panel row (and the tab strip) starts with an ``addStretch``
    flex rows default to ``justify-content: flex-start`` while a plain Qt box spreads fixed-width
    items into equal gaps
    whose positions track the window width, so a custom button lands before
    groups sat at x=323 @1920 but x=227 @1440). Appends therefore land
    the filler; rows without one append as usual."""
    count = layout.count()
    last = layout.itemAt(count - 1) if count else None
    index = count - 1 if last is not None and last.widget() is None else count
    if isinstance(layout, QBoxLayout):
        layout.insertWidget(index, widget)
    else:  # pragma: no cover - ribbon rows are always box layouts
        layout.addWidget(widget)


# ---------------------------------------------------------------------------
# Registry node types
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RibbonItemNode:

    group_id: str
    widget: QWidget
    run: Callable[[], None]
    title: str
    is_button: bool = True


@dataclass(slots=True)
class RibbonGroupNode:

    tab_id: str
    group_el: QWidget
    container: QWidget


@dataclass(slots=True)
class RibbonTabNode:

    tab_id: str
    label: str
    button: QToolButton
    panel: QWidget


@dataclass(frozen=True, slots=True, kw_only=True)
class ToggleBinding:

    widget: QAbstractButton
    active: Callable[[CurrentFormat], bool]


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextualTab:

    tab_id: str
    button: QToolButton
    pred: Callable[[CurrentFormat], bool]


def current_para_style(app: EditorApp) -> Any:
    selection = app.runtime.selection
    if selection is None or selection.focus is None:
        return None
    loc = locate_paragraph(app.runtime.doc, selection.focus.block_id)
    if loc is None:
        return None
    return paragraph_at(app.runtime.doc, loc).style


# ---------------------------------------------------------------------------
# the content-control inspector's data builder
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _BlocksSummary:

    text: str
    para_count: int
    char_count: int


def _blocks_summary(blocks: Sequence[Block]) -> _BlocksSummary:
    """Plain-text summary of a block list: drives the inspector's empty check,
    copy button and char/paragraph counts."""
    text = ""
    para_count = 0
    char_count = 0
    for b in blocks:
        if b.kind == "paragraph":
            para_count += 1
            t = text_of_runs(b.runs)
            char_count += u16_len(t)
            text += t + "\n"
        else:
            text += ("[image]" if b.kind == "image" else "[table]") + "\n"
    return _BlocksSummary(
        text=text.rstrip("\n"),
        para_count=para_count,
        char_count=char_count,
    )


def _sdt_inspector_data(doc: Document, sdt_id: str) -> SdtInspectorData | None:
    """Return the five-field ``SdtInspectorData``.

    The ``blocks``, ``block_level`` and ``multi_block`` extensions exist only
    to feed the editable child editor, which is unavailable."""
    props = (doc.sdts or {}).get(sdt_id)
    if props is None:
        return None
    ranges = find_sdt_ranges(doc, sdt_id)
    if not ranges:
        return SdtInspectorData(
            id=sdt_id, props=props, text="", paragraph_count=0, char_count=0
        )
    first, last = ranges[0], ranges[-1]
    first_block = block_by_id(doc, first.block_id)
    inline_partial = (
        len(ranges) == 1
        and first_block is not None
        and (
            first.start > 0
            or first.end < u16_len(text_of_runs(first_block.runs))
        )
    )
    # Block-level control: its whole top-level block span.
    if not inline_partial:
        fc = container_of(doc, first.block_id)
        lc = container_of(doc, last.block_id)
        if fc is not None and lc is not None and fc.where == lc.where:
            span = container_blocks(doc, fc.where)[fc.index : lc.index + 1]
            s = _blocks_summary(span)
            return SdtInspectorData(
                id=sdt_id,
                props=props,
                text=s.text,
                paragraph_count=s.para_count,
                char_count=s.char_count,
            )
    # Inline / cell-hosted: one paragraph per tagged range (text only).
    paras: list[Paragraph] = []
    for rr in ranges:
        block = block_by_id(doc, rr.block_id)
        if block is None:
            continue
        paras.append(
            Paragraph(
                id=f"sw-sdt-{rr.block_id}-{rr.start}",
                revision=0,
                runs=slice_runs(block.runs, rr.start, rr.end),
                style=block.style,
            )
        )
    s = _blocks_summary(paras)
    return SdtInspectorData(
        id=sdt_id,
        props=props,
        text=s.text,
        paragraph_count=s.para_count,
        char_count=s.char_count,
    )


# ---------------------------------------------------------------------------
# - anchored popovers: open/close/menu
# ---------------------------------------------------------------------------


class _Popover(QFrame):
    """A popover hosted in a ``Qt.Popup`` frame.

    A popup window gets click-outside dismissal for free, and Escape
    routes to :meth:`keyPressEvent`, which refocuses the editor. The
    frame is parentless, so no window-level paint reaches it: the panel
    fills itself from ``Window`` (``autoFillBackground``) and reads
    ``WindowText``. :func:`_paint_pop_row`, :func:`_paint_pop_label`,
    :func:`_paint_pop_select` and :class:`_CellFace` give the hosted
    surfaces their own palettes, and the 13 px panel font reaches every
    child that sets no font of its own.
    """

    def __init__(
        self,
        content: QWidget,
        on_close: Callable[[], None],
        on_hidden: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint,
        )
        self._on_close = on_close
        self._on_hidden = on_hidden
        self.setObjectName("sw-pop")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(0)
        layout.addWidget(content)
        font = self.font()  # 13 px panel face
        font.setPixelSize(_POP_FONT_PX)
        self.setFont(font)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self._on_close()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
        callback = self._on_hidden
        if callback is not None:
            self._on_hidden = None
            callback()
        super().hideEvent(event)


_POP_MARGIN = 6
_POP_GAP = 3


def _anchor_rect(anchor: QWidget | QRect) -> QRect:
    if isinstance(anchor, QRect):
        return anchor
    return QRect(anchor.mapToGlobal(QPoint(0, 0)), anchor.size())


def _screen_at(point: QPoint) -> Any:
    override = QApplication.__dict__.get("screenAt")
    if override is not None:
        return QApplication.screenAt(point)
    return QGuiApplication.screenAt(point)


def _primary_screen() -> Any:
    override = QApplication.__dict__.get("primaryScreen")
    if override is not None:
        return QApplication.primaryScreen()
    return QGuiApplication.primaryScreen()


def _screen_for_anchor(rect: QRect) -> Any:
    center = rect.center()
    screen = _screen_at(center)
    if screen is None and rect.topLeft() != center:
        screen = _screen_at(rect.topLeft())
    if screen is None:
        screen = _primary_screen()
    return screen


def _popover_bounds(rect: QRect) -> QRect:
    screen = _screen_for_anchor(rect)
    if screen is None:
        return QRect(0, 0, 1024, 768)
    bounds = screen.availableGeometry()
    if bounds.width() <= 0 or bounds.height() <= 0:
        return QRect(0, 0, 1024, 768)
    return bounds


def _popover_max_size(bounds: QRect) -> QSize:
    return QSize(
        max(1, bounds.width() - 2 * _POP_MARGIN),
        max(1, bounds.height() - 2 * _POP_MARGIN),
    )


def _clamp(pos: QPoint, size: QSize, bounds: QRect) -> QPoint:
    left = bounds.x() + _POP_MARGIN
    top = bounds.y() + _POP_MARGIN
    right = bounds.x() + bounds.width() - _POP_MARGIN
    bottom = bounds.y() + bounds.height() - _POP_MARGIN
    width = min(max(1, size.width()), max(1, right - left))
    height = min(max(1, size.height()), max(1, bottom - top))
    x = min(max(pos.x(), left), max(left, right - width))
    y = min(max(pos.y(), top), max(top, bottom - height))
    return QPoint(x, y)


def _popover_origin(anchor: QRect, size: QSize, bounds: QRect) -> QPoint:
    left = bounds.x() + _POP_MARGIN
    top = bounds.y() + _POP_MARGIN
    right = bounds.x() + bounds.width() - _POP_MARGIN
    bottom = bounds.y() + bounds.height() - _POP_MARGIN
    width = min(max(1, size.width()), max(1, right - left))
    height = min(max(1, size.height()), max(1, bottom - top))
    x = min(max(anchor.x(), left), max(left, right - width))
    below = anchor.y() + anchor.height() + _POP_GAP
    above = anchor.y() - _POP_GAP - height
    if below + height <= bottom:
        y = below
    elif above >= top:
        y = above
    else:
        space_below = bottom - below
        space_above = anchor.y() - _POP_GAP - top
        y = below if space_below >= space_above else above
        y = min(max(y, top), max(top, bottom - height))
    return QPoint(x, y)


def _is_touch_ui(app: Any) -> bool:
    """True when the active shell uses touch-sized controls (mobile or touch sim)."""
    profile = getattr(app, "platform_profile", None)
    if getattr(profile, "is_mobile", False):
        return True
    touch_sim = getattr(app, "touch_simulation_enabled", None)
    if callable(touch_sim):
        try:
            if touch_sim():
                return True
        except Exception:  # pragma: no cover - defensive
            pass
    state = getattr(app, "responsive_state", None)
    return bool(getattr(state, "touch_mode", False))


def _make_popover_scrollable(pop: QFrame, content: QWidget) -> QScrollArea:
    layout = pop.layout()
    scroll = QScrollArea(pop)
    scroll.setObjectName("sw-pop-scroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    scroll.setAutoFillBackground(False)
    scroll.viewport().setAutoFillBackground(False)
    if layout is not None:
        layout.removeWidget(content)
    scroll.setWidget(content)
    if layout is not None:
        layout.addWidget(scroll)
    install_touch_scroll(scroll, horizontal=True, vertical=True)
    return scroll


class RibbonController(
    FileTabMixin,
    HomeTabMixin,
    InsertTabMixin,
    DrawTabMixin,
    HeaderFooterTabMixin,
    DesignTabMixin,
    LayoutTabMixin,
    ReferencesTabMixin,
    ReviewTabMixin,
    TableTabMixin,
    EquationTabMixin,
    ChartTabMixin,
    DiagramTabMixin,
    ViewTabMixin,
    DeveloperTabMixin,
    HelpTabMixin,
    OverflowMixin,
    QatMixin,
    PaletteShortcutMixin,
    ZoomMixin,
    MinibarMixin,
    CollapseMixin,
    QObject,
):

    def __init__(self, app: EditorApp) -> None:
        super().__init__(app)
        self.app = app
        self.host = app.toolbar
        self.tabs_by_id: dict[str, RibbonTabNode] = {}
        self.groups_by_id: dict[str, RibbonGroupNode] = {}
        self.items_by_id: dict[str, RibbonItemNode] = {}
        self.toggle_buttons: list[ToggleBinding] = []
        self.enable_buttons: list[EnableBinding] = []
        self.contextual_tabs: list[ContextualTab] = []
        self.marks_buttons: list[QAbstractButton] = []
        self.controls: QWidget = QWidget()
        self.cur_tab_id = ""
        self.cur_group_id = ""
        self.active_pop: _Popover | None = None
        self._pop_anchor: QWidget | None = None
        self._style_cards: dict[str, QAbstractButton] = {}
        self._style_gallery: QWidget | None = None
        self._hide_unused_styles = False
        self._last_sheet: Any = False
        self._last_used_sig = ""
        self._last_sync_key: Any = None
        self._cur_line_height: float | None = None
        self._minibar: QWidget | None = None
        self._ribbon_palette_button: QToolButton | None = None
        self._collapse_btn: QToolButton | None = None
        self._qat_autosave: QAbstractButton | None = None
        self._qat_undo: QAbstractButton | None = None
        self._qat_redo: QAbstractButton | None = None
        self._zoom_sel: QComboBox | None = None
        self._font_select: QComboBox | None = None
        self._size_input: Any = None
        self._current_chrome: Literal["ribbon", "minimal"] = "ribbon"
        self._color_dialog: QColorDialog | None = None
        self._destroyed = False
        # dialog handles
        self._font_dlg: Any = None
        self._para_dlg: Any = None
        self._style_mgr: Any = None
        self._page_layout_dlg: Any = None
        self._organize_dlg: Any = None
        self._symbol_picker: Any = None
        self._sdt_inspector: Any = None
        #: The Properties button, marked ``active`` while its dialog is up.
        self._sdt_props_btn: QAbstractButton | None = None
        self._settings_dlg: Any = None
        self._equation_dlg: Any = None
        self._equation_edit: EquationEdit | None = None
        self._open_dialogs: list[Any] = []
        self.unavailable: list[tuple[str, str]] = []
        self._built = False
        self._overflow_btn: QToolButton | None = None
        self._collapse_shortcut: QShortcut | None = None
        self._palette_shortcut: QShortcut | None = None
        self.customize: CustomizeRibbon | None = None
        self._minibar_layout: QHBoxLayout | None = None
        # --- widgets the tab builders + sync keep a handle on ----------------
        self._size_input_widget: QWidget | None = None
        self._size_caret: QAbstractButton | None = None
        self._case_btn: QAbstractButton | None = None
        self._spacing_btn: QAbstractButton | None = None
        self._filter_btn: QAbstractButton | None = None
        self._zoom_out_btn: QAbstractButton | None = None
        self._zoom_in_btn: QAbstractButton | None = None
        # - - the View tab's pressed states, restated by sync_view_toggles
        self._view_ruler_btn: QAbstractButton | None = None
        self._view_vruler_btn: QAbstractButton | None = None
        self._view_grid_btn: QAbstractButton | None = None
        self._view_snap_btn: QAbstractButton | None = None
        self._view_print_layout_btn: QAbstractButton | None = None
        self._view_focus_btn: QAbstractButton | None = None
        self._view_one_page_btn: QAbstractButton | None = None
        self._view_multi_page_btn: QAbstractButton | None = None
        self._view_nav_btn: QAbstractButton | None = None
        self._ribbon_checkboxes: list[QCheckBox] = []
        self._ribbon_separators: list[QWidget] = []
        self._draw_color: str = "#2b579a"
        self._draw_width_pt: float = 1.5
        self._minibar_style: QComboBox | None = None
        self._minibar_glyphs: list[tuple[QAbstractButton, Callable[[CurrentFormat], bool]]] = []
        self._style_mgr_editor: StyleManagerEditor | None = None
        self._page_layout_editor: PageLayoutEditor | None = None
        self._organize_editor: OrganizePagesEditor | None = None
        # order registries backing ``RibbonApi``
        #: tab id -> group ids in display order.
        self.group_order: dict[str, list[str]] = {}
        #: group id -> item ids in display order.
        self.group_items: dict[str, list[str]] = {}
        self.customize_errors: list[BaseException] = []
        self.quick_actions: list[RibbonAction] = []
        self._zoom_custom: set[str] = set()
        self._palette_handle: Any = None
        self._style_fill_filter: Any = None
        self._minibar_insert_btn: QToolButton | None = None

    # ------------------------------------------------------------------
    # small helpers
    # ------------------------------------------------------------------

    def focus_editor(self) -> None:
        """``editor.focus`` (called after most commands)."""
        self.app.view.setFocus()

    @property
    def _parent_widget(self) -> QWidget:
        return self.controls

    def _append(self, widget: QWidget) -> None:
        layout = self.controls.layout()
        if layout is not None:
            layout.addWidget(widget)

    def _hbox(self, parent: QWidget, spacing: int = 2) -> QHBoxLayout:
        layout = QHBoxLayout(parent)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(spacing)
        return layout

    def register(
        self,
        widget: QWidget,
        base: str,
        *,
        title: str,
        run: Callable[[], None] | None = None,
        is_button: bool = True,
        item_id: str | None = None,
    ) -> str | None:
        """``${curGroupId}.${ribSlug(base)}``, de-duped inside
        ``ribItemsById``; nothing registers outside a group."""
        if not self.cur_group_id:
            return None
        item_id = rib_unique_id(
            item_id or f"{self.cur_group_id}.{rib_slug(base)}", self.items_by_id
        )
        if run is None:
            # isinstance guard (a defaulted-parameter lambda does not infer).
            def click_widget() -> None:
                if isinstance(widget, QAbstractButton):
                    widget.click()

            run = click_widget
        self.items_by_id[item_id] = RibbonItemNode(
            group_id=self.cur_group_id,
            widget=widget,
            run=run,
            title=title,
            is_button=is_button,
        )
        self.group_items.setdefault(self.cur_group_id, []).append(item_id)
        return item_id

    # ------------------------------------------------------------------
    # - Tabs
    # ------------------------------------------------------------------

    def tab(
        self,
        tab_id: str,
        label: str,
        kind: Literal["file"] | None = None,
        contextual: Callable[[CurrentFormat], bool] | None = None,
    ) -> QWidget:
        """Add a ribbon tab and return its panel.

        A ``file`` tab gets the file class; a contextual tab gets the contextual
        styling.
        """
        panel = self.host.add_tab(tab_id, label, file_tab=(kind == "file"))
        button = self.host.button(tab_id)
        if button is None:  # pragma: no cover - RibbonHost always makes one
            raise RuntimeError(f"ribbon host refused tab {tab_id!r}")
        if contextual is not None:
            # contextual tabs start hidden, revealed by sync_toolbar.
            button.setProperty("rib-tab-ctx", True)
            button.setVisible(False)
            self.contextual_tabs.append(
                ContextualTab(tab_id=tab_id, button=button, pred=contextual)
            )
        self.tabs_by_id[tab_id] = RibbonTabNode(
            tab_id=tab_id, label=label, button=button, panel=panel
        )
        self.cur_tab_id = tab_id
        return panel

    def show_tab(self, tab_id: str) -> None:
        self.host.show_tab(tab_id)

    # ------------------------------------------------------------------
    # - group / groupRows / sep
    # ------------------------------------------------------------------

    def _tab_id_for(self, panel: QWidget) -> str:
        for node in self.tabs_by_id.values():
            if node.panel is panel:
                return node.tab_id
        return self.cur_tab_id

    def _begin_group(
        self,
        label: str,
        container: QWidget,
        group_el: QWidget,
        panel: QWidget,
        group_id: str | None = None,
    ) -> None:
        policy = group_el.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Maximum)
        group_el.setSizePolicy(policy)
        tab_id = self._tab_id_for(panel)
        if group_id is None:
            group_id = rib_unique_id(f"{tab_id}.{rib_slug(label)}", self.groups_by_id)
        self.cur_group_id = group_id
        self.groups_by_id[self.cur_group_id] = RibbonGroupNode(
            tab_id=tab_id, group_el=group_el, container=container
        )
        self.group_order.setdefault(tab_id, []).append(self.cur_group_id)
        self.controls = container
        if container.layout() is None:
            self._hbox(container)

    def group(self, panel: QWidget, label: str, group_id: str | None = None) -> None:
        group_el = QWidget(panel)
        group_el.setObjectName("rib-group")
        outer = QVBoxLayout(group_el)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(2)
        controls = QWidget(group_el)
        controls.setObjectName("rib-controls")
        self._hbox(controls, spacing=6)
        caption = QLabel(tl(label), group_el)
        caption.setObjectName("rib-label")
        cap_font = caption.font()
        cap_font.setPixelSize(10)
        caption.setFont(cap_font)
        caption.setPalette(
            palette_with(
                self.app.theme_name,
                {QPalette.ColorRole.WindowText: tokens_for(self.app.theme_name).ink_muted},
            )
        )
        outer.addWidget(controls, 1)
        outer.addWidget(caption, 0, Qt.AlignmentFlag.AlignHCenter)
        self._add_to_panel(panel, group_el)
        self._begin_group(label, controls, group_el, panel, group_id)

    def group_rows(self, panel: QWidget, label: str) -> Callable[[], None]:
        """The returned callable opens a fresh row and points the item helpers at"""
        group_el = QWidget(panel)
        group_el.setObjectName("rib-group")
        outer = QVBoxLayout(group_el)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(2)
        rows = QWidget(group_el)
        rows.setObjectName("rib-rows")
        row_layout = QVBoxLayout(rows)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(4)
        row_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        caption = QLabel(tl(label), group_el)
        caption.setObjectName("rib-label")
        cap_font = caption.font()
        cap_font.setPixelSize(10)
        caption.setFont(cap_font)
        caption.setPalette(
            palette_with(
                self.app.theme_name,
                {QPalette.ColorRole.WindowText: tokens_for(self.app.theme_name).ink_muted},
            )
        )
        outer.addWidget(rows, 1)
        outer.addWidget(caption, 0, Qt.AlignmentFlag.AlignHCenter)
        self._add_to_panel(panel, group_el)
        self._begin_group(label, rows, group_el, panel)
        group_id = self.cur_group_id

        def open_row() -> None:
            fresh = QWidget(rows)
            fresh.setObjectName("rib-row")
            self._hbox(fresh)
            row_layout.addWidget(fresh)
            self.controls = fresh
            node = self.groups_by_id.get(group_id)
            if node is not None:
                node.container = fresh  # custom adds land in the last row

        return open_row

    def _add_to_panel(self, panel: QWidget, group_el: QWidget) -> None:
        """Append a group to the panel's row."""
        layout = panel.layout()
        if layout is None:
            box = self._hbox(panel)
            box.addStretch(1)  # the filler: absorbs the leftover width
            _append_before_fill(box, group_el)
            return
        if layout.count() > 1:
            divider = QWidget(panel)
            divider.setObjectName("rib-group-sep")
            divider.setFixedWidth(1)
            divider.setFixedHeight(66)
            divider.setAutoFillBackground(True)
            divider.setPalette(_sep_palette(self.app.theme_name))
            self._ribbon_separators.append(divider)
            _append_before_fill(layout, divider)
        _append_before_fill(layout, group_el)

    def sep(self) -> None:
        rule = QWidget(self.controls)
        rule.setFixedWidth(1)
        rule.setFixedHeight(18)
        # Qt takes the box as fixed geometry; the hairline is the rule's own
        # fill.
        rule.setAutoFillBackground(True)
        rule.setPalette(_sep_palette(self.app.theme_name))
        self._ribbon_separators.append(rule)
        self._append(rule)
        self.register(rule, "sep", title="separator", is_button=False)

    # ------------------------------------------------------------------
    # - btn / txtBtn / bigBtn / marksToggleBtn / select / opt
    # ------------------------------------------------------------------

    def _make_button(
        self,
        container: QWidget,
        *,
        icon: str,
        label: str,
        title: str,
        caret: bool = False,
        big: bool = False,
        face_style: str = "",
        icon_size: int = 16,
        button_cls: type[QToolButton] = _RibbonDropButton,
    ) -> QToolButton:
        """Shared body of the plain, text and large ribbon buttons."""
        button = button_cls(container)
        display_title = format_shortcut(title)
        button.setToolTip(display_title)
        button.setAccessibleName(display_title)
        button.setAutoRaise(False)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setObjectName("rib-btn")
        raw_label = "" if label == CARET_GLYPH else label
        has_caret = caret or label == CARET_GLYPH
        has_content = bool(icon) or bool(raw_label)
        caret_only = has_caret and not has_content
        if isinstance(button, _RibbonDropButton):
            button.set_drop_caret(has_caret, caret_only=caret_only)
        if big:
            button.setProperty("rib-big", True)
            button.setAutoRaise(True)
            font = button.font()
            font.setPixelSize(11)
            button.setFont(font)
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextUnderIcon
            )
        elif icon and raw_label:
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
        elif icon:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        else:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        if icon:
            set_control_icon(button, icon, 22 if big else icon_size)
        if raw_label:
            translated = tl(raw_label)
            if translated == raw_label and "\n" in raw_label:
                flat = raw_label.replace("\n", " ")
                flat_tl = tl(flat)
                if flat_tl != flat:
                    if "\n" in flat_tl:
                        translated = flat_tl
                    elif " " in flat_tl:
                        parts = flat_tl.split(" ")
                        mid = max(1, len(parts) // 2)
                        translated = " ".join(parts[:mid]) + "\n" + " ".join(parts[mid:])
                    else:
                        translated = flat_tl
            text = translated
        else:
            text = raw_label
        if text:
            button.setText(text)
            if big:
                fm = button.fontMetrics()
                max_w = max((fm.horizontalAdvance(ln) for ln in text.splitlines()), default=0)
                extra_w = 26 if has_caret else 14
                button.setMinimumWidth(max(56 if has_caret else 50, max_w + extra_w))
                button.setMinimumHeight(74)
                button.setMaximumHeight(78)
        elif big:
            button.setMinimumWidth(56 if has_caret else 50)
            button.setMinimumHeight(74)
            button.setMaximumHeight(78)
        if face_style:
            _apply_face_style(button, face_style, self.app.theme_name)
        return button

    def btn(
        self,
        face: str,
        title: str,
        on_click: Callable[[], None],
        caret: bool = False,
        *,
        item_id: str | None = None,
    ) -> QToolButton:
        """Build a ribbon button from an icon glyph and an optional label."""
        icon, label, span_style = _split_face(face)
        button = self._make_button(
            self.controls,
            icon=icon,
            label=label,
            title=title,
            caret=caret,
            face_style=span_style,
        )
        button.clicked.connect(lambda _checked=False, fn=on_click: fn())
        self._append(button)
        self.register(button, title, title=title, run=on_click, item_id=item_id)
        return button

    def txt_btn(
        self,
        label: str,
        title: str,
        on_click: Callable[[], None],
        style: str = "",
        caret: bool = False,
    ) -> QToolButton:
        """Add a text-only button; the visible glyph is decorative and the title
        is the accessible name.
        """
        button = self._make_button(
            self.controls,
            icon="",
            label=label,
            title=title,
            caret=caret,
            face_style=style,
        )
        if not caret and len(label) <= 2:
            button.setMinimumWidth(max(button.minimumWidth(), 28))
        button.clicked.connect(lambda _checked=False, fn=on_click: fn())
        self._append(button)
        self.register(button, title, title=title, run=on_click)
        return button

    def big_btn(
        self,
        icon: str,
        caption: str,
        title: str,
        on_click: Callable[[], None],
        caret: bool = False,
        item_id: str | None = None,
    ) -> QToolButton:
        button = self._make_button(
            self.controls,
            icon=icon,
            label=caption.replace("<br>", "\n"),
            title=title,
            caret=caret,
            big=True,
        )
        button.clicked.connect(lambda _checked=False, fn=on_click: fn())
        self._append(button)
        self.register(button, title, title=title, run=on_click, item_id=item_id)
        return button

    def small_btn(
        self,
        icon: str,
        label: str,
        title: str,
        on_click: Callable[[], None],
        caret: bool = False,
        item_id: str | None = None,
    ) -> QToolButton:
        """Compact horizontal icon+label button for vertical stacks."""
        button = self._make_button(
            self.controls,
            icon=icon,
            label=label,
            title=title,
            caret=caret,
            icon_size=14,
        )
        button.setAutoRaise(True)
        button.setFixedHeight(22)
        button.setProperty("swCompactHeight", 22)
        font = button.font()
        font.setPixelSize(11)
        button.setFont(font)
        if button.text():
            text_w = button.fontMetrics().horizontalAdvance(button.text())
            button.setMinimumWidth(text_w + (28 if icon else 16) + (11 if caret else 0))
        button.clicked.connect(lambda _checked=False, fn=on_click: fn())
        layout = self.controls.layout()
        if isinstance(layout, QVBoxLayout):
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            self._append(button)
        self.register(button, title, title=title, run=on_click, item_id=item_id)
        return button

    def menu_btn(
        self,
        icon: str,
        caption: str,
        title: str,
        build_items: Callable[[], Sequence[MenuItem]],
        *,
        big: bool = True,
        item_id: str | None = None,
    ) -> QToolButton:
        """Ribbon button that opens a MenuItem popover on click."""
        if big:
            button = self._make_button(
                self.controls,
                icon=icon,
                label=caption.replace("<br>", "\n"),
                title=title,
                caret=True,
                big=True,
            )
            self._append(button)
        else:
            button = self._make_button(
                self.controls,
                icon=icon,
                label=caption,
                title=title,
                caret=True,
                icon_size=14,
            )
            button.setAutoRaise(True)
            button.setFixedHeight(22)
            button.setProperty("swCompactHeight", 22)
            font = button.font()
            font.setPixelSize(11)
            button.setFont(font)
            if button.text():
                button.setMinimumWidth(
                    button.fontMetrics().horizontalAdvance(button.text()) + (36 if icon else 24)
                )
            layout = self.controls.layout()
            if isinstance(layout, QVBoxLayout):
                layout.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
            else:
                self._append(button)

        def open_menu() -> None:
            self.open_pop(button, self.menu(list(build_items())))

        button.clicked.connect(lambda _checked=False: open_menu())
        self.register(button, title, title=title, run=open_menu, item_id=item_id)
        return button

    def select_menu(
        self,
        icon: str,
        caption: str,
        title: str,
        *,
        big: bool = True,
        extra_items: Callable[[], Sequence[MenuItem]] | None = None,
        skip_values: frozenset[str] = frozenset({"custom"}),
        item_id: str | None = None,
    ) -> _SelectMenuButton:
        """Ribbon drop-down button keeping combo-compatible data API for state sync."""
        button = cast(
            _SelectMenuButton,
            self._make_button(
                self.controls,
                icon=icon,
                label=caption.replace("<br>", "\n") if big else caption,
                title=title,
                caret=True,
                big=big,
                icon_size=14,
                button_cls=_SelectMenuButton,
            ),
        )
        if big:
            self._append(button)
        else:
            button.setAutoRaise(True)
            button.setFixedHeight(22)
            button.setProperty("swCompactHeight", 22)
            font = button.font()
            font.setPixelSize(11)
            button.setFont(font)
            if button.text():
                button.setMinimumWidth(
                    button.fontMetrics().horizontalAdvance(button.text()) + (36 if icon else 24)
                )
            layout = self.controls.layout()
            if isinstance(layout, QVBoxLayout):
                layout.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
            else:
                self._append(button)

        def open_menu() -> None:
            cur = button.currentIndex()
            entries: list[MenuItem] = []
            for idx in range(button.count()):
                val = str(button.itemData(idx) or "")
                if val in skip_values:
                    continue
                entries.append(
                    MenuItem(
                        label=button.itemText(idx),
                        current=(idx == cur),
                        on_click=partial(button.setCurrentIndex, idx),
                    )
                )
            if extra_items is not None:
                entries.extend(extra_items())
            self.open_pop(button, self.menu(entries))

        button.clicked.connect(lambda _checked=False: open_menu())
        self.register(button, title, title=title, run=open_menu, is_button=False, item_id=item_id)
        return button

    def begin_col(self, spacing: int = 1) -> QWidget:
        """Open a vertical stack column inside the active controls strip."""
        prev = self.controls
        col = QWidget(prev)
        col.setObjectName("rib-col")
        layout = QVBoxLayout(col)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(spacing)
        layout.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self._append(col)
        self.controls = col
        return prev

    def end_col(self, prev: QWidget) -> None:
        self.controls = prev

    def check_box(
        self,
        label: str,
        title: str,
        checked: bool,
        on_toggle: Callable[[bool], None],
        item_id: str | None = None,
    ) -> QCheckBox:
        """Add a labeled QCheckBox bound to an editor toggle."""
        box = QCheckBox(tl(label), self.controls)
        box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        box.setToolTip(title)
        box.setAccessibleName(title)
        box.setChecked(checked)
        box.setFixedHeight(20)
        box.setProperty("swCompactHeight", 20)
        font = box.font()
        font.setPixelSize(11)
        box.setFont(font)
        box.toggled.connect(lambda state: on_toggle(bool(state)))
        self._style_ribbon_checkbox(box)
        self._ribbon_checkboxes.append(box)
        layout = self.controls.layout()
        if isinstance(layout, QVBoxLayout):
            layout.addWidget(box, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            self._append(box)
        self.register(box, title, title=title, is_button=True, item_id=item_id)
        return box

    def _style_ribbon_checkbox(self, box: QCheckBox, theme: Any = None) -> None:
        from solidwriting.ui.toggle_switch import checkbox_indicator_qss

        active_theme = theme or self.app.theme_name
        tok = tokens_for(active_theme)
        box.setStyleSheet(
            f"QCheckBox {{ color: {tok.ink_primary}; background: transparent; "
            "spacing: 5px; padding-right: 6px; }"
            f"QCheckBox:disabled {{ color: {tok.ink_muted}; }}"
            + checkbox_indicator_qss(active_theme, size=14, radius=3)
        )

    def retheme_controls(self, theme: Any = None) -> None:
        """Re-apply live theme stylesheets/palettes to ribbon checkboxes and separators."""
        active_theme = theme or self.app.theme_name
        for box in list(getattr(self, "_ribbon_checkboxes", ())):
            if shiboken_valid(box):
                self._style_ribbon_checkbox(box, active_theme)
        sep_pal = _sep_palette(active_theme)
        for sep_w in list(getattr(self, "_ribbon_separators", ())):
            if shiboken_valid(sep_w):
                sep_w.setPalette(sep_pal)
                sep_w.update()

    def marks_toggle_btn(self) -> QToolButton:
        """Add the formatting-marks toggle, reflected in every instance (Home and
        View).
        """
        button = self.btn(
            ICONS["marks"],
            "Show/hide formatting marks (spaces, tabs, paragraph ends, line breaks)",
            self._toggle_marks,
        )
        _class_with(
            button,
            "active",
            self.app.view.layer.get_show_formatting_marks(),
        )
        self.marks_buttons.append(button)
        return button

    def _toggle_marks(self) -> None:
        on = self.app.toggle_formatting_marks()
        for marks in self.marks_buttons:
            _class_with(marks, "active", on)

    def select(self, title: str, width: int) -> QComboBox:
        combo = QComboBox(self.controls)
        # a ribbon combo must stay out of Qt's focus chain, the same
        # way a ribbon button does (``_build_custom_button``): a click on the
        # font/size/style combo otherwise takes the keyboard from the view and
        # the NEXT keystroke is swallowed instead of typing into the document.
        combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        combo.setToolTip(title)
        combo.setAccessibleName(title)
        combo.setFixedWidth(width)
        self._append(combo)
        # palette harvest skips it; ``is_button=False`` mirrors that.
        self.register(combo, title, title=title, is_button=False)
        return combo

    def _sync_ribbon_touch_targets(self, mobile: bool) -> bool:
        """Keep ribbon controls at touch height on mobile and compact on desktop."""
        changed = False
        for node in self.items_by_id.values():
            widget = node.widget
            if not shiboken_valid(widget):
                continue
            compact_h = widget.property("swCompactHeight")
            if isinstance(compact_h, int) and compact_h > 0:
                target = 44 if mobile else compact_h
                if widget.maximumHeight() != target or widget.minimumHeight() != target:
                    widget.setFixedHeight(target)
                    changed = True
                base_min_w = widget.property("swBaseMinWidth")
                if not isinstance(base_min_w, int):
                    base_min_w = max(0, widget.minimumWidth())
                    widget.setProperty("swBaseMinWidth", base_min_w)
                has_text = isinstance(widget, QAbstractButton) and bool(widget.text())
                want_w = max(base_min_w, 44) if mobile and not has_text else base_min_w
                if widget.minimumWidth() != want_w:
                    widget.setMinimumWidth(want_w)
                    changed = True
                continue
            if isinstance(widget, QComboBox):
                base_h = widget.property("swBaseMinHeight")
                if not isinstance(base_h, int):
                    base_h = max(0, widget.minimumHeight())
                    widget.setProperty("swBaseMinHeight", base_h)
                want_h = max(base_h, 44) if mobile else base_h
                if widget.minimumHeight() != want_h:
                    widget.setMinimumHeight(want_h)
                    changed = True
                base_fixed_w = widget.property("swBaseFixedWidth")
                if not isinstance(base_fixed_w, int):
                    max_w = widget.maximumWidth()
                    if 0 < max_w < 76 and max_w == widget.minimumWidth():
                        base_fixed_w = max_w
                        widget.setProperty("swBaseFixedWidth", base_fixed_w)
                if isinstance(base_fixed_w, int) and base_fixed_w > 0:
                    want_w = max(base_fixed_w, 76) if mobile else base_fixed_w
                    if widget.minimumWidth() != want_w or widget.maximumWidth() != want_w:
                        widget.setFixedWidth(want_w)
                        changed = True
                configure_mobile_combo_popup(widget, mobile=mobile)
                continue
            if widget.property("swSwatchWrap") is True:
                target_h = 44 if mobile else 26
                main_btn = widget.findChild(QAbstractButton, "rib-swatch")
                caret_btn = widget.findChild(QAbstractButton, "rib-swatch-caret")
                if main_btn is not None:
                    base_w = main_btn.property("swBaseMinWidth")
                    if not isinstance(base_w, int):
                        base_w = max(0, main_btn.minimumWidth())
                        main_btn.setProperty("swBaseMinWidth", base_w)
                    want_main_w = max(base_w, 44) if mobile else max(base_w, 28)
                    if (
                        main_btn.minimumHeight() != target_h
                        or main_btn.maximumHeight() != target_h
                        or main_btn.minimumWidth() != want_main_w
                    ):
                        main_btn.setFixedHeight(target_h)
                        main_btn.setMinimumWidth(want_main_w)
                        changed = True
                if caret_btn is not None:
                    want_caret_w = 24 if mobile else 14
                    if (
                        caret_btn.minimumHeight() != target_h
                        or caret_btn.maximumHeight() != target_h
                        or caret_btn.minimumWidth() != want_caret_w
                        or caret_btn.maximumWidth() != want_caret_w
                    ):
                        caret_btn.setFixedSize(want_caret_w, target_h)
                        changed = True
                if widget.minimumHeight() != target_h or widget.maximumHeight() != target_h:
                    widget.setFixedHeight(target_h)
                    changed = True
                continue
            if isinstance(widget, QAbstractButton) and widget.property("ribBig") is not True:
                base_h = widget.property("swBaseMinHeight")
                if not isinstance(base_h, int):
                    base_h = max(0, widget.minimumHeight())
                    widget.setProperty("swBaseMinHeight", base_h)
                want_h = max(base_h, 44) if mobile else base_h
                if widget.minimumHeight() != want_h:
                    widget.setMinimumHeight(want_h)
                    changed = True
                base_w = widget.property("swBaseMinWidth")
                if not isinstance(base_w, int):
                    base_w = max(0, widget.minimumWidth())
                    widget.setProperty("swBaseMinWidth", base_w)
                want_w = max(base_w, 44) if mobile and not widget.text() else base_w
                if widget.minimumWidth() != want_w:
                    widget.setMinimumWidth(want_w)
                    changed = True
        for gallery in self.host.findChildren(QWidget, "rib-gallery"):
            if isinstance(gallery, QScrollArea):
                gallery.setHorizontalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                    if mobile
                    else Qt.ScrollBarPolicy.ScrollBarAsNeeded
                )
        return changed

    def opt(self, combo: QComboBox, value: str, label: str) -> None:
        combo.addItem(label, value)

    # ------------------------------------------------------------------
    # - toggle / enable
    # ------------------------------------------------------------------

    def toggle(
        self, button: QAbstractButton, active: Callable[[CurrentFormat], bool]
    ) -> QAbstractButton:
        self.toggle_buttons.append(ToggleBinding(widget=button, active=active))
        return button

    def enable(
        self,
        button: QAbstractButton,
        enabled: Callable[[CurrentFormat], bool],
        hint: str | None = None,
    ) -> QAbstractButton:
        self.enable_buttons.append(
            EnableBinding(
                widget=button,
                enabled=enabled,
                title=button.toolTip(),
                hint=hint,
            )
        )
        return button

    # ------------------------------------------------------------------
    # - openPop / closePop / menu / colour machinery
    # ------------------------------------------------------------------

    def close_pop(self) -> None:
        pop = self.active_pop
        if pop is None:
            return
        self.active_pop = None
        if self._pop_anchor is not None:
            _class_with(self._pop_anchor, "active", False)
            self._pop_anchor = None
        pop.hide()
        pop.deleteLater()

    def close_pop_and_focus(self) -> None:
        self.close_pop()
        self.focus_editor()

    def open_pop(self, anchor: QWidget | QRect, content: QWidget) -> _Popover:
        self.close_pop()
        pop = _Popover(content, self.close_pop_and_focus, self.close_pop)
        # The popover frame is parentless, so it must carry its own theme. It paints
        # the ground from the palette (panel ink follows the theme) and every hosted
        # widget below sets an explicit palette, so no colour depends on a stylesheet.
        # Light keeps the exact inactive colours: #ffffff panel, #323130 row ink.
        pop.setAutoFillBackground(True)
        pop.setPalette(build_palette(self.app.theme_name))
        pin_text_ink_deep(pop, theme=self.app.theme_name)
        self.active_pop = pop
        # the anchor wears ``active`` while the popover is up
        # .
        self._pop_anchor = None
        if isinstance(anchor, QWidget) and not any(
            binding.widget is anchor for binding in self.toggle_buttons
        ):
            self._pop_anchor = anchor
            _class_with(anchor, "active", True)
        rect = _anchor_rect(anchor)
        if _is_touch_ui(self.app):
            for child_widget in content.findChildren(QWidget):
                if isinstance(child_widget, QAbstractButton):
                    if child_widget.maximumHeight() < 44 and (
                        child_widget.minimumHeight() == child_widget.maximumHeight()
                    ):
                        child_widget.setFixedHeight(44)
                    elif child_widget.minimumHeight() < 44:
                        child_widget.setMinimumHeight(44)
                    if child_widget.width() < 44 and child_widget.maximumWidth() < 44:
                        child_widget.setFixedWidth(44)
                    elif child_widget.minimumWidth() < 44 and not child_widget.text():
                        child_widget.setMinimumWidth(44)
                elif isinstance(child_widget, (QComboBox, QLineEdit)):
                    child_widget.setMinimumHeight(max(44, child_widget.minimumHeight()))
        pop.adjustSize()
        bounds = _popover_bounds(rect)
        max_size = _popover_max_size(bounds)
        if pop.width() > max_size.width() or pop.height() > max_size.height():
            _make_popover_scrollable(pop, content)
            pop.adjustSize()
            pop.setMaximumSize(max_size)
            pop.resize(
                QSize(
                    min(pop.width(), max_size.width()),
                    min(pop.height(), max_size.height()),
                )
            )
        pop.move(_popover_origin(rect, pop.size(), bounds))
        pop.show()
        return pop

    def menu(self, items: Sequence[MenuItem]) -> QWidget:
        wrap = QWidget()
        wrap.setObjectName("sw-menu")
        wrap.setMinimumWidth(_MENU_MIN_WIDTH)  # 168 px menu width
        layout = QVBoxLayout(wrap)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(1)
        for item in items:
            row = QPushButton(wrap)
            row.setObjectName("sw-menu-item")
            mark = "\u2713  " if item.current else "   "
            row.setText(mark + item.label)
            row.setEnabled(bool(item.enabled))
            if item.tooltip:
                row.setToolTip(item.tooltip)
                row.setAccessibleName(f"{item.label}. {item.tooltip}")
            _paint_pop_row(row, self.app.theme_name)
            row.clicked.connect(
                lambda _checked=False, fn=item.on_click: self._run_menu_item(fn)
            )
            layout.addWidget(row)
        return wrap

    def _run_menu_item(self, on_click: Callable[[], Any]) -> None:
        self.close_pop()
        on_click()

    def record_color(self, color: str) -> None:
        push_recent(COLOR_RECENT_KEY, color.lower(), 10)

    def pick_color(self, initial: str, on_pick: Callable[[str], None]) -> None:
        """
        ``<input type=color>`` + apply-on-``change`` becomes a non-modal
        ``QColorDialog`` emitting ``colorSelected`` once per committed pick.
        """
        dialog = QColorDialog(QColor(initial), self.app.window)
        dialog.setWindowTitle(tl("Colour"))
        dialog.colorSelected.connect(lambda c: on_pick(c.name()))
        dialog.finished.connect(lambda _result, d=dialog: self._release_color_dialog(d))
        self._color_dialog = dialog
        dialog.open()

    def _release_color_dialog(self, dialog: QColorDialog) -> None:
        if self._color_dialog is dialog:
            self._color_dialog = None
        dialog.deleteLater()

    def swatch_grid(
        self, colors: Sequence[str], pick: Callable[[str], None]
    ) -> QWidget:
        grid = QWidget()
        grid.setObjectName("sw-swatches")
        layout = QGridLayout(grid)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        chip_size = 44 if _is_touch_ui(self.app) else 18
        for index, color in enumerate(colors):
            swatch = _ColourChip(color, grid)
            swatch.setFixedSize(chip_size, chip_size)
            swatch.setToolTip(color)
            swatch.setAccessibleName(color)
            swatch.clicked.connect(
                lambda _checked=False, c=color, p=pick: self._run_menu_item(
                    lambda: p(c)
                )
            )
            layout.addWidget(swatch, index // 6, index % 6)
        return grid

    def swatch_section(
        self,
        wrap: QWidget,
        layout: QLayout,
        title: str,
        colors: Sequence[str],
        pick: Callable[[str], None],
    ) -> None:
        head = QLabel(title, wrap)
        head.setObjectName("sw-grid-cat")
        _paint_pop_label(head, self.app.theme_name, px=_CAT_FONT_PX, bold=True)
        layout.addWidget(head)
        layout.addWidget(self.swatch_grid(colors, pick))

    def color_popover(
        self,
        anchor: QWidget | QRect,
        last: str,
        clear_label: str | None,
        on_pick: Callable[[str], None],
        on_clear: Callable[[], None] | None,
    ) -> None:
        """
        Recent + optional clear row + ``More colours...``."""

        def pick(color: str) -> None:
            self.record_color(color)
            on_pick(color)

        wrap = QWidget()
        layout = QVBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.swatch_grid(PALETTE, pick))
        self.swatch_section(wrap, layout, "Theme colours", THEME_COLORS, pick)
        recent = read_recent(COLOR_RECENT_KEY, 10)
        if recent:
            self.swatch_section(wrap, layout, "Recent colours", recent, pick)
        if clear_label and on_clear is not None:
            _pop_action_rule(layout, self.app.theme_name)
            clear = QPushButton(clear_label, wrap)
            clear.setObjectName("pop-action")
            _paint_pop_row(clear, self.app.theme_name)
            clear.clicked.connect(
                lambda _checked=False, fn=on_clear: self._run_menu_item(fn)
            )
            layout.addWidget(clear)
        _pop_action_rule(layout, self.app.theme_name)
        more = QPushButton(tl("More colours\u2026"), wrap)
        more.setObjectName("pop-action")
        _paint_pop_row(more, self.app.theme_name)
        more.clicked.connect(
            lambda _checked=False: self._more_colours(last, pick)
        )
        layout.addWidget(more)
        self.open_pop(anchor, wrap)

    def _more_colours(self, last: str, pick: Callable[[str], None]) -> None:
        self.close_pop()
        self.pick_color(last, pick)

    # ------------------------------------------------------------------
    # - swatch (split colour button) / listSplit
    # ------------------------------------------------------------------

    def swatch(
        self,
        *,
        face: str,
        initial: str,
        title: str,
        apply: Callable[[str], None],
        clear_label: str | None = None,
        on_clear: Callable[[], None] | None = None,
        active: Callable[[CurrentFormat], bool] | None = None,
    ) -> None:
        """OOXML's split colour button: full-height face with inset live colour bar
        and a matched-height caret button so highlight and text colour stay flush
        with neighbouring Font buttons on both desktop and mobile."""
        state = {"last": initial}
        wrap = QWidget(self.controls)
        wrap.setProperty("swSwatchWrap", True)
        outer = QHBoxLayout(wrap)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        icon, label, span_style = _split_face(face)
        main = self._make_button(
            wrap,
            icon=icon,
            label=label,
            title=title,
            face_style=span_style,
            button_cls=lambda p: _SwatchButton(state["last"], p),  # type: ignore[arg-type]
        )
        main.setObjectName("rib-swatch")
        main.setMinimumWidth(max(main.minimumWidth(), 28))
        main.setFixedHeight(26)
        main.clicked.connect(
            lambda _checked=False: self._apply_swatch(state["last"], apply)
        )
        outer.addWidget(main, 0, Qt.AlignmentFlag.AlignVCenter)
        caret_title = f"{title}: choose colour"
        more = self._make_button(
            wrap, icon="", label=CARET_GLYPH, title=caret_title
        )
        more.setObjectName("rib-swatch-caret")
        more.setFixedSize(14, 26)
        wrap.setFixedHeight(26)

        def open_color_pop(b: QAbstractButton) -> None:
            def on_pick(c: str) -> None:
                assert isinstance(main, _SwatchButton)
                self._pick_swatch(c, state, main, apply)

            self.color_popover(
                b,
                state["last"],
                clear_label,
                on_pick,
                self._clear_swatch(on_clear) if on_clear else None,
            )

        more.clicked.connect(lambda _checked=False, b=more: open_color_pop(b))
        outer.addWidget(more, 0, Qt.AlignmentFlag.AlignVCenter)
        self._append(wrap)
        # palette harvest skips it.
        self.register(wrap, title, title=title, run=lambda: main.click(), is_button=False)
        if active is not None:
            self.toggle_buttons.append(ToggleBinding(widget=main, active=active))

    def _apply_swatch(self, color: str, apply: Callable[[str], None]) -> None:
        apply(color)
        self.focus_editor()

    def _pick_swatch(
        self,
        color: str,
        state: dict[str, str],
        bar: _ColourBar | _SwatchButton,
        apply: Callable[[str], None],
    ) -> None:
        state["last"] = color
        bar.set_colour(color)  # the bar paints the live last-picked colour
        apply(color)
        self.focus_editor()

    def _clear_swatch(self, on_clear: Callable[[], None]) -> Callable[[], None]:
        def cleared() -> None:
            on_clear()
            self.focus_editor()

        return cleared

    def list_split(
        self,
        icon: str,
        title: str,
        face_cmd: Callable[[], Any],
        active: Callable[[CurrentFormat], bool],
        styles: Sequence[MenuItem],
    ) -> None:
        """Add a split list button.

        The face applies the default list and the caret opens the glyph and
        format picker.
        """
        wrap = QWidget(self.controls)
        outer = QHBoxLayout(wrap)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        main = self._make_button(wrap, icon=icon, label="", title=title)

        def run_face() -> None:
            self._dispatch(face_cmd())
            self.focus_editor()

        main.clicked.connect(lambda _checked=False: run_face())
        self.toggle_buttons.append(ToggleBinding(widget=main, active=active))
        outer.addWidget(main, 0, Qt.AlignmentFlag.AlignVCenter)
        caret_title = f"{title}: choose style"
        more = self._make_button(
            wrap, icon="", label=CARET_GLYPH, title=caret_title
        )
        more.setFixedWidth(14)
        more.clicked.connect(
            lambda _checked=False, b=more: self.open_pop(
                b,
                self.menu(
                    [
                        MenuItem(
                            label=item.label,
                            on_click=self._menu_dispatch(item.on_click),
                            current=False,
                        )
                        for item in styles
                    ]
                ),
            )
        )
        outer.addWidget(more)
        self._append(wrap)
        # registers the wrapping ``<div>`` - a non-button.
        self.register(wrap, title, title=title, run=lambda: main.click(), is_button=False)

    def _menu_dispatch(self, factory: Callable[[], Any]) -> Callable[[], None]:
        def run() -> None:
            self._dispatch(factory())
            self.focus_editor()

        return run

    def _dispatch(self, command: Any) -> None:
        self.app.runtime.dispatch(command)


    # ------------------------------------------------------------------
    # - dialog openers
    # ------------------------------------------------------------------

    def _dialog(self, handle: Any) -> Any:
        """Track an opened dialog so ``destroy()`` closes it."""
        if handle is not None:
            self._open_dialogs.append(handle)
        return handle

    def _note_unavailable(self, feature: str, what: str) -> None:
        self.unavailable.append((feature, what))

    def _set_char_style(self, patch: Mapping[str, Any]) -> None:
        runtime = self.app.runtime
        selection = runtime.selection
        if selection is not None and not selection.is_collapsed:
            self._dispatch(set_char_style(patch))
            return
        if selection is None:
            return
        pending: dict[str, Any] = (
            dict(runtime.pending_style) if runtime.pending_style else {}
        )
        pending.update(dict(patch))
        runtime.pending_style = pending
        # 's ``mirror.announce(...)`` has no Qt live region.
        self.app.notify_change()

    def open_font_dialog(self) -> None:
        fmt = current_format(self.app)
        self._font_dlg = self._dialog(
            show_font_dialog(
                FontDialogOptions(
                    initial=FontDialogInitial(
                        underline=fmt.underline,
                        underline_style=fmt.underline_style,
                        underline_color=fmt.underline_color,
                        caps=fmt.caps,
                        small_caps=fmt.small_caps,
                        double_strikethrough=fmt.double_strikethrough,
                        position_px=fmt.position_px,
                        width_scale_pct=fmt.width_scale_pct,
                        letter_spacing_px=fmt.letter_spacing_px,
                        kerning_min_px=fmt.kerning_min_px,
                        emphasis_mark=fmt.emphasis_mark,
                        outline=fmt.outline,
                        shadow=fmt.shadow,
                        emboss=fmt.emboss,
                        imprint=fmt.imprint,
                        fit_text_px=fmt.fit_text_px,
                    ),
                    on_apply=self._apply_font_patch,
                    theme=self.app.theme_name,
                )
            )
        )

    def _apply_font_patch(self, patch: Mapping[str, Any]) -> None:
        self._set_char_style(patch)
        self.focus_editor()

    def open_paragraph_dialog(self) -> None:
        ps = current_para_style(self.app)
        if ps is None:  # ``if (!ps) return``
            return
        if self._para_dlg is not None:  # a second trigger closes it
            self._para_dlg.close()
            self._para_dlg = None
        self._para_dlg = self._dialog(
            show_paragraph_dialog(
                ParagraphDialogInit(
                    borders=ps.borders,
                    shading=ps.shading,
                    contextual_spacing=bool(ps.contextual_spacing),
                    line_rule=ps.line_rule or "auto",
                    line_height=ps.line_height or 1.0,
                    line_height_px=ps.line_height_px or 16.0,
                    widow_control=(
                        ps.widow_control if ps.widow_control is not None else True
                    ),
                    text_alignment=ps.text_alignment or "baseline",
                    mirror_indents=bool(ps.mirror_indents),
                    suppress_line_numbers=bool(ps.suppress_line_numbers),
                    adjust_right_ind=bool(ps.adjust_right_ind),
                ),
                ParagraphDialogCallbacks(
                    apply=self._apply_para_patch,
                    open_tabs=self.app.open_tabs_dialog,
                ),
                theme=self.app.theme_name,
            )
        )

    def _apply_para_patch(self, patch: Mapping[str, Any]) -> None:
        self._dispatch(set_para_props(patch))
        self.focus_editor()

    def open_style_manager(
        self, sel: tuple[StyleKind, str] | None = None
    ) -> None:
        if self._style_mgr is not None:
            self._style_mgr.refresh()
            return
        self._style_mgr = self._dialog(
            show_style_manager(
                StyleManagerOptions(
                    editor=self.style_manager_editor(),
                    initial_selection=sel,
                    on_close=self._on_style_manager_close,
                    theme=self.app.theme_name,  # styleManager
                )
            )
        )

    def _on_style_manager_close(self) -> None:
        self._style_mgr = None

    def open_page_layout(self) -> None:
        if self._page_layout_dlg is not None:  # toggle: a second trigger closes
            self._page_layout_dlg.close()
            self._page_layout_dlg = None
            return
        self._page_layout_dlg = self._dialog(
            show_page_layout(
                PageLayoutOptions(
                    editor=self.page_layout_editor(),
                    on_close=self._on_page_layout_close,
                ),
                theme=self.app.theme_name,
            )
        )

    def _on_page_layout_close(self) -> None:
        self._page_layout_dlg = None

    def open_organize_pages(self) -> None:
        if self._organize_dlg is not None:
            self._organize_dlg.close()
            self._organize_dlg = None
            return
        self._organize_dlg = self._dialog(
            show_organize_pages(
                OrganizePagesOptions(
                    editor=self.organize_pages_editor(),
                    font_registry=None,  # F9 owns the per-instance registry
                    theme=self.app.config.theme,
                    on_close=self._on_organize_close,
                ),
                theme=self.app.theme_name,
            )
        )

    def _on_organize_close(self) -> None:
        self._organize_dlg = None

    def open_equation_editor(self, *, edit: EquationEdit | None = None) -> None:
        """Open the equation panel.

        ``edit=None`` is the Insert-tab flow (blank seed, Apply inserts). With
        ``edit``, the panel is SEEDED from the existing equation's MathML
        (``editing=True`` → title/button switch) and Apply routes to the
        undoable edit commands instead of an insert.
        """
        current = self._equation_dlg
        if current is not None:
            try:
                dialog = current.dialog
                if (
                    self._equation_edit == edit
                    and shiboken_valid(dialog)
                    and dialog.isVisible()
                ):
                    dialog.raise_()
                    dialog.activateWindow()
                    current.ta.setFocus()
                    return
            except RuntimeError:
                pass
            self._equation_dlg = None
            self._equation_edit = None
            try:
                current.close()
            except RuntimeError:
                pass
            if current in self._open_dialogs:
                self._open_dialogs.remove(current)

        if edit is None:
            options = EquationEditorOptions(
                on_apply=self._apply_equation,
            )
        else:
            options = EquationEditorOptions(
                on_apply=lambda eq: self._apply_equation_edit(edit, eq),
                initial_mathml=serialize_mathml(edit.equation),
                editing=True,
                initial_display=edit.equation.display,
            )
        self._equation_dlg = self._dialog(
            show_equation_editor(
                options,
                theme=self.app.theme_name,
            )
        )
        self._equation_edit = edit

    def _apply_equation(self, equation: Any) -> None:
        if getattr(equation, "display", False):
            self._dispatch(insert_equation(equation))
        else:
            self._dispatch(insert_inline_equation(equation))
        self.focus_editor()

    def _apply_equation_edit(self, edit: EquationEdit, equation: MathEquation) -> None:
        """Apply an EDITED equation (the edit-mode twin of ``_apply_equation``).

        Display: ``edit_equation_cmd`` on the block, normalized to
        ``display=True`` (a block equation stays a block). Inline:
        ``edit_inline_equation_cmd`` replaces the U+FFFC run at ``offset``,
        preserving its style (the command forces ``display=False``).
        """
        if edit.offset is None:
            self._dispatch(edit_equation_cmd(edit.block_id, replace(equation, display=True)))
        else:
            self._dispatch(edit_inline_equation_cmd(edit.block_id, edit.offset, equation))
        self.focus_editor()

    def open_symbol_picker(self) -> None:
        if self._symbol_picker is not None:
            self._symbol_picker.close()
            return
        self._symbol_picker = self._dialog(
            show_symbol_picker(
                SymbolPickerOptions(
                    on_pick=self._pick_symbol,
                    on_close=self._on_symbol_close,
                ),
                theme=self.app.theme_name,
            )
        )

    def _on_symbol_close(self) -> None:
        self._symbol_picker = None

    def _pick_symbol(self, font: str, char: str) -> None:
        self._dispatch(insert_symbol_cmd(font, char))
        self.focus_editor()

    def open_settings(self) -> None:
        current = self._settings_dlg
        if isinstance(current, SettingsWindowHandle) and current.window.isVisible():
            current.window.refresh_values()
            current.window.raise_()
            current.window.activateWindow()
            return
        self._settings_dlg = self._dialog(show_settings_window(self._settings_options()))

    def retranslate(self) -> None:
        """Rebuild an open Settings dialog in the new interface language."""
        handle = self._settings_dlg
        if not (
            isinstance(handle, SettingsWindowHandle) and handle.window.isVisible()
        ):
            return
        old_window = handle.window
        geometry = old_window.geometry()
        search_text = old_window.search_input.text()
        group_index = old_window._content.currentIndex()
        try:
            old_window.close_window()
        except Exception:  # noqa: BLE001 - closing must not block a language switch
            old_window.close()
        if handle in self._open_dialogs:
            self._open_dialogs.remove(handle)
        new_handle = self._dialog(show_settings_window(self._settings_options()))
        new_window = new_handle.window
        new_window.setGeometry(geometry)
        if search_text:
            new_window.search_input.setText(search_text)
        if 0 <= group_index < len(new_window._content_pages):
            new_window._select_group(group_index)
        new_window.raise_()
        new_window.activateWindow()
        self._settings_dlg = new_handle

    def create_backstage_options(self) -> QWidget:
        options = self._settings_options()
        return SettingsWindow(replace(options, on_close=self.app.close_start_screen), embedded=True)

    def _settings_options(self) -> SettingsWindowOptions:
        from solidwriting.ui.meshranium_connect import DiagnosticsPanel
        from solidwriting.ui.settings_fields import SettingsFields, TextPreference
        from solidwriting.ui.settings_support import (
            DEFAULT_PAGE_SIZE,
            SAVE_FORMAT_OPTIONS,
            UI_SCALE_DEFAULT,
            normalize_ui_scale,
            ui_scale_options,
        )

        cfg = self.app.config
        self._migrate_theme_preference()
        defaults: dict[str, str] = {
            "appearance.theme": "light",
            "appearance.chrome": "ribbon",
            "appearance.menubar": "auto",
            "general.startup": "start",
            "general.page-size": DEFAULT_PAGE_SIZE,
            "view.horizontal-ruler": "on",
            "view.vertical-ruler": "on",
            "view.gridlines": "off",
            "view.snap-to-grid": "off",
            "view.formatting-marks": "off",
            "view.ruler-unit": "cm",
            "view.smooth-scroll": "on",
            "sw-touch-sim": "off",
        }

        def preference_row(
            key: str,
            label: str,
            hint: str,
            options: tuple[tuple[str, str], ...],
            default: str,
            *,
            presentation: Literal["auto", "combo", "segmented"] = "auto",
            normalize: Callable[[str], str] | None = None,
        ) -> SettingsSegmentedRow:
            defaults[key] = default

            def read() -> str:
                value = self.app.setting_value(key, default)
                return normalize(value) if normalize is not None else value

            def write(value: str) -> None:
                self.app.set_editor_setting(
                    key, normalize(value) if normalize is not None else value
                )

            return SettingsSegmentedRow(
                id=key,
                label=label,
                hint=hint,
                options=options,
                get=read,
                set=write,
                presentation=presentation,
            )

        binary = (("on", tl("On")), ("off", tl("Off")))

        general_rows: list[SettingsSegmentedRow] = [
            preference_row(
                "sw-interface-language",
                tl("Interface language"),
                tl("Language of Ribbon tabs."),
                locale_options(),
                "en",
                presentation="combo",
            ),
        ]
        if THEME_UI_OFFERED and cfg.settings.enabled and cfg.settings.theme:
            # One Theme picker covers every workspace palette (the old separate
            # Light/Dark row and Theme style row were duplicates).
            general_rows.append(
                SettingsSegmentedRow(
                    id="appearance.theme",
                    label=tl("Theme"),
                    hint=tl("Colours for the whole app."),
                    options=THEME_OPTIONS,
                    get=lambda: (
                        "system"
                        if preference_store().get_item("sw-theme") == "system"
                        else normalize_theme_value(self.app.theme_name)
                    ),
                    set=self.set_theme_row_pref,
                )
            )
        general_rows.append(
            preference_row(
                "sw-dark-paper",
                tl("Dark page"),
                tl("Dark paper for uncolored pages."),
                binary,
                "off",
            )
        )
        general_rows.extend(self.general_setting_rows())
        current_scale = normalize_ui_scale(
            self.app.setting_value("sw-ui-scale", UI_SCALE_DEFAULT)
        )
        general_rows.append(
            preference_row(
                "sw-ui-scale",
                tl("Interface scale"),
                tl("Size of text and controls across the app. Steps run from 50% to 200%."),
                ui_scale_options(current_scale),
                UI_SCALE_DEFAULT,
                presentation="combo",
                normalize=normalize_ui_scale,
            )
        )
        general_rows.append(
            preference_row(
                "sw-screen-paper",
                tl("Screen paper color"),
                tl("Paper tint for uncolored pages."),
                (("#fff", tl("White")), ("#fff6dc", tl("Cream")), ("#eef4e7", tl("Sage"))),
                "#fff",
                presentation="combo",
            )
        )
        if cfg.settings.chrome:
            general_rows.append(
                SettingsSegmentedRow(
                    id="appearance.chrome",
                    label=tl("Toolbar"),
                    hint=tl("Full ribbon or a compact command bar."),
                    options=(("ribbon", tl("Ribbon")), ("minimal", tl("Minimal"))),
                    get=self.get_chrome_pref,
                    set=self.set_chrome_row_pref,
                )
            )
            general_rows.append(
                SettingsSegmentedRow(
                    id="appearance.menubar",
                    label=tl("Menu bar"),
                    hint=tl("Show the menu bar only on demand, or always."),
                    options=(("auto", tl("Auto")), ("always", tl("Always"))),
                    get=lambda: "always" if self.app.menubar_always_visible() else "auto",
                    set=lambda v: self.app.set_menubar_always_visible(v == "always"),
                )
            )
        general_rows.extend((
            preference_row(
                "sw-mini-toolbar-selection",
                tl("Mini Toolbar on selection"),
                tl("Show the floating format bar over selected text."),
                binary,
                "off",
            ),
            preference_row(
                "sw-recent-enabled",
                tl("Track recent documents"),
                tl("Keep recently opened files on Home."),
                binary,
                "on",
            ),
            preference_row(
                "sw-recent-count",
                tl("Recent documents limit"),
                tl("How many recent files to keep."),
                (("8", "8"), ("16", "16"), ("32", "32")),
                "16",
                presentation="combo",
            ),
        ))

        view_rows_by_id = {row.id: row for row in self.view_setting_rows()}
        display: list[SettingsSegmentedRow] = [
            view_rows_by_id["view.smooth-scroll"],
            preference_row(
                "sw-caret-blink",
                tl("Blinking cursor"),
                tl("Blink the insertion caret."),
                binary,
                "on",
            ),
            preference_row(
                "sw-animation-effects",
                tl("Animation effects"),
                tl("Animate panels, transitions, and editing feedback."),
                binary,
                "on",
            ),
            preference_row(
                "sw-smooth-caret",
                tl("Smooth cursor movement"),
                tl("Glide the caret between edits."),
                binary,
                "on",
            ),
            preference_row(
                "sw-smooth-zoom",
                tl("Smooth zoom"),
                tl("Animate zoom changes on the canvas."),
                binary,
                "on",
            ),
            preference_row(
                "sw-mobile-density",
                tl("Mobile density"),
                tl("Adjust control spacing and typography on mobile screens."),
                (
                    ("auto", tl("Auto")),
                    ("compact", tl("Compact")),
                    ("normal", tl("Normal")),
                ),
                "auto",
            ),
            SettingsSegmentedRow(
                id="sw-touch-sim",
                label=tl("Large touch controls"),
                hint=tl("Use touch-sized handles and hit targets."),
                options=binary,
                get=lambda: "on" if self.app.touch_simulation_enabled() else "off",
                set=lambda v: self.app.set_touch_simulation(v == "on"),
            ),
            preference_row(
                "sw-keytips-on-alt",
                tl("Keyboard shortcut badges (Alt)"),
                tl("Show Ribbon shortcut badges when you press Alt."),
                binary,
                "off",
            ),
            preference_row(
                "sw-smart-guides",
                tl("Smart alignment guides"),
                tl("Show guides and snap while dragging an object."),
                binary,
                "on",
            ),
            view_rows_by_id["view.horizontal-ruler"],
            view_rows_by_id["view.vertical-ruler"],
            view_rows_by_id["view.gridlines"],
            view_rows_by_id["view.snap-to-grid"],
            view_rows_by_id["view.formatting-marks"],
            view_rows_by_id["view.ruler-unit"],
            preference_row(
                "sw-status-count-mode",
                tl("Status bar count"),
                tl("Statistic shown in the footer."),
                (
                    ("summary", tl("Summary")),
                    ("words", tl("Words")),
                    ("chars_with_spaces", tl("Characters (with spaces)")),
                    ("chars_no_spaces", tl("Characters (no spaces)")),
                ),
                "summary",
            ),
            preference_row(
                "sw-scroll-speed",
                tl("Mouse wheel scroll speed"),
                tl("Distance covered by one wheel notch."),
                (("slow", tl("Slow")), ("normal", tl("Normal")), ("fast", tl("Fast"))),
                "normal",
            ),
            preference_row(
                "sw-print-backgrounds",
                tl("Print page backgrounds"),
                tl("Include page colors in print output."),
                binary,
                "on",
            ),
            preference_row(
                "sw-print-update-fields",
                tl("Update fields before printing"),
                tl("Refresh page references in the output."),
                binary,
                "off",
            ),
        ]

        proofing_rows = (
            preference_row(
                "sw-proof-language",
                tl("Proofing language"),
                tl("Dictionary used for spelling checks."),
                (
                    ("en_US", "English (US)"),
                    ("az_AZ", "Az\u0259rbaycanca"),
                    ("de_DE", "Deutsch"),
                    ("el_GR", "\u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03ac"),
                    ("es_ES", "Espa\u00f1ol"),
                    ("fr_FR", "Fran\u00e7ais"),
                    ("ja_JP", "\u65e5\u672c\u8a9e"),
                    ("ko_KR", "\ud55c\uad6d\uc5b4"),
                    ("pt_BR", "Portugu\u00eas (Brasil)"),
                    ("ru_RU", "\u0420\u0443\u0441\u0441\u043a\u0438\u0439"),
                    ("rw_RW", "Kinyarwanda"),
                    ("tr_TR", "T\u00fcrk\u00e7e"),
                    ("zh_CN", "\u4e2d\u6587"),
                ),
                "en_US",
                presentation="combo",
            ),
            preference_row(
                "sw-proof-spell",
                tl("Spelling as you type"),
                tl("Underline words missing from the dictionary."),
                binary,
                "off",
            ),
            preference_row(
                "sw-proof-grammar",
                tl("Grammar as you type"),
                tl("Underline repeated words in the current paragraph."),
                binary,
                "off",
            ),
            preference_row(
                "sw-autocorrect",
                tl("AutoCorrect"),
                tl("Fix smart punctuation and capitals while you type."),
                binary,
                "on",
            ),
            preference_row(
                "sw-proof-ignore-uppercase",
                tl("Ignore uppercase words"),
                tl("Skip abbreviations in capitals when checking spelling."),
                binary,
                "on",
            ),
        )

        save_rows = (
            preference_row(
                "sw-default-save-format",
                tl("Default save format"),
                tl("Format suggested in Save As."),
                tuple((value, tl(label)) for value, label in SAVE_FORMAT_OPTIONS),
                "docx",
                presentation="combo",
            ),
            preference_row(
                "sw-autosave",
                tl("AutoSave"),
                tl("Save changes to the current file after edits."),
                binary,
                "off",
            ),
            preference_row(
                "sw-autorecovery",
                tl("AutoRecovery drafts"),
                tl("Save a local recovery snapshot every minute after changes."),
                binary,
                "on",
            ),
            preference_row(
                "sw-save-backup",
                tl("Keep a backup copy"),
                tl("Keep the previous saved file next to the new one."),
                binary,
                "off",
            ),
            preference_row(
                "sw-remove-personal-info",
                tl("Remove author metadata on save"),
                tl("Leave out document creator and last-modified-by."),
                binary,
                "off",
            ),
            preference_row(
                "sw-remove-save-timestamps",
                tl("Remove timestamps on save"),
                tl("Leave out created, modified and printed times."),
                binary,
                "off",
            ),
        )

        groups: tuple[SettingsGroup, ...] = (
            SettingsGroup(title="General", rows=tuple(general_rows)),
            SettingsGroup(title="Display", rows=tuple(display)),
            SettingsGroup(title="Proofing", rows=proofing_rows),
            SettingsGroup(title="Save", rows=save_rows),
            SettingsGroup(
                title="Meshranium",
                rows=(
                    preference_row(
                        "sw-meshranium-confirm-files",
                        tl("Ask before opening incoming files"),
                        tl("Ask before opening documents or images sent over IPC."),
                        binary,
                        "on",
                    ),
                    preference_row(
                        "sw-meshranium-lan",
                        tl("Allow local network relay"),
                        tl("Accept messages from the Meshranium relay on your network. Off by default."),
                        binary,
                        "off",
                    ),
                ),
            ),
            SettingsGroup(
                title="CLI & MCP",
                rows=(
                    preference_row(
                        "sw-automation-enabled",
                        tl("Local script access"),
                        tl(
                            "Allow local scripts to ask the open window for basic document info "
                            "over a private local channel. Off by default."
                        ),
                        binary,
                        "off",
                    ),
                    preference_row(
                        "sw-mcp-enabled",
                        tl("AI assistant tools (MCP)"),
                        tl(
                            "Allow an AI assistant to run SolidWriting tools from a terminal or "
                            "MCP client. Off by default."
                        ),
                        binary,
                        "off",
                    ),
                ),
            ),
        )

        def panel_heading(text: str) -> QLabel:
            heading = QLabel(text)
            heading.setObjectName("sw-set-panel-ttl")
            heading.setWordWrap(True)
            heading_font = heading.font()
            heading_font.setWeight(QFont.Weight.DemiBold)
            heading.setFont(heading_font)
            heading.setPalette(
                palette_with(
                    self.app.theme_name,
                    {QPalette.ColorRole.WindowText: tokens_for(self.app.theme_name).ink_secondary},
                )
            )
            return heading

        def panel_hint(text: str) -> QLabel:
            hint = QLabel(text)
            hint.setObjectName("sw-set-panel-hint")
            hint.setWordWrap(True)
            hint.setPalette(
                palette_with(
                    self.app.theme_name,
                    {QPalette.ColorRole.WindowText: tokens_for(self.app.theme_name).ink_muted},
                )
            )
            return hint

        def cli_reference() -> QWidget:
            import json as _json

            from PySide6.QtCore import QTimer
            from PySide6.QtWidgets import (
                QApplication,
                QHeaderView,
                QPlainTextEdit,
                QPushButton,
                QTableWidget,
                QTableWidgetItem,
            )

            from solidwriting.integrations.live_ipc import LIVE_MCP_ENDPOINT
            from solidwriting.integrations.mcp_server import mcp_tool_catalog

            panel = QWidget()
            layout = QVBoxLayout(panel)
            layout.setContentsMargins(0, 2, 0, 0)
            layout.setSpacing(8)
            card = QFrame(panel)
            card.setObjectName("sw-set-card")
            card_lay = QVBoxLayout(card)
            card_lay.setContentsMargins(12, 8, 12, 10)
            card_lay.setSpacing(6)
            bridge = getattr(self.app, "_live_mcp_bridge", None)
            live_state = (
                tl("Running") if (bridge is not None and bridge.is_running()) else tl("Stopped")
            )
            label = QLabel(
                tl(
                    "Connect an AI assistant or a local script to SolidWriting. Both controls "
                    "above are off by default. Live tools such as live_status and live_read act "
                    "on the document open in this window."
                )
            )
            label.setObjectName("sw-cli-reference")
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setToolTip(
                f"{tl('Live endpoint')}: {LIVE_MCP_ENDPOINT} ({live_state})\n"
                f"{tl('CLI')}: python -m solidwriting.cli "
                "{convert|stats|inspect|control|mcp}"
            )
            card_lay.addWidget(label)

            card_lay.addWidget(panel_heading(tl("MCP client configuration")))
            card_lay.addWidget(
                panel_hint(
                    tl(
                        "Copy this block into your MCP client's server settings. "
                        "It starts the stdio tools in this installation."
                    )
                )
            )
            mcp_snippet = _json.dumps(
                {
                    "mcpServers": {
                        "solidwriting": {
                            "command": "python",
                            "args": ["-m", "solidwriting.cli", "mcp"],
                        }
                    }
                },
                indent=2,
            )
            snippet_box = QPlainTextEdit(mcp_snippet)
            snippet_box.setObjectName("sw-mcp-config-snippet")
            snippet_box.setReadOnly(True)
            mono = QFont("JetBrains Mono")
            mono.setStyleHint(QFont.StyleHint.Monospace)
            mono.setPixelSize(11)
            snippet_box.setFont(mono)
            snippet_box.setMinimumHeight(132)
            snippet_box.setMaximumHeight(160)
            card_lay.addWidget(snippet_box)

            prompt_guide = (
                "SolidWriting MCP Guide:\n"
                "1. Call live_status / live_read first to inspect the active document.\n"
                "2. Apply edits cleanly via live_insert_text, live_replace_text, "
                "live_format_selection, or live_apply_style.\n"
                "3. Use convert_document / inspect_document / extract_outline for batch files on disk."
            )
            btn_row = QHBoxLayout()
            btn_row.setContentsMargins(0, 0, 0, 0)
            btn_row.setSpacing(6)
            btn_row.setProperty("sw-keep-horizontal", True)
            copy_btn = QPushButton(tl("Copy MCP Config"))
            copy_btn.setObjectName("sw-mcp-copy-btn")
            copy_btn.setFixedHeight(28)
            copy_guide_btn = QPushButton(tl("Copy Prompt Guide"))
            copy_guide_btn.setObjectName("sw-mcp-guide-btn")
            copy_guide_btn.setFixedHeight(28)

            def _copy(btn: QPushButton, payload: str, base_lbl: str) -> None:
                if (cb := QApplication.clipboard()) is not None:
                    cb.setText(payload)
                btn.setText(tl("Copied!"))
                QTimer.singleShot(
                    1400, lambda: btn.setText(tl(base_lbl)) if shiboken_valid(btn) else None
                )

            copy_btn.clicked.connect(
                lambda _c=False: _copy(copy_btn, mcp_snippet, "Copy MCP Config")
            )
            copy_guide_btn.clicked.connect(
                lambda _c=False: _copy(copy_guide_btn, prompt_guide, "Copy Prompt Guide")
            )
            btn_row.addWidget(copy_btn)
            btn_row.addWidget(copy_guide_btn)
            btn_row.addStretch(1)
            card_lay.addLayout(btn_row)
            layout.addWidget(card)

            tools_card = QFrame(panel)
            tools_card.setObjectName("sw-set-card")
            tools_lay = QVBoxLayout(tools_card)
            tools_lay.setContentsMargins(12, 8, 12, 10)
            tools_lay.setSpacing(6)
            tools_lay.addWidget(panel_heading(tl("Included tools")))
            catalog = mcp_tool_catalog()
            tools_table = QTableWidget(len(catalog), 3, tools_card)
            tools_table.setObjectName("sw-mcp-tools-table")
            tools_table.setAlternatingRowColors(True)
            tools_table.verticalHeader().setVisible(False)
            tools_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            tools_table.setHorizontalHeaderLabels([tl("Tool"), tl("Scope"), tl("Description")])
            tools_table.setMinimumHeight(180)
            tools_table.setMaximumHeight(240)
            for idx, (tool_name, tool_desc) in enumerate(catalog):
                scope = tl("Live Window") if tool_name.startswith("live_") else tl("File / Batch")
                tools_table.setItem(idx, 0, QTableWidgetItem(tool_name))
                tools_table.setItem(idx, 1, QTableWidgetItem(scope))
                tools_table.setItem(idx, 2, QTableWidgetItem(tool_desc))
            tools_table.horizontalHeader().setSectionResizeMode(
                0, QHeaderView.ResizeMode.ResizeToContents
            )
            tools_table.horizontalHeader().setSectionResizeMode(
                1, QHeaderView.ResizeMode.ResizeToContents
            )
            tools_table.horizontalHeader().setSectionResizeMode(
                2, QHeaderView.ResizeMode.Stretch
            )
            tools_lay.addWidget(tools_table)
            layout.addWidget(tools_card)
            return panel

        def text_preferences(
            *specs: TextPreference,
            margins: tuple[int, int, int, int] | None = None,
        ) -> SettingsFields:
            return SettingsFields(
                specs,
                self.app.setting_value,
                self.app.set_editor_setting,
                margins=margins,
            )

        def author_details() -> QWidget:
            fields = text_preferences(
                TextPreference("sw-author-initials", tl("Author initials"), max_length=12),
                margins=(2, 8, 2, 8),
            )
            fields.setObjectName("sw-set-author-details")
            return fields

        def general_panel() -> QWidget:
            from solidwriting.ui.start_screen import clear_recent_documents

            panel = QWidget()
            layout = QVBoxLayout(panel)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            card = QFrame(panel)
            card.setObjectName("sw-set-card")
            card_lay = QVBoxLayout(card)
            card_lay.setContentsMargins(12, 8, 12, 8)
            card_lay.setSpacing(6)
            card_lay.addWidget(panel_heading(tl("Templates")))
            card_lay.addWidget(
                panel_hint(
                    tl(
                        "Personal .dotx and .ott templates in this folder appear on the "
                        "Start screen."
                    )
                )
            )
            card_lay.addWidget(
                text_preferences(
                    TextPreference(
                        "sw-templates-folder",
                        tl("Templates folder"),
                        directory=True,
                        folder_actions=True,
                    ),
                    margins=(0, 2, 0, 2),
                )
            )
            divider = QFrame()
            divider.setFrameShape(QFrame.Shape.HLine)
            divider.setFrameShadow(QFrame.Shadow.Sunken)
            divider.setObjectName("sw-set-divider")
            card_lay.addWidget(divider)
            recent_row = QHBoxLayout()
            recent_row.setContentsMargins(0, 2, 0, 2)
            recent_row.setSpacing(10)
            recent_row.setProperty("sw-keep-horizontal", True)
            recent_lbl = QLabel(tl("Recent documents"))
            recent_lbl.setMinimumWidth(0)
            clear_btn = QPushButton(tl("Clear"))
            clear_btn.setObjectName("sw-clear-recent-docs")
            clear_btn.setFixedHeight(28)

            def _clear_recents() -> None:
                clear_recent_documents()
                self.app.flash_status("Recent documents cleared.")

            clear_btn.clicked.connect(_clear_recents)
            recent_row.addWidget(recent_lbl)
            recent_row.addStretch(1)
            recent_row.addWidget(clear_btn)
            card_lay.addLayout(recent_row)
            layout.addWidget(card)
            return panel

        def proofing_panel() -> QWidget:
            panel = QWidget()
            layout = QVBoxLayout(panel)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            card = QFrame(panel)
            card.setObjectName("sw-set-card")
            card_lay = QVBoxLayout(card)
            card_lay.setContentsMargins(12, 8, 12, 8)
            card_lay.setSpacing(6)
            card_lay.addWidget(panel_heading(tl("Dictionary")))
            card_lay.addWidget(
                text_preferences(
                    TextPreference(
                        "sw-dictionaries-folder", tl("Dictionaries folder"), directory=True
                    ),
                    TextPreference(
                        "sw-dictionary-words",
                        tl("Custom dictionary words"),
                        multiline=True,
                    ),
                    margins=(0, 2, 0, 2),
                )
            )
            layout.addWidget(card)
            return panel

        def ecosystem_panel() -> QWidget:
            panel = QWidget()
            layout = QVBoxLayout(panel)
            layout.setContentsMargins(0, 0, 0, 0)
            summary_fields = text_preferences(
                TextPreference(
                    "sw-meshranium-summary-url", tl("Local summary service URL")
                )
            )
            layout.addWidget(
                DiagnosticsPanel(
                    self.app.meshranium_bridge(),
                    theme=self.app.theme_name,
                    extra_advanced=summary_fields,
                )
            )
            return panel

        return SettingsWindowOptions(
            groups=groups,
            theme=self.app.theme_name,
            anchor=self.app.window,
            author_name=(self.app.get_author_name, self.app.set_author_name),
            on_shortcuts=self.app.open_shortcuts_cheatsheet,
            defaults=defaults,
            panels={
                "General": general_panel,
                "Proofing": proofing_panel,
                "Meshranium": ecosystem_panel,
                "CLI & MCP": cli_reference,
            },
            leading_panels={"General": author_details},
        )

    def general_setting_rows(self) -> tuple[SettingsSegmentedRow, ...]:
        from solidwriting.ui.settings_support import (
            DEFAULT_PAGE_SIZE,
            DEFAULT_PAGE_SIZE_OPTIONS,
            page_size_setup_name,
        )
        from solidwriting.ui.start_screen import DEFAULT_PAGE_SIZE_KEY, STARTUP_PREF_KEY

        def read_page_size() -> str:
            raw = preference_store().get_item(DEFAULT_PAGE_SIZE_KEY)
            wanted = page_size_setup_name(raw)
            for value, label in DEFAULT_PAGE_SIZE_OPTIONS:
                if label == wanted:
                    return value
            return DEFAULT_PAGE_SIZE

        page_options = tuple(
            (value, tl(label)) for value, label in DEFAULT_PAGE_SIZE_OPTIONS
        )
        return (
            SettingsSegmentedRow(
                id="general.startup",
                label=tl("On startup"),
                hint=tl("Show templates and recent files when launched without a document."),
                options=(("start", tl("Start Screen")), ("blank", tl("Blank"))),
                get=lambda: (
                    "blank"
                    if preference_store().get_item(STARTUP_PREF_KEY) == "blank"
                    else "start"
                ),
                set=lambda v: preference_store().set_item(STARTUP_PREF_KEY, v),
            ),
            SettingsSegmentedRow(
                id="general.page-size",
                label=tl("Default page size"),
                hint=tl("Paper size used for new documents created from the Start Screen."),
                options=page_options,
                get=read_page_size,
                set=lambda v: preference_store().set_item(DEFAULT_PAGE_SIZE_KEY, v),
                presentation="combo",
            ),
        )

    def view_setting_rows(self) -> tuple[SettingsSegmentedRow, ...]:
        app = self.app
        layer = app.view.layer

        def row(
            row_id: str,
            label: str,
            hint: str,
            get: Callable[[], bool],
            apply: Callable[[bool], Any],
        ) -> SettingsSegmentedRow:
            def set_flag(value: str) -> None:
                apply(value == "on")
                write_pref(row_id, "on" if get() else "off")
                self.sync_view_toggles()

            return SettingsSegmentedRow(
                id=row_id,
                label=label,
                hint=hint,
                options=(("on", "On"), ("off", "Off")),
                get=lambda: "on" if get() else "off",
                set=set_flag,
            )

        return (
            row(
                "view.horizontal-ruler",
                "Horizontal ruler",
                "The measurements strip along the top of the page.",
                lambda: app.show_h_ruler,
                app.set_ruler_visible,
            ),
            row(
                "view.vertical-ruler",
                "Vertical ruler",
                "The measurements strip down the left of the page.",
                lambda: app.show_v_ruler,
                app.set_vruler_visible,
            ),
            row(
                "view.gridlines",
                "Gridlines",
                "A light mesh for aligning objects.",
                layer.get_show_grid,
                app.set_grid,
            ),
            row(
                "view.snap-to-grid",
                "Snap to grid",
                "Anchored objects snap to grid lines while dragging.",
                layer.get_snap_to_grid,
                app.set_snap_to_grid,
            ),
            row(
                "view.formatting-marks",
                "Formatting marks",
                "Spaces, tabs, paragraph ends and line breaks.",
                layer.get_show_formatting_marks,
                app.set_formatting_marks,
            ),
            SettingsSegmentedRow(
                id="view.ruler-unit",
                label=tl("Ruler units"),
                hint=tl("Measurement scale shown on horizontal and vertical rulers."),
                options=(("in", "in"), ("cm", "cm"), ("mm", "mm"), ("pt", "pt")),
                get=lambda: str(
                    preference_store().get_item("sw-ruler-unit")
                    if preference_store().get_item("sw-ruler-unit") in ("in", "cm", "mm", "pt")
                    else "cm"
                ),
                set=lambda v: app.set_ruler_unit(v),
            ),
            row(
                "view.smooth-scroll",
                tl("Smooth scrolling"),
                tl("Interpolate mouse-wheel scrolling for fluid page motion."),
                app.smooth_scroll_enabled,
                app.set_smooth_scroll,
            ),
        )

    def sync_view_toggles(self) -> None:
        app = self.app
        layer = app.view.layer

        def _sync_btn(btn: QAbstractButton | None, on: bool) -> None:
            if btn is None:
                return
            _class_with(btn, "active", on)
            if isinstance(btn, QCheckBox):
                btn.blockSignals(True)
                btn.setChecked(on)
                btn.blockSignals(False)

        _sync_btn(self._view_ruler_btn, app.show_h_ruler)
        _sync_btn(self._view_vruler_btn, app.show_v_ruler)
        _sync_btn(self._view_grid_btn, layer.get_show_grid())
        _sync_btn(self._view_snap_btn, layer.get_snap_to_grid())
        _sync_btn(getattr(self, "_view_nav_btn", None), not app.outline.isHidden())
        marks_on = layer.get_show_formatting_marks()
        for marks in self.marks_buttons:
            _sync_btn(marks, marks_on)
        in_read = bool(getattr(app, "_read_mode_active", False))
        in_focus = bool(getattr(app, "_focus_view", False))
        md_overlay = getattr(app, "_markdown_overlay", None)
        in_md = bool(md_overlay is not None and not md_overlay.isHidden())
        _sync_btn(self._view_print_layout_btn, not in_read and not in_focus and not in_md)
        _sync_btn(self._view_focus_btn, in_focus)
        layout_mode = layer.get_page_layout_mode()
        _sync_btn(self._view_one_page_btn, layout_mode == "single")
        _sync_btn(self._view_multi_page_btn, layout_mode == "multiple")

    def _migrate_theme_preference(self) -> str | None:
        """Read and normalise the saved theme, migrating legacy keys/aliases."""
        store = preference_store()
        raw = store.get_item("sw-theme")
        source_key = "sw-theme"
        if not raw:
            for legacy_key in ("appearance.palette", "sw-theme-style", "appearance.theme"):
                candidate = store.get_item(legacy_key)
                if candidate:
                    raw = candidate
                    source_key = legacy_key
                    break
        if not raw:
            return None
        canonical = normalize_theme_value(raw)
        if raw != canonical:
            store.set_item("sw-theme", canonical)
            if source_key != "sw-theme":
                store.set_item(source_key, canonical)
        elif source_key != "sw-theme":
            store.set_item("sw-theme", canonical)
        current = normalize_theme_value(self.app.theme_name)
        if current != canonical:
            setter = getattr(self.app, "set_theme", None)
            if callable(setter):
                setter(canonical)
        return canonical

    def set_theme_row_pref(self, value: str) -> None:
        from solidwriting.ui.native_theme import resolve_theme_name

        canonical = normalize_theme_value(value)
        theme = resolve_theme_name(canonical)
        preference_store().set_item("sw-theme", "system" if canonical == "system" else theme)
        handle = self._settings_dlg
        self.app.set_theme(theme)
        if isinstance(handle, SettingsWindowHandle):
            handle.window.apply_theme(theme)
        bs = getattr(self.app, "_backstage", None)
        if bs is not None:
            opt = getattr(bs, "_options_page", None)
            if opt is not None and hasattr(opt, "apply_theme"):
                opt.apply_theme(theme)

    def get_chrome_pref(self) -> Literal["ribbon", "minimal"]:
        return self._current_chrome

    def set_chrome_row_pref(self, preset: str) -> None:
        self.set_chrome_pref(cast(Literal["ribbon", "minimal"], preset))

    def _inspect_content_control_btn(self) -> None:
        self.inspect_content_control()

    def inspect_content_control(self, sdt_id: str | None = None) -> bool:
        doc = self.app.runtime.doc
        selection = self.app.runtime.selection
        resolved = (
            sdt_id
            if sdt_id is not None
            else (
                sdt_at_position(doc, selection.focus)
                if selection is not None and selection.focus is not None
                else None
            )
        )
        if resolved is None or not (doc.sdts and doc.sdts.get(resolved) is not None):
            self.app.emit_event(
                "notice",
                {"message": "Place the caret inside a content control first.", "kind": "info"},
            )
            return False
        data = _sdt_inspector_data(doc, resolved)
        if data is None:  # pragma: no cover - sdts was checked just above
            return False
        theme = self.app.theme_name
        button = self._sdt_props_btn
        if button is not None:
            _class_with(button, "active", True)

        def render_preview(host: QWidget) -> None:
            label = QLabel(data.text)
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            # The dialog design spelled the body ink per theme (#202124 light,
            # #e6e6e6 dark) with a transparent ground; the theme's own body text
            # role is exactly that pair, and the ground stays the host's.
            label.setPalette(
                palette_with(theme, {QPalette.ColorRole.WindowText: colors_for(theme).text})
            )
            layout = host.layout()
            if layout is not None:
                layout.addWidget(label)

        def on_save_props(updated: Any) -> bool:
            from solidwriting.editor.commands import update_sdt_props

            if bool(getattr(self.app, "readonly", False)) or self.app.runtime.mode != "edit":
                return False
            self._dispatch(update_sdt_props(resolved, updated))
            return True

        def on_close() -> None:
            if button is not None:
                _class_with(button, "active", False)

        self._sdt_inspector = self._dialog(
            show_sdt_inspector(
                data,
                SdtInspectorOptions(
                    render_preview=render_preview,
                    on_save_props=on_save_props,
                    on_close=on_close,
                ),
                theme=theme,
            )
        )
        return True

    def select_all(self) -> None:
        doc = self.app.runtime.doc
        if not doc.blocks:
            return
        # Select EVERY top-level block (images and shapes included), not just
        # paragraphs - otherwise a leading/trailing picture sits outside the
        # range and survives Select-All → Delete. Non-paragraph blocks carry no
        # text offsets, so they are anchored at offset 0.
        first, last = doc.blocks[0], doc.blocks[-1]
        start = DocPosition(block_id=first.id, offset=0)
        end_off = u16_len(text_of_runs(last.runs)) if last.kind == "paragraph" else 0
        end = DocPosition(block_id=last.id, offset=end_off)
        self.app.set_selection(DocSelection(anchor=start, focus=end))
        self.focus_editor()

    # ------------------------------------------------------------------
    # teardown
    # ------------------------------------------------------------------

    def sync_qat(self) -> None:
        if self._qat_autosave is not None:
            enabled = self.app.is_autosave_enabled()
            if self._qat_autosave.isChecked() != enabled:
                self._qat_autosave.blockSignals(True)
                self._qat_autosave.setChecked(enabled)
                self._qat_autosave.blockSignals(False)
        if self._qat_undo is not None:
            self._qat_undo.setEnabled(self.app.runtime.can_undo)
        if self._qat_redo is not None:
            self._qat_redo.setEnabled(self.app.runtime.can_redo)

    # ------------------------------------------------------------------
    # - the ``customize_ribbon`` API (solidwriting.ui.ribbon.RibbonApi)
    # ------------------------------------------------------------------

    def _warn(self, what: str, ident: str) -> None:
        return

    def tabs(self) -> tuple[str, ...]:
        return tuple(t for t in self.host.tabs() if t in self.tabs_by_id)

    def groups(self, tab_id: str) -> tuple[str, ...]:
        return tuple(g for g in self.group_order.get(tab_id, []) if g in self.groups_by_id)

    def items(self, group_id: str) -> tuple[str, ...]:
        return tuple(i for i in self.group_items.get(group_id, []) if i in self.items_by_id)

    @staticmethod
    def _layout_index_of(layout: QLayout, widget: QWidget) -> int:
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item is not None and item.widget() is widget:
                return i
        return -1

    def _drop_sync(self, target: QWidget) -> None:
        for i in reversed(range(len(self.toggle_buttons))):
            if self.toggle_buttons[i].widget is target:
                del self.toggle_buttons[i]
        for i in reversed(range(len(self.enable_buttons))):
            if self.enable_buttons[i].widget is target:
                del self.enable_buttons[i]

    def _build_custom_button(self, spec: RibbonButtonSpec) -> QToolButton:
        button = QToolButton()
        button.setAutoRaise(False)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setObjectName("rib-btn")
        if spec.icon is not None:
            icon, label, face = _split_face(spec.icon)
            if icon:
                set_control_icon(button, icon, 16)
            if label:
                button.setText(label)
            if face:
                _apply_face_style(button, face, self.app.theme_name)
            if not label:
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            else:
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        else:
            button.setText(spec.label or "")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        tooltip = spec.tooltip or ""
        button.setToolTip(tooltip)
        # - accessible name: tooltip, then label, then id.
        button.setAccessibleName(tooltip or spec.label or spec.id)
        button.clicked.connect(lambda _checked=False: self._run_custom(spec))
        if spec.active is not None:
            self.toggle_buttons.append(ToggleBinding(widget=button, active=spec.active))
        if spec.enabled is not None:
            self.enable_buttons.append(
                EnableBinding(
                    widget=button, enabled=spec.enabled, title=tooltip, hint=None
                )
            )
        return button

    def _run_custom(self, spec: RibbonButtonSpec) -> None:
        try:
            spec.on_click(self)
        except Exception as exc:  # noqa: BLE001
            self.customize_errors.append(exc)

    def add_tab(self, spec: RibbonTabSpec) -> None:
        if spec.id in self.tabs_by_id:
            return self._warn("tab (already exists)", spec.id)
        self.tab(spec.id, spec.label)
        self.move_tab(spec.id, _anchor_of(spec))

    def remove_tab(self, id: str) -> None:
        node = self.tabs_by_id.get(id)
        if node is None:
            return self._warn("tab", id)
        self.host.remove_tab(id)
        del self.tabs_by_id[id]

    def move_tab(self, id: str, pos: RibbonAnchor) -> None:
        node = self.tabs_by_id.get(id)
        if node is None:
            return self._warn("tab", id)
        current = [t for t in self.host.tabs() if t != id]
        before = anchor_before_id(current, pos)
        index = current.index(before) if before is not None else len(current)
        self.host.move_tab(id, index)

    def add_group(self, tab_id: str, spec: RibbonGroupSpec) -> None:
        tab_node = self.tabs_by_id.get(tab_id)
        if tab_node is None:
            return self._warn("tab", tab_id)
        if spec.id in self.groups_by_id:
            return self._warn("group (already exists)", spec.id)
        self.group(tab_node.panel, spec.label, group_id=spec.id)
        self.move_group(spec.id, _anchor_of(spec))

    def remove_group(self, id: str) -> None:
        node = self.groups_by_id.get(id)
        if node is None:
            return self._warn("group", id)
        for item_id in list(self.items(id)):
            item = self.items_by_id.pop(item_id, None)
            if item is not None:
                self._drop_sync(item.widget)
                item.widget.hide()
                item.widget.deleteLater()
        self.group_items.pop(id, None)
        node.group_el.hide()
        node.group_el.deleteLater()
        del self.groups_by_id[id]
        order = self.group_order.get(node.tab_id, [])
        if id in order:
            order.remove(id)

    def move_group(self, id: str, pos: RibbonAnchor) -> None:
        node = self.groups_by_id.get(id)
        if node is None:
            return self._warn("group", id)
        order = self.group_order.setdefault(node.tab_id, [])
        current = [g for g in order if g != id]
        before = anchor_before_id(current, pos)
        index = current.index(before) if before is not None else len(current)
        order[:] = [*current[:index], id, *current[index:]]
        parent = node.group_el.parentWidget()
        layout = parent.layout() if parent is not None else None
        if layout is not None:
            layout.removeWidget(node.group_el)
            ref_index = -1
            ref_node = self.groups_by_id.get(before) if before is not None else None
            if ref_node is not None:
                ref_index = self._layout_index_of(layout, ref_node.group_el)
            if ref_index < 0:
                _append_before_fill(layout, node.group_el)  # before the filler
            else:
                _insert_widget(layout, ref_index, node.group_el)

    def add_button(self, group_id: str, spec: RibbonButtonSpec) -> None:
        gnode = self.groups_by_id.get(group_id)
        if gnode is None:
            return self._warn("group", group_id)
        if spec.id in self.items_by_id:
            return self._warn("button (id already exists)", spec.id)
        button = self._build_custom_button(spec)
        button.setParent(gnode.container)
        self.items_by_id[spec.id] = RibbonItemNode(
            group_id=group_id,
            widget=button,
            run=lambda: self._run_custom(spec),
            title=spec.tooltip or spec.label or spec.id,
            is_button=True,
        )
        order = self.group_items.setdefault(group_id, [])
        before = anchor_before_id(order, _anchor_of(spec))
        self._place_item(button, gnode, before)
        index = order.index(before) if before in order else len(order)
        order.insert(index, spec.id)

    def _place_item(
        self, widget: QWidget, gnode: RibbonGroupNode, before: str | None
    ) -> None:
        ref_node = self.items_by_id.get(before) if before is not None else None
        ref = ref_node.widget if ref_node is not None else None
        parent = ref.parentWidget() if ref is not None else None
        layout = parent.layout() if parent is not None else None
        if layout is None:
            layout = gnode.container.layout()
            if layout is None:
                layout = self._hbox(gnode.container)
            layout.addWidget(widget)
            return
        if ref is None:
            layout.addWidget(widget)
            return
        index = self._layout_index_of(layout, ref)
        if index < 0:
            layout.addWidget(widget)
        else:
            _insert_widget(layout, index, widget)

    def remove_item(self, id: str) -> None:
        node = self.items_by_id.pop(id, None)
        if node is None:
            return self._warn("item", id)
        self._drop_sync(node.widget)
        node.widget.hide()
        node.widget.deleteLater()
        order = self.group_items.get(node.group_id, [])
        if id in order:
            order.remove(id)

    def move_item(self, id: str, pos: RibbonMoveTarget) -> None:
        node = self.items_by_id.get(id)
        if node is None:
            return self._warn("item", id)
        target_group = pos.to_group or node.group_id
        gnode = self.groups_by_id.get(target_group)
        if gnode is None:
            return self._warn("group", target_group)
        order = self.group_items.setdefault(target_group, [])
        current = [i for i in order if i != id]
        before = anchor_before_id(current, pos)
        index = current.index(before) if before is not None else len(current)
        self._place_item(node.widget, gnode, before)
        order[:] = [*current[:index], id, *current[index:]]
        if target_group != node.group_id:
            old = self.group_items.get(node.group_id)
            if old is not None and id in old:
                old.remove(id)
        node.group_id = target_group

    def run_customize(self, spec: CustomizeRibbon) -> None:
        try:
            spec(self)
        except Exception as exc:  # noqa: BLE001
            self.customize_errors.append(exc)

    # ------------------------------------------------------------------
    # - File tab
    # ------------------------------------------------------------------

    def _mark_unavailable(
        self, button: QAbstractButton, feature: str, what: str
    ) -> QAbstractButton:
        button.setEnabled(False)
        tip = f"{button.toolTip()} - NOT AVAILABLE ({feature}): {what}"
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        return button


    def destroy(self) -> None:
        """Close every surface this controller opened.

        Registered through ``app.register_cleanup`` by :func:`build_ribbon`, so
        ``EditorApp.destroy()`` never leaks a popover, colour dialog or dialog
        shell (``tests/test_main_window_shell.py`` asserts the surface stack is
        empty after teardown).
        """
        if self._destroyed:
            return
        self._destroyed = True
        self.close_pop()
        if self._color_dialog is not None:
            self._color_dialog.reject()
            self._color_dialog = None
        for handle in list(self._open_dialogs):
            try:
                handle.close()
            except Exception:  # noqa: BLE001 - a shell may already be gone
                pass
        self._open_dialogs.clear()
        for slot in (
            "_font_dlg",
            "_para_dlg",
            "_style_mgr",
            "_page_layout_dlg",
            "_organize_dlg",
            "_symbol_picker",
            "_sdt_inspector",
            "_settings_dlg",
            "_equation_dlg",
        ):
            setattr(self, slot, None)
        self._equation_edit = None
        if self._palette_handle is not None:
            handle, self._palette_handle = self._palette_handle, None
            try:
                handle.close()
            except Exception:  # noqa: BLE001 - a palette may already be gone
                pass
        if self._minibar_style is not None and self._style_fill_filter is not None:
            self._minibar_style.removeEventFilter(self._style_fill_filter)
        if self._palette_shortcut is not None:
            self._palette_shortcut.setEnabled(False)
        if self._collapse_shortcut is not None:
            self._collapse_shortcut.setEnabled(False)


    # ------------------------------------------------------------------
    # - the chrome preset (ribbon | minimal)
    # ------------------------------------------------------------------

    def _set_chrome(self, preset: Literal["ribbon", "minimal"]) -> None:
        """
        Pure show/hide: nothing is rebuilt, so switching presets at runtime
        keeps caret, undo history, panels, scroll and zoom untouched.
        """
        minimal = preset == "minimal"
        host = self.app.toolbar
        _class_with(host, "sw-chrome-minimal", minimal)  
        host.set_chrome_minimal(minimal)  # - bodies + tab strip
        if self._collapse_btn is not None:
            self._collapse_btn.setVisible(not minimal)  
        if self._minibar is not None:
            self._minibar.setVisible(minimal)
        if self._ribbon_palette_button is not None:
            self._ribbon_palette_button.setVisible(not minimal)
        if minimal:
            self.refresh_minimal()  # (before the reflow below)
        self._current_chrome = preset  
        self.app.apply_responsive(float(self.app.window.width()))  
        if minimal and self._overflow_btn is not None:
            # - the strip has no width in minimal, so the reflow above
            # already hides it; keep it explicit for the pre-layout case.
            self._overflow_btn.setVisible(False)

    def apply_chrome(self, preset: Literal["ribbon", "minimal"]) -> None:
        self._set_chrome(preset)

    def set_chrome_pref(self, preset: Literal["ribbon", "minimal"]) -> None:
        """Persists only when the Settings > Chrome pane exists."""
        if preset == self._current_chrome:
            return
        self._set_chrome(preset)
        if self.app.config.settings.enabled and self.app.config.settings.chrome:
            write_pref(CHROME_PREF_KEY, preset)
        self.focus_editor()  

    @property
    def chrome(self) -> Literal["ribbon", "minimal"]:
        return self._current_chrome

    # ------------------------------------------------------------------
    # - sync_toolbar / sync_zoom
    # ------------------------------------------------------------------

    def sync_toolbar(self) -> None:
        sheet = self.app.document.stylesheet or None  
        if sheet is not self._last_sheet:  # - a.docx import swaps it
            self._last_sheet = sheet
            self._rebuild_style_gallery()
            self._last_sync_key = None
            if self._style_mgr is not None:
                self._style_mgr.refresh()
        elif self._hide_unused_styles:  # - keep the filter live
            signature = ",".join(sorted(self._used_style_ids()))
            if signature != self._last_used_sig:
                self._last_used_sig = signature
                self._rebuild_style_gallery()
                self._last_sync_key = None

        fmt = current_format(self.app)
        sel = self.app.runtime.selection
        sel_key = (
            (
                sel.anchor.block_id,
                sel.anchor.offset,
                sel.focus.block_id,
                sel.focus.offset,
            )
            if sel is not None
            else None
        )
        font_edit = self._font_select.lineEdit() if self._font_select is not None else None
        size_edit = (
            self._size_input.lineEdit()
            if isinstance(self._size_input, QComboBox) and self._size_input.isEditable()
            else None
        )
        sync_key = (
            fmt,
            sel_key,
            id(self.app.runtime.doc),
            self.app.selected_object_id(),
            self.app.runtime.can_undo,
            self.app.runtime.can_redo,
            self.app.readonly,
            self.app.band_story(),
            len(self.toggle_buttons),
            len(self.enable_buttons),
            font_edit.hasFocus() if font_edit is not None else False,
            font_edit.text() if font_edit is not None else None,
            size_edit.hasFocus() if size_edit is not None else False,
            size_edit.text() if size_edit is not None else None,
        )
        if sync_key == self._last_sync_key:
            return
        self._last_sync_key = sync_key
        if fmt.style_id:  
            if fmt.style_id not in self._style_cards:
                self._add_style_card(fmt.style_id, fmt.style_id)
            for style_id, card in self._style_cards.items():
                _class_with(card, "active", style_id == fmt.style_id)
        if fmt.font_family and self._font_select is not None:  
            family = fmt.font_family.lower()
            index = -1
            if hasattr(self._font_select, "find_font_index"):
                index = self._font_select.find_font_index(fmt.font_family)
            if index < 0:
                for entry in _toolbar_fonts(self.app):
                    if entry.value.lower() == family:
                        index = self._font_select.findData(entry.value)
                        break
            if 0 <= index:
                if index != self._font_select.currentIndex():
                    self._font_select.blockSignals(True)
                    self._font_select.setCurrentIndex(index)
                    self._font_select.blockSignals(False)
                edit = self._font_select.lineEdit()
                if edit is not None and not edit.hasFocus():
                    want = self._font_select.itemText(index)
                    if edit.text() != want:
                        edit.setText(want)
                    edit.setCursorPosition(0)
            else:
                # A family outside the bundled list: seed the EDITABLE
                # field so the box always shows what the caret is set to.
                edit = self._font_select.lineEdit()
                if (
                    edit is not None
                    and not edit.hasFocus()  # leave the field alone while it has focus
                    and edit.text() != fmt.font_family
                ):
                    edit.setText(fmt.font_family)
                    edit.setCursorPosition(0)
        if (
            fmt.font_size_px is not None
            and isinstance(self._size_input, QComboBox)
            and self._size_input.isEditable()
        ):
            # - ``activeElement``: never overwrite a size the user is
            # still typing into (the line edit owns the focus in Qt).
            line = self._size_input.lineEdit()
            if line is None or not line.hasFocus():
                pt_val = round(px_to_pt(fmt.font_size_px), 1)
                self._size_input.setEditText(f"{pt_val:g}")
        self._cur_line_height = fmt.line_height  # - read by the menu
        for binding in self.toggle_buttons:  # - pressed state
            _class_with(binding.widget, "active", binding.active(fmt))
        for gate in self.enable_buttons:  # - context gating
            on = gate.enabled(fmt)
            gate.widget.setEnabled(on)
            title = (
                gate.title if on or gate.hint is None else f"{gate.title} ({gate.hint})"
            )
            gate.widget.setToolTip(title)
            gate.widget.setAccessibleName(title)
        self.sync_qat()
        self.sync_layout_paragraph_controls()
        if hasattr(self, "sync_object_size_controls"):
            self.sync_object_size_controls()
        ctx_changed = False
        for contextual in self.contextual_tabs:  
            show = contextual.pred(fmt)
            if contextual.button.isVisible() != show:
                ctx_changed = True
            contextual.button.setVisible(show)
            if not show and contextual.button.property("active") is True:
                self.host.show_tab("home", user_initiated=False)
        if ctx_changed:
            self.refresh_overflow()

    def sync_zoom(self, zoom: float) -> None:
        sel = self._zoom_sel
        if sel is None:
            return
        pct = f"{_pct(zoom)}%"  
        preset_value: Any = None
        for index in range(sel.count()):
            if sel.itemText(index) == pct:
                preset_value = sel.itemData(index)
                break
        # Signals must be masked across the removals too: dropping the CURRENT
        # <option> makes QComboBox re-resolve currentIndex and emit
        # snaps the zoom back to a preset. Removing an option is programmatic
        # mask is the intended behavior.
        sel.blockSignals(True)
        for custom in list(self._zoom_custom):  # - drop the custom data flag
            index = sel.findData(custom)
            if index >= 0:
                sel.removeItem(index)
        self._zoom_custom.clear()
        if preset_value is not None:
            sel.setCurrentIndex(sel.findData(preset_value))  # may be -1
        else:
            data = text_value(zoom)  # The option value is the zoom as text.
            sel.addItem(pct, data)
            self._zoom_custom.add(data)
            sel.setCurrentIndex(sel.count() - 1)
        sel.blockSignals(False)

    # ------------------------------------------------------------------
    # the three dialog editors
    # the three dialog editors
    # ------------------------------------------------------------------

    def style_manager_editor(self) -> StyleManagerEditor:
        if self._style_mgr_editor is None:
            self._style_mgr_editor = _StyleManagerHost(self)
        return self._style_mgr_editor

    def page_layout_editor(self) -> PageLayoutEditor:
        if self._page_layout_editor is None:
            self._page_layout_editor = _PageLayoutHost(self)
        return self._page_layout_editor

    def organize_pages_editor(self) -> OrganizePagesEditor:
        if self._organize_editor is None:
            self._organize_editor = _OrganizePagesHost(self)
        return self._organize_editor

    # ------------------------------------------------------------------
    # - the build itself
    # ------------------------------------------------------------------

    def build(self, customize_ribbon: CustomizeRibbon | None = None) -> None:
        """``show_tab("home")`` -> the embedder's collapsed choice -> Ctrl+K ->
        minibar + chrome -> ``sync_toolbar()``."""
        if self._built:
            return
        self._built = True
        self.customize = customize_ribbon
        self.build_file_tab(self.tab("file", "File", "file"))  
        home = self.tab("home", "Home")  
        self.build_home_tab(home)
        insert = self.tab("insert", "Insert")
        self.build_insert_tab(insert)
        self.build_header_footer_group(insert)
        self.build_draw_tab(self.tab("draw", "Draw"))
        self.build_design_tab(self.tab("design", "Design"))
        layout = self.tab("layout", "Layout")
        self.build_layout_tab(layout)
        self.build_references_tab(self.tab("references", "References"))
        self.build_review_tab(self.tab("review", "Review"))
        view = self.tab("view", "View")
        self.build_view_tab(view)
        if self.app.config.develop:
            self.build_developer_tab(self.tab("developer", "Developer"))
        self.build_help_tab(self.tab("help", "Help"))
        # Contextual tabs live together on the right end of the ribbon after Help,
        # with Shape Tools immediately to the left of Chart Design / Diagram Design.
        table_design = self.tab("table-design", "Table Design", None, lambda f: f.in_table)
        self.build_table_design_tab(table_design)
        table = self.tab("table", "Table Layout", None, lambda f: f.in_table)
        self.build_table_tab(table)
        equation = self.tab("equation", "Equation Tools", None, lambda f: f.in_equation)
        self.build_equation_tab(equation)
        self.tab("picture", "Picture Tools", contextual=lambda f: f.image_selected)
        self.tab(
            "shape",
            "Shape Tools",
            contextual=lambda f: (
                f.shape_selected or f.multiple_shapes_selected or f.group_selected
            ),
        )
        self._build_picture_tab()
        self._build_shape_tab()
        chart_design = self.tab("chart-design", "Chart Design", None, lambda f: f.in_chart)
        self.build_chart_tab(chart_design)
        diagram_design = self.tab(
            "diagram-design", "Diagram Design", None, lambda f: f.in_diagram
        )
        self.build_diagram_tab(diagram_design)
        self.build_overflow()  
        self.build_qat()  
        self.build_view_zoom(view)  
        self.build_collapse()  
        if self.customize is not None:  # - ``runtime.customize_ribbon``
            try:
                self.customize(self)
            except Exception as error:  # noqa: BLE001
                self.customize_errors.append(error)
        self.refresh_overflow()  # - the first measurement
        self.show_tab("home")  
        if self.app.ribbon_collapsed_pref:  
            self.set_collapsed(True)
        self.build_palette_shortcut()  
        self.build_minibar()  
        pane_on = self.app.config.settings.enabled and self.app.config.settings.chrome
        persisted = read_pref(CHROME_PREF_KEY, ("ribbon", "minimal")) if pane_on else None
        preset = persisted if persisted in ("ribbon", "minimal") else self.app.config.chrome
        self.apply_chrome(cast(Literal["ribbon", "minimal"], preset))  
        self._last_sheet = self.app.document.stylesheet or None  
        self.sync_toolbar()  


def _preview_text(content: ChildContent) -> str:
    if content.kind == "styleSample":
        return content.sample_text or "AaBbCc"
    if content.kind == "blocks":
        joined = " ".join(text_of_runs(p.runs).strip() for p in content.blocks)
        return joined.strip() or "AaBbCc"
    if content.kind == "listSample" and content.list_def is not None:
        return content.list_def.id or "AaBbCc"
    if content.kind == "tableSample":
        return f"{content.rows or 0} \u00d7 {content.cols or 0}"
    return "AaBbCc"


def _content_spec(
    content: ChildContent, opts: ChildRenderOptions, sheet: Stylesheet
) -> SampleSpec:
    if content.kind == "styleSample":
        char, line_height = style_sample_char(sheet, content.style_id or "")
    elif content.kind == "blocks" and content.blocks and content.blocks[0].runs:
        block = content.blocks[0]
        run = block.runs[0].style
        char = {f.name: getattr(run, f.name) for f in fields(CharStyle)}
        line_height = float(block.style.line_height or 1.5)
    else:
        char, line_height = style_sample_char(sheet, sheet.default_style_id)
    return sample_spec(
        char,
        text=_preview_text(content),
        line_height=line_height,
        fit=opts.fit,
        box_w=opts.width_px,
        box_h=opts.max_height_px,
    )


class _ColourChip(QPushButton):
    """A swatch whose fill is a document colour the palette cannot hold.

    The colour is per-instance data, not a theme role, so the chip paints it.
    """

    _EDGE = QColor("#c8c6c4")

    def __init__(self, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fill = QColor(color)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), self._fill)
        painter.setPen(QPen(self._EDGE, 1.0))
        painter.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))


class _ColourBar(QWidget):
    """The strip under a split colour button, painted at the last-picked colour."""

    def __init__(self, color: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fill = QColor(color)

    def set_colour(self, color: str) -> None:
        self._fill = QColor(color)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 1.0, 1.0)
        painter.fillPath(path, self._fill)


class _TextChildPreview:
    """``editor.createChild()`` as a plain ``QLabel``.
``solidwriting.ui.child_document`` does not exist in this editor, so the Style
    manager's preview column gets a label carrying the sample text instead of
    a live document-styled render.
    What the label cannot do on its own is TYPE itself -  hands it
    :func:`_content_spec`'s fitted :class:`SampleSpec`, so a swatch shows the
    style's real family/size/weight/colour instead of the rail's default font."""

    def __init__(self, stylesheet: Callable[[], Stylesheet] | None = None) -> None:
        self._label: QLabel | None = None
        self._stylesheet = stylesheet

    def render(
        self, host: QWidget, content: ChildContent, opts: ChildRenderOptions
    ) -> None:
        """Idempotent: retire any previous label first, skipping one whose C++
        object is already deleted, and render nothing into a dead host."""
        self.destroy()
        if not shiboken_valid(host):
            return
        label = QLabel(_preview_text(content), host)
        label.setObjectName("sw-child-text")
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        label.setWordWrap(True)
        if opts.width_px is not None:
            label.setFixedWidth(opts.width_px)
        if opts.max_height_px is not None:
            label.setMaximumHeight(opts.max_height_px)
        sheet = self._stylesheet() if self._stylesheet is not None else default_stylesheet()
        # Inked by the document stylesheet: family/size/weight/italic/colour
        # come straight from the resolved style's own font; the palette carries
        # the colour, so no sheet is involved on this side.
        spec = _content_spec(content, opts, sheet)
        label.setFont(spec.font())
        palette = label.palette()
        ink = QColor(spec.colour)
        for grp in (
            QPalette.ColorGroup.Active,
            QPalette.ColorGroup.Inactive,
            QPalette.ColorGroup.Disabled,
        ):
            for role in (
                QPalette.ColorRole.WindowText,
                QPalette.ColorRole.Text,
                QPalette.ColorRole.ButtonText,
            ):
                palette.setColor(grp, role, ink)
        label.setPalette(palette)
        host_layout = host.layout()
        if host_layout is not None:
            host_layout.addWidget(label)
        elif opts.padding is not None:
            pad = int(opts.padding)
            label.setGeometry(
                pad, pad, max(1, host.width() - 2 * pad), max(1, host.height() - 2 * pad)
            )
        label.show()
        self._label = label

    def destroy(self) -> None:
        """Destroy the popover label.

        The reference is dropped first so the call is idempotent even when it
        raises. A label whose C++ side is already gone is skipped, never
        deleted twice.
        """
        label, self._label = self._label, None
        if label is None or not shiboken_valid(label):
            return
        try:
            label.deleteLater()
        except RuntimeError:  # pragma: no cover - raced deletion
            pass


class _StyleManagerHost:
    """
    ``showStyleManager`` (``solidwriting.ui.style_manager.StyleManagerEditor``)."""

    def __init__(self, controller: RibbonController) -> None:
        self._ctl = controller

    def get_document(self) -> Document:
        return self._ctl.app.document

    def dispatch(self, cmd: Command) -> None:
        self._ctl._dispatch(cmd)

    def create_child(self) -> ChildPreview:
        return _TextChildPreview(self._ctl._sheet)  

    def focus(self) -> None:
        self._ctl.focus_editor()


class _PageLayoutHost:
    """
    (``solidwriting.ui.page_layout.PageLayoutEditor``)."""

    def __init__(self, controller: RibbonController) -> None:
        self._ctl = controller

    def get_document(self) -> Document:
        return self._ctl.app.document

    def get_selection(self) -> DocSelection | None:
        return self._ctl.app.runtime.selection

    def dispatch(self, cmd: Command) -> None:
        self._ctl._dispatch(cmd)

    def focus(self) -> None:
        self._ctl.focus_editor()


class _OrganizePagesHost:
    """
    (``solidwriting.ui.organize_pages.OrganizePagesEditor``)."""

    def __init__(self, controller: RibbonController) -> None:
        self._ctl = controller

    def get_document(self) -> Document:
        return self._ctl.app.document

    def get_layout_tree(self) -> Any:
        return self._ctl.app.tree

    def dispatch(self, cmd: Command) -> None:
        self._ctl._dispatch(cmd)

    def reveal_block(self, block_id: str) -> None:
        self._ctl.app.reveal_block(block_id)


def build_ribbon(
    app: EditorApp, customize_ribbon: CustomizeRibbon | None = None
) -> RibbonController:
    controller = RibbonController(app)
    app.register_cleanup(controller.destroy)
    controller.build(customize_ribbon)
    return controller
