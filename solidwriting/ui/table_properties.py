# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML's dialog of the same name, scoped to the cell selection. Pure presentation: the host
captures the target range and supplies the twelve apply callbacks; every edit is applied
LIVE, so there is no OK/commit step - only ``Done``, which commits a spec/fill the user
tweaked without picking a preset."""
from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Final, Literal

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import BorderEdgeFlags
from solidwriting.model.document import CellBorder, CellMargin, RowHeight, TablePreferredWidth
from solidwriting.ui.dialog_shell import (
    ColorButton,
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
)
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    theme_pick,
)
from solidwriting.ui.paragraph_dialog import (  # MERGE DECISION 1
    STYLES,
    _BorderFrame,
    border_line_style,
    to_hex_color,
)
from solidwriting.ui.ui_tokens import (
    accent_button_hover_palette,
    accent_button_palette,
    tokens_for,
)

__all__ = [
    "ALL_FLAGS",
    "INSIDE_FLAGS",
    "OUTSIDE_FLAGS",
    "STYLES",
    "BorderStyleName",
    "CellTextDir",
    "CellVAlign",
    "RowFlag",
    "TableAlign",
    "TablePropertiesCallbacks",
    "TablePropertiesHandle",
    "TablePropertiesInit",
    "border_line_style",
    "show_table_properties",
    "to_hex_color",
]

BorderStyleName = Literal["single", "double", "dashed", "dotted"]

CellVAlign = Literal["top", "center", "bottom"]

CellTextDir = Literal["lrTb", "tbRl", "btLr"]

TableAlign = Literal["left", "center", "right"]

RowFlag = Literal["cantSplit", "repeatHeader"]

ALL_FLAGS: Final[BorderEdgeFlags] = BorderEdgeFlags(
    top=True, right=True, bottom=True, left=True, inside_h=True, inside_v=True
)

OUTSIDE_FLAGS: Final[BorderEdgeFlags] = BorderEdgeFlags(
    top=True, right=True, bottom=True, left=True
)

INSIDE_FLAGS: Final[BorderEdgeFlags] = BorderEdgeFlags(inside_h=True, inside_v=True)

#: The hint's negative top margin (4 px up, 2 px down).
_HINT: Final = "hint"

_MARGIN_BOTTOM: Final[dict[str, int]] = {"title": 8, "hint": 2, "caption": 4, "row": 0, "spec": 10}
_MARGIN_TOP: Final[dict[str, int]] = {_HINT: -4}

#: The head ground and title ink, per theme.
_HEAD_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}
_TITLE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The badge ground/ink, per theme (the light pair is the accent pair).
_BADGE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_subtle for theme in THEME_NAMES
}
_BADGE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}

#: The section-title ink, per theme.
_SECTION_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: The hint ink (one value in both themes).
_HINT_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: Caption and row-label ink, per theme.
_ROW_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}

#: The panel body text (the modal ``color``), per theme.
_BODY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The field ground/ink/border, per theme.
_FIELD_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_FIELD_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_FIELD_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: The preview-wrap ground and its dashed hairline, per theme.
_PREVIEW_WRAP_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}
_PREVIEW_WRAP_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}

#: The button ground/ink/border and hover ground, per theme.
_BUTTON_FILL: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button for theme in THEME_NAMES
}
_BUTTON_TEXT: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button_text for theme in THEME_NAMES
}
_BUTTON_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_BUTTON_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}

#: The ``.active`` toggle ground/border/ink, per theme.
_ACTIVE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_ACTIVE_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).focus_ring for theme in THEME_NAMES
}
_ACTIVE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}

#: The primary ground/ink and its hover ground, per theme.
_PRIMARY_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_PRIMARY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}
_PRIMARY_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_hover_fill for theme in THEME_NAMES
}

#: The dialog design's font ladder, in pixels (the panel is 13px).
_PANEL_FONT_PX = 13
_SECTION_FONT_PX = 11
_CAPTION_FONT_PX = 11
_HINT_FONT_PX = 11
_BADGE_FONT_PX = 11
_BTN_FONT_PX = 13


@dataclass(frozen=True, slots=True, kw_only=True)
class TablePropertiesInit:
    """Values that seed the table properties dialog.

    ``table_width`` is the preferred-width record.
    """

    color: str
    width_px: float
    style: BorderStyleName
    shading: str | None
    range_label: str
    multi_cell: bool
    table_width: TablePreferredWidth | None
    table_align: TableAlign
    v_align: CellVAlign
    text_dir: CellTextDir
    row_height: RowHeight | None
    cant_split: bool
    repeat_header: bool
    table_indent_px: float
    has_table_default_borders: bool
    table_default_shading: str | None
    table_default_cell_margin: CellMargin | None


@dataclass(frozen=True, slots=True, kw_only=True)
class TablePropertiesCallbacks:

    apply_borders: Callable[[CellBorder | None, BorderEdgeFlags], None]
    apply_shading: Callable[[str | None], None]
    apply_table_width: Callable[[TablePreferredWidth | None], None]
    apply_table_align: Callable[[TableAlign], None]
    apply_v_align: Callable[[CellVAlign], None]
    apply_text_dir: Callable[[CellTextDir], None]
    apply_row_height: Callable[[RowHeight | None], None]
    apply_row_flag: Callable[[RowFlag, bool], None]
    apply_table_indent: Callable[[float], None]
    apply_table_default_borders: Callable[[CellBorder | None], None]
    apply_table_default_shading: Callable[[str | None], None]
    apply_table_default_cell_margin: Callable[[CellMargin | None], None]


@dataclass(frozen=True, slots=True, kw_only=True)
class TablePropertiesHandle:

    shell: DialogShell
    badge: QLabel
    hint: QLabel
    #: The six sections in append order.
    sections: tuple[QWidget, ...]
    # ---- Borders ------------------------------------------------------------
    color_btn: ColorButton
    width_in: QLineEdit
    style_sel: QComboBox
    preview_wrap: QFrame
    preview_box: QFrame
    preset_btns: dict[str, QPushButton]
    edge_btns: dict[str, QPushButton]
    # ---- Shading ------------------------------------------------------------
    fill_btn: ColorButton
    apply_fill: QPushButton
    no_fill: QPushButton
    # ---- Table size ---------------------------------------------------------
    width_val_in: QLineEdit
    unit_sel: QComboBox
    align_btns: dict[TableAlign, QPushButton]
    # ---- Cell ---------------------------------------------------------------
    v_align_btns: dict[CellVAlign, QPushButton]
    dir_sel: QComboBox
    # ---- Row ----------------------------------------------------------------
    height_rule: QComboBox
    height_val: QLineEdit
    row_flags: dict[RowFlag, QCheckBox]
    # ---- Table defaults -----------------------------------------------------
    indent_in: QLineEdit
    default_border_cap: QLabel
    default_border_btns: dict[str, QPushButton]
    default_shading_cap: QLabel
    default_shading_fill: ColorButton
    default_shading_btns: dict[str, QPushButton]
    default_margin_cap: QLabel
    margin_inputs: dict[str, QLineEdit]
    clear_margins: QPushButton
    done: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close (``shell.close``)."""
        self.shell.close()


# --- small helpers -----------------------------------------------------------


def _fmt(value: float) -> str:
    rounded = round(float(value), 2)
    return str(int(rounded)) if rounded.is_integer() else f"{rounded:g}"


def _round_half_up(value: float) -> int:
    """Round half toward +Infinity: ``floor(v + 0.5)``."""
    return math.floor(value + 0.5)


#: Valid floating-point number syntax accepted by a numeric field; anything
#: outside it is invalid input and is rejected.
_NUMBER_RE: Final = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")

#: Two decimal places, rounding the exact binary double half away from zero
#: where Python's ``f"{v:.2f}"`` would differ.
_TWO_PLACES: Final = Decimal("0.01")


def _to_fixed_2(value: float) -> str:
    """Format with exactly two decimal places."""
    return str(Decimal.from_float(value).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))


def _finite_positive(text: str) -> float | None:
    """Parse a finite positive number, or return None when invalid."""
    t = text.strip()
    if not _NUMBER_RE.fullmatch(t):
        return None  # Non-numeric text is NaN and empty text is 0; both fail the > 0 guard.
    v = float(t)
    if not math.isfinite(v) or v <= 0:
        return None
    return v


def _finite_non_negative(text: str) -> float | None:
    """Parse a finite non-negative number, or None when invalid."""
    t = text.strip()
    if t == "":
        return 0.0  # Empty text is 0, which passes the >= 0 guard.
    if not _NUMBER_RE.fullmatch(t):
        return None
    v = float(t)
    if not math.isfinite(v) or v < 0:
        return None
    return v


def _label_palette(theme: ThemeName, hexes: dict[ThemeName, str]) -> QPalette:
    """One text colour on the theme's own ground (labels fill nothing)."""
    return palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)})


def _field_palette(theme: ThemeName) -> QPalette:
    """One number field or select: ground, ink and border."""
    border = theme_pick(_FIELD_BORDER, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: theme_pick(_FIELD_FILL, theme),
            QPalette.ColorRole.Base: theme_pick(_FIELD_FILL, theme),
            QPalette.ColorRole.Button: theme_pick(_FIELD_FILL, theme),
            QPalette.ColorRole.Text: theme_pick(_FIELD_TEXT, theme),
            QPalette.ColorRole.WindowText: theme_pick(_FIELD_TEXT, theme),
            QPalette.ColorRole.ButtonText: theme_pick(_FIELD_TEXT, theme),
            QPalette.ColorRole.Light: border,
            QPalette.ColorRole.Mid: border,
            QPalette.ColorRole.Dark: border,
        },
    )


def _button_palette(theme: ThemeName) -> QPalette:
    """One regular button: the ground/ink/border triple."""
    ground, ink, edge = (
        theme_pick(_BUTTON_FILL, theme),
        theme_pick(_BUTTON_TEXT, theme),
        theme_pick(_BUTTON_BORDER, theme),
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


def _button_hover_palette(theme: ThemeName) -> QPalette:
    """The button hover twin (ground only)."""
    fill = theme_pick(_BUTTON_HOVER_FILL, theme)
    ink = theme_pick(_BUTTON_TEXT, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: fill,
            QPalette.ColorRole.Button: fill,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
        },
    )


def _active_palette(theme: ThemeName) -> QPalette:
    """One toggle's ``.active`` twin: ground, border and ink."""
    ground, edge, ink = (
        theme_pick(_ACTIVE_FILL, theme),
        theme_pick(_ACTIVE_BORDER, theme),
        theme_pick(_ACTIVE_TEXT, theme),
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


def _primary_palette(theme: ThemeName) -> QPalette:
    """The Done button: the primary ground/ink/border."""
    return accent_button_palette(theme)


def _primary_hover_palette(theme: ThemeName) -> QPalette:
    """The primary hover twin (ground only)."""
    return accent_button_hover_palette(theme)


class _HoverSwap(QObject):
    """Swap one widget between its rest and its hover palette.

    Qt has no hover role, so the widget
    carries two palettes and swaps between them on ``Enter``/``Leave`` (the
    ``solidwriting.ui.context_menu`` row-swap shape).
    """

    def __init__(self, widget: QWidget, rest: QPalette, hover: QPalette) -> None:
        super().__init__(widget)
        self._widget = widget
        self._rest = rest
        self._hover = hover
        self._auto_fill = widget.autoFillBackground()
        widget.installEventFilter(self)

    def set_rest(self, rest: QPalette) -> None:
        """Repoint the leave-palette (an active toggle repaints its rest)."""
        self._rest = rest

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


def _piece(
    label_text: str,
    *controls: QWidget,
    gap: int = 6,
    theme: ThemeName = "light",
    ink: dict[ThemeName, str] | None = None,
) -> QWidget:
    piece = QWidget()
    lay = QHBoxLayout(piece)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(gap)
    lab = QLabel(label_text)
    lab.setPalette(_label_palette(theme, ink if ink is not None else _ROW_LABEL_TEXT))
    lay.addWidget(lab)
    for control in controls:
        lay.addWidget(control)
    return piece


def _spec_piece(label_text: str, *controls: QWidget, theme: ThemeName) -> QWidget:
    """A spec-row label - inline in the original, so no label-level gap."""
    return _piece(label_text, *controls, gap=0, theme=theme, ink=_BODY_TEXT)


def _row(*pieces: QWidget) -> QWidget:
    return _hbox("sw-tbl-row", 10, *pieces)


def _spec_row(*pieces: QWidget) -> QWidget:
    return _hbox("sw-tbl-spec", 14, *pieces)


class _FlowRow(QWidget):
    """A row that lays its children out in a grid and wraps them when narrow."""

    def __init__(self, name: str, gap: int, pieces: tuple[QWidget, ...]) -> None:
        super().__init__()
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._items = list(pieces)
        self._gap = gap
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(gap)
        for piece in self._items:
            piece.setParent(self)
        self._reflow(self._columns_for_width(320))

    def _columns_for_width(self, width: int) -> int:
        if not self._items:
            return 1
        widths = [max(1, item.minimumSizeHint().width()) for item in self._items]
        used = widths[0]
        columns = 1
        for item_width in widths[1:]:
            if used + self._gap + item_width <= width:
                used += self._gap + item_width
                columns += 1
            else:
                break
        return max(1, min(columns, len(self._items)))

    def _reflow(self, columns: int) -> None:
        if columns == self._columns:
            return
        self._columns = columns
        for item in self._items:
            self._grid.removeWidget(item)
        for index, item in enumerate(self._items):
            self._grid.addWidget(item, index // columns, index % columns)
        for column in range(self._grid.columnCount()):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)
        self.updateGeometry()

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._reflow(self._columns_for_width(self.width()))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(0, self._grid.sizeHint().height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self._grid.sizeHint().width(), self._grid.sizeHint().height())


def _hbox(name: str, gap: int, *pieces: QWidget) -> QWidget:
    return _FlowRow(name, gap, pieces)


def _title(text: str, *, theme: ThemeName) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("sw-tbl-section-title")
    font = lab.font()  # the 11px uppercase + .05em tracked head
    font.setPixelSize(_SECTION_FONT_PX)
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 105.0)
    lab.setFont(font)
    lab.setPalette(_label_palette(theme, _SECTION_TEXT))
    return lab


def _caption(text: str, *, theme: ThemeName) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("sw-tbl-caption")
    lab.setWordWrap(True)
    font = lab.font()  # the 11px DemiBold caption
    font.setPixelSize(_CAPTION_FONT_PX)
    font.setWeight(QFont.Weight.DemiBold)
    lab.setFont(font)
    lab.setPalette(_label_palette(theme, _ROW_LABEL_TEXT))
    return lab


def _flush(lay: QVBoxLayout, parts: list[tuple[str, QWidget]]) -> None:
    gap = 0
    for kind, widget in parts:
        gap += _MARGIN_TOP.get(kind, 0)
        if gap > 0:
            lay.addSpacing(gap)
        lay.addWidget(widget)
        gap = _MARGIN_BOTTOM[kind]


def _btn(
    label: str,
    run: Callable[[], None],
    *,
    theme: ThemeName,
    enabled: bool = True,
    primary: bool = False,
) -> QPushButton:
    b = QPushButton(label)
    if primary:
        b.setObjectName("sw-tbl-btn")
        b.setProperty("primary", True)
        rest = _primary_palette(theme)
        hover = _primary_hover_palette(theme)
    else:
        b.setObjectName("sw-tbl-btn")
        rest = _button_palette(theme)
        hover = _button_hover_palette(theme)
    b.setEnabled(enabled)
    b.setFixedHeight(30)  # the button height
    b_font = b.font()  # the button size
    b_font.setPixelSize(_BTN_FONT_PX)
    b.setFont(b_font)
    b.setPalette(rest)
    b.setAutoFillBackground(True)
    swap = _HoverSwap(b, rest, hover)
    b.setProperty("_hover_swap", swap)  # the toggle trio repoints it
    b.clicked.connect(lambda _checked=False, fn=run: fn())
    return b


def _toggle_active(btn: QPushButton, active: bool, theme: ThemeName) -> None:
    btn.setObjectName("sw-tbl-btn")
    btn.setProperty("active", bool(active))
    palette = _active_palette(theme) if active else _button_palette(theme)
    swap = btn.property("_hover_swap")
    if isinstance(swap, _HoverSwap):
        swap.set_rest(palette)
    btn.setPalette(palette)
    btn.setAutoFillBackground(True)


def _swatch(value: str, *, theme: ThemeName, tip: str | None = None) -> ColorButton:
    btn = ColorButton(to_hex_color(value))  
    btn.setObjectName("sw-tbl-swatch")
    btn.setFixedSize(28, 28)  # the swatch size
    btn.setPalette(_field_palette(theme))  # the swatch border
    if tip is not None:
        btn.setToolTip(tip)
    return btn


def _number(text: str, *, accessible: str, theme: ThemeName) -> QLineEdit:
    field = QLineEdit(text)
    field.setAccessibleName(accessible)
    field.setFixedSize(56, 28)  # the field size
    field.setPalette(_field_palette(theme))
    return field


def show_table_properties(
    init: TablePropertiesInit,
    cb: TablePropertiesCallbacks,
    *,
    theme: ThemeName = "light",
) -> TablePropertiesHandle:
    """``theme`` is keyword-only/host-side; everything else follows
    the original body in order."""
    # Live border spec the buttons apply.
    color = init.color
    width_px = init.width_px
    style_name: BorderStyleName = init.style

    def spec() -> CellBorder:
        """``style`` omitted when it is "single" (the model default)."""
        return CellBorder(
            color=color,
            width_px=width_px,
            style=None if style_name == "single" else style_name,
        )

    # Done's commit guards.
    border_spec_touched = False
    borders_applied = False
    fill_touched = False
    shading_applied = False

    def do_borders(s: CellBorder | None, edges: BorderEdgeFlags) -> None:
        nonlocal borders_applied
        borders_applied = True
        cb.apply_borders(s, edges)

    def do_shading(fill: str | None) -> None:
        nonlocal shading_applied
        shading_applied = True
        cb.apply_shading(fill)

    badge = QLabel(init.range_label)
    badge.setObjectName("sw-tbl-badge")
    badge_font = badge.font()  # the 11px DemiBold badge
    badge_font.setPixelSize(_BADGE_FONT_PX)
    badge_font.setWeight(QFont.Weight.DemiBold)
    badge.setFont(badge_font)
    badge.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Window: theme_pick(_BADGE_FILL, theme),
                QPalette.ColorRole.WindowText: theme_pick(_BADGE_TEXT, theme),
            },
        )
    )
    badge.setAutoFillBackground(True)  # the badge ground

    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-tbl",
            title="Borders & Shading",
            head_extras=(badge,),
            width=420,  # panel width
            head_gap=10,  # the head gap
            body_gap=16,  # the body gap
            foot_gap=8,  # the foot gap
            theme=theme,
            mobile_fullscreen=True,
        )
    )
    if shell.head_layout is not None:
        shell.head_layout.setContentsMargins(14, 11, 14, 11)  # inactive head padding
    shell.body_layout.setContentsMargins(16, 14, 16, 14)  # the body padding
    shell.foot_layout.setContentsMargins(16, 11, 16, 11)  # the foot padding
    if shell.head is not None:
        head_rest = palette_with(
            theme,
            {
                QPalette.ColorRole.Window: theme_pick(_HEAD_FILL, theme),
                QPalette.ColorRole.WindowText: theme_pick(_TITLE_TEXT, theme),
            },
        )
        shell.head.setPalette(head_rest)
        shell.head.setAutoFillBackground(True)  # the head ground
    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)  # the panel font
    shell.dialog.setFont(panel_font)

    # ---- Borders section ----------------------------------------------------
    color_btn = _swatch(color, theme=theme, tip="Line color")
    width_in = _number(_fmt(width_px), accessible="Width (px)", theme=theme)
    style_sel = QComboBox()
    for s in STYLES:
        style_sel.addItem(s[0].upper() + s[1:], s)
    style_sel.setCurrentIndex(max(0, style_sel.findData(style_name)))
    style_sel.setFixedHeight(28)  # the select height
    style_sel.setPalette(_field_palette(theme))

    preview_wrap = _BorderFrame(
        width_px=1.0,
        style="dashed",
        color=theme_pick(_PREVIEW_WRAP_EDGE, theme),
        ground=theme_pick(_PREVIEW_WRAP_FILL, theme),
        radius_px=6,
    )
    preview_wrap.setObjectName("sw-tbl-preview")
    preview_wrap.setFixedSize(108, 72)  # the preview size
    preview_lay = QHBoxLayout(preview_wrap)
    preview_lay.setContentsMargins(0, 0, 0, 0)
    preview_box = _BorderFrame(width_px=width_px, style="solid", color=color)
    preview_box.setObjectName("box")
    preview_box.setFixedSize(64, 40)  # the box size
    preview_lay.addWidget(preview_box)
    # A flex/grid child is centred in both axes.
    preview_lay.setAlignment(preview_box, Qt.AlignmentFlag.AlignCenter)

    def refresh_preview() -> None:
        """Repaint the live border preview."""
        preview_box.set_border(
            max(1.0, width_px), border_line_style(style_name), color
        )

    def on_color(value: str) -> None:
        """The swatch edits the live spec and marks it touched."""
        nonlocal color, border_spec_touched
        color = value
        border_spec_touched = True
        refresh_preview()

    def on_width() -> None:
        """Accept finite > 0, normalize the field, refresh."""
        nonlocal width_px, border_spec_touched
        v = _finite_positive(width_in.text())
        if v is not None:
            width_px = v
        width_in.setText(_fmt(width_px))
        border_spec_touched = True
        refresh_preview()

    def on_style(_index: int) -> None:
        """The select drives the live spec."""
        nonlocal style_name, border_spec_touched
        data = style_sel.currentData()
        style_name = data if isinstance(data, str) and data in STYLES else "single"
        border_spec_touched = True
        refresh_preview()

    color_btn.colorChanged.connect(on_color)
    width_in.editingFinished.connect(on_width)
    style_sel.currentIndexChanged.connect(on_style)

    spec_row = _spec_row(
        _spec_piece("Color", color_btn, theme=theme),
        _spec_piece("Width (px)", width_in, theme=theme),
        _spec_piece("Style", style_sel, theme=theme),
        preview_wrap,
    )
    refresh_preview()

    preset_row = _row(
        _btn("All", lambda: do_borders(spec(), ALL_FLAGS), theme=theme),
        _btn("Outside", lambda: do_borders(spec(), OUTSIDE_FLAGS), theme=theme),
        _btn(  # interior presets need a multi-cell range
            "Inside", lambda: do_borders(spec(), INSIDE_FLAGS), theme=theme,
            enabled=init.multi_cell,
        ),
        _btn("None", lambda: do_borders(None, ALL_FLAGS), theme=theme),
    )
    preset_btns = dict(
        zip(("All", "Outside", "Inside", "None"), _row_widgets(preset_row), strict=True)
    )

    edge_row = _row(
        _btn("Top", lambda: do_borders(spec(), BorderEdgeFlags(top=True)), theme=theme),
        _btn("Bottom", lambda: do_borders(spec(), BorderEdgeFlags(bottom=True)), theme=theme),
        _btn("Left", lambda: do_borders(spec(), BorderEdgeFlags(left=True)), theme=theme),
        _btn("Right", lambda: do_borders(spec(), BorderEdgeFlags(right=True)), theme=theme),
        _btn(  # interior edges need a multi-cell range
            "Inside H",
            lambda: do_borders(spec(), BorderEdgeFlags(inside_h=True)),
            theme=theme,
            enabled=init.multi_cell,
        ),
        _btn(  # interior edges need a multi-cell range
            "Inside V",
            lambda: do_borders(spec(), BorderEdgeFlags(inside_v=True)),
            theme=theme,
            enabled=init.multi_cell,
        ),
    )
    edge_btns = dict(
        zip(
            ("Top", "Bottom", "Left", "Right", "Inside H", "Inside V"),
            _row_widgets(edge_row),
            strict=True,
        )
    )

    hint = QLabel(
        "Pick a target to apply now, or set the options above and click Done."
    )
    hint.setObjectName("sw-tbl-hint")
    hint.setWordWrap(True)
    hint_font = hint.font()  # the hint size
    hint_font.setPixelSize(_HINT_FONT_PX)
    hint.setFont(hint_font)
    hint.setPalette(_label_palette(theme, _HINT_TEXT))
    apply_to_cap = _caption("Apply borders to", theme=theme)
    edges_cap = _caption("Individual edges", theme=theme)

    b_sec = QWidget()  # the plain section wrapper
    b_lay = QVBoxLayout(b_sec)
    b_lay.setContentsMargins(0, 0, 0, 0)
    b_lay.setSpacing(0)
    _flush(
        b_lay,
        [
            ("title", _title("Borders", theme=theme)),
            ("spec", spec_row),
            (_HINT, hint),
            ("caption", apply_to_cap),
            ("row", preset_row),
            ("caption", edges_cap),
            ("row", edge_row),
        ],
    )

    # ---- Shading section ----------------------------------------------------
    # A null seed falls back to white - only a null value falls back.
    fill_value = init.shading if init.shading is not None else "#ffffff"
    fill_btn = _swatch(fill_value, theme=theme)

    def on_fill(_value: str) -> None:
        """The swatch only records that the fill was edited."""
        nonlocal fill_touched
        fill_touched = True

    fill_btn.colorChanged.connect(on_fill)

    apply_fill = _btn("Apply Fill", lambda: do_shading(fill_btn.value()), theme=theme)
    no_fill = _btn("No Fill", lambda: do_shading(None), theme=theme)
    s_row = _row(_piece("Fill", fill_btn, theme=theme), apply_fill, no_fill)

    s_sec = QWidget()
    s_lay = QVBoxLayout(s_sec)
    s_lay.setContentsMargins(0, 0, 0, 0)
    s_lay.setSpacing(0)
    _flush(s_lay, [("title", _title("Shading (fill)", theme=theme)), ("row", s_row)])

    # ---- Table size section ------------------------------------------------
    unit_sel = QComboBox()
    for value, lbl in (("full", "Full width"), ("pct", "% of page"), ("in", "Inches")):
        unit_sel.addItem(lbl, value)
    width_val_in = _number("", accessible="Width", theme=theme)
    if init.table_width is None:
        unit_sel.setCurrentIndex(max(0, unit_sel.findData("full")))
        width_val_in.setText("")
    elif init.table_width.type == "pct":
        unit_sel.setCurrentIndex(max(0, unit_sel.findData("pct")))
        width_val_in.setText(str(_round_half_up(init.table_width.value)))
    else:
        unit_sel.setCurrentIndex(max(0, unit_sel.findData("in")))
        width_val_in.setText(_to_fixed_2(init.table_width.value / 96))  # px to inches
    unit_sel.setFixedHeight(28)  # the select height
    unit_sel.setPalette(_field_palette(theme))

    def sync_width_disabled() -> None:
        """The value field is inert while "Full width" is chosen."""
        width_val_in.setEnabled(unit_sel.currentData() != "full")

    def apply_width() -> None:
        """pct clamps to 100; inches convert at 96px each."""
        u = unit_sel.currentData()
        if u == "full":
            cb.apply_table_width(None)
            return
        v = _finite_positive(width_val_in.text())
        if v is None:
            return
        if u == "pct":
            cb.apply_table_width(TablePreferredWidth(type="pct", value=min(100.0, v)))
        else:
            cb.apply_table_width(TablePreferredWidth(type="px", value=v * 96))

    def on_unit(_index: int) -> None:
        """Re-sync the field, then apply live."""
        sync_width_disabled()
        apply_width()

    unit_sel.currentIndexChanged.connect(on_unit)
    width_val_in.editingFinished.connect(apply_width)
    sync_width_disabled()
    z_row = _spec_row(_spec_piece("Width", width_val_in, unit_sel, theme=theme))

    align_cap = _caption("Alignment", theme=theme)
    align_row, align_btns = _toggle_trio(
        (("Left", "left"), ("Center", "center"), ("Right", "right")),
        init.table_align,
        lambda a: cb.apply_table_align(a),
        theme=theme,
    )

    z_sec = QWidget()
    z_lay = QVBoxLayout(z_sec)
    z_lay.setContentsMargins(0, 0, 0, 0)
    z_lay.setSpacing(0)
    _flush(
        z_lay,
        [
            ("title", _title("Table size", theme=theme)),
            ("spec", z_row),
            ("caption", align_cap),
            ("row", align_row),
        ],
    )

    # ---- Cell section -------------------------------------------------------
    v_cap = _caption("Vertical alignment", theme=theme)
    v_row, v_align_btns = _toggle_trio(
        (("Top", "top"), ("Center", "center"), ("Bottom", "bottom")),
        init.v_align,
        lambda a: cb.apply_v_align(a),
        theme=theme,
    )

    d_cap = _caption("Text direction", theme=theme)
    dir_sel = QComboBox()
    for value, lbl in (
        ("lrTb", "Horizontal"),
        ("tbRl", "Rotate 90°"),
        ("btLr", "Rotate 270°"),
    ):
        dir_sel.addItem(lbl, value)
    dir_sel.setCurrentIndex(max(0, dir_sel.findData(init.text_dir)))
    dir_sel.setPalette(_field_palette(theme))
    dir_sel.currentIndexChanged.connect(
        lambda _i: cb.apply_text_dir(dir_sel.currentData())  # type: ignore[arg-type]
    )
    d_row = _row(_piece("Direction", dir_sel, theme=theme))

    c_sec = QWidget()
    c_lay = QVBoxLayout(c_sec)
    c_lay.setContentsMargins(0, 0, 0, 0)
    c_lay.setSpacing(0)
    _flush(
        c_lay,
        [
            ("title", _title("Cell", theme=theme)),
            ("caption", v_cap),
            ("row", v_row),
            ("caption", d_cap),
            ("row", d_row),
        ],
    )

    # ---- Row section --------------------------------------------------------
    height_rule = QComboBox()
    for value, lbl in (("none", "Auto"), ("atLeast", "At least"), ("exact", "Exactly")):
        height_rule.addItem(lbl, value)
    height_rule.setCurrentIndex(
        max(0, height_rule.findData(init.row_height.rule if init.row_height else "none"))
    )
    height_rule.setFixedHeight(28)  # the select height
    height_rule.setPalette(_field_palette(theme))
    height_val = _number(
        str(_round_half_up(init.row_height.value)) if init.row_height else "",
        accessible="Height (px)",
        theme=theme,
    )

    def sync_height_disabled() -> None:
        """The value field is inert on the "Auto" rule."""
        height_val.setEnabled(height_rule.currentData() != "none")

    def apply_row_height() -> None:
        """"Auto" clears; otherwise a finite > 0 value."""
        rule = height_rule.currentData()
        if rule == "none":
            cb.apply_row_height(None)
            return
        v = _finite_positive(height_val.text())
        if v is None:
            return
        cb.apply_row_height(RowHeight(value=v, rule=rule))  # type: ignore[arg-type]

    def on_rule(_index: int) -> None:
        """Re-sync the field, then apply live."""
        sync_height_disabled()
        apply_row_height()

    height_rule.currentIndexChanged.connect(on_rule)
    height_val.editingFinished.connect(apply_row_height)
    sync_height_disabled()
    h_row = _spec_row(
        _spec_piece("Height (px)", height_val, height_rule, theme=theme)
    )

    row_flags: dict[RowFlag, QCheckBox] = {}
    flag_boxes: list[QCheckBox] = []
    flag_specs: tuple[tuple[RowFlag, str, bool], ...] = (
        ("cantSplit", "Keep row together", init.cant_split),
        ("repeatHeader", "Repeat as header row", init.repeat_header),
    )
    for key, label_text, on in flag_specs:
        box = QCheckBox(label_text)  # the label wrapper
        box.setChecked(on)
        box.setPalette(_label_palette(theme, _ROW_LABEL_TEXT))
        box.toggled.connect(lambda checked, k=key: cb.apply_row_flag(k, checked))
        row_flags[key] = box
        flag_boxes.append(box)
    flag_row = _row(*flag_boxes)

    r_sec = QWidget()
    r_lay = QVBoxLayout(r_sec)
    r_lay.setContentsMargins(0, 0, 0, 0)
    r_lay.setSpacing(0)
    _flush(r_lay, [("title", _title("Row", theme=theme)), ("spec", h_row), ("row", flag_row)])

    # ---- Table defaults section ---------------------------------------------
    indent_in = _number(
        str(_round_half_up(init.table_indent_px)), accessible="Indent (px)", theme=theme
    )

    def on_indent() -> None:
        """Non-positive/invalid entries commit 0."""
        v = _finite_positive(indent_in.text())
        cb.apply_table_indent(v if v is not None else 0.0)

    indent_in.editingFinished.connect(on_indent)
    ind_row = _spec_row(_spec_piece("Indent (px)", indent_in, theme=theme))

    default_border_cap = _caption(
        "Default borders: all edges, from the Borders spec above (currently set)"
        if init.has_table_default_borders
        else "Default borders: all edges, from the Borders spec above",
        theme=theme,
    )
    default_border_row = _row(
        _btn("Apply", lambda: cb.apply_table_default_borders(spec()), theme=theme),
        _btn("Clear", lambda: cb.apply_table_default_borders(None), theme=theme),
    )
    default_border_btns = dict(
        zip(("Apply", "Clear"), _row_widgets(default_border_row), strict=True)
    )

    default_shading_cap = _caption("Default shading", theme=theme)
    default_shading_fill = _swatch(
        init.table_default_shading
        if init.table_default_shading is not None
        else "#ffffff",
        theme=theme,
    )
    default_shading_row = _row(
        _piece("Fill", default_shading_fill, theme=theme),
        _btn(
            "Apply",
            lambda: cb.apply_table_default_shading(default_shading_fill.value()),
            theme=theme,
        ),
        _btn("Clear", lambda: cb.apply_table_default_shading(None), theme=theme),
    )
    default_shading_btns = dict(
        zip(("Apply", "Clear"), _row_widgets(default_shading_row, skip=1), strict=True)
    )

    default_margin_cap = _caption("Default cell margins (px)", theme=theme)
    margin_inputs: dict[str, QLineEdit] = {}
    margin_pieces: list[QWidget] = []
    m0 = init.table_default_cell_margin
    margins: tuple[tuple[str, str, float | None], ...] = (
        ("T", "T", m0.top if m0 else None),
        ("R", "R", m0.right if m0 else None),
        ("B", "B", m0.bottom if m0 else None),
        ("L", "L", m0.left if m0 else None),
    )
    for mkey, mlbl, mvalue in margins:
        field = _number(
            "" if mvalue is None else str(_round_half_up(mvalue)),
            accessible=mlbl,
            theme=theme,
        )
        margin_inputs[mkey] = field
        margin_pieces.append(_spec_piece(mlbl, field, theme=theme))

    def apply_margins() -> None:
        """Every field through the ``>= 0`` guard, else 0."""

        def num(field: QLineEdit) -> float:
            v = _finite_non_negative(field.text())
            return v if v is not None else 0.0

        cb.apply_table_default_cell_margin(
            CellMargin(
                top=num(margin_inputs["T"]),
                right=num(margin_inputs["R"]),
                bottom=num(margin_inputs["B"]),
                left=num(margin_inputs["L"]),
            )
        )

    for field in margin_inputs.values():
        field.editingFinished.connect(apply_margins)
    dm_row = _spec_row(*margin_pieces)
    clear_margins = _btn(
        "Clear margins", lambda: cb.apply_table_default_cell_margin(None), theme=theme
    )
    dm_btn_row = _row(clear_margins)

    df_sec = QWidget()
    df_lay = QVBoxLayout(df_sec)
    df_lay.setContentsMargins(0, 0, 0, 0)
    df_lay.setSpacing(0)
    _flush(
        df_lay,
        [
            ("title", _title("Table defaults", theme=theme)),
            ("spec", ind_row),
            ("caption", default_border_cap),
            ("row", default_border_row),
            ("caption", default_shading_cap),
            ("row", default_shading_row),
            ("caption", default_margin_cap),
            ("spec", dm_row),
            ("row", dm_btn_row),
        ],
    )

    # ---- body ---------------------------------------------------------------
    sections = (b_sec, s_sec, z_sec, c_sec, r_sec, df_sec)
    for section in sections:
        shell.body_layout.addWidget(section)

    # ---- Footer -------------------------------------------------------------
    def on_done() -> None:
        """Commit anything tweaked but never applied, then close."""
        if border_spec_touched and not borders_applied:
            do_borders(spec(), ALL_FLAGS)
        if fill_touched and not shading_applied:
            do_shading(fill_btn.value())
        shell.close()

    done = _btn("Done", on_done, theme=theme, primary=True)
    shell.foot_layout.addWidget(done)

    shell.show()
    return TablePropertiesHandle(
        shell=shell,
        badge=badge,
        hint=hint,
        sections=sections,
        color_btn=color_btn,
        width_in=width_in,
        style_sel=style_sel,
        preview_wrap=preview_wrap,
        preview_box=preview_box,
        preset_btns=preset_btns,
        edge_btns=edge_btns,
        fill_btn=fill_btn,
        apply_fill=apply_fill,
        no_fill=no_fill,
        width_val_in=width_val_in,
        unit_sel=unit_sel,
        align_btns=align_btns,
        v_align_btns=v_align_btns,
        dir_sel=dir_sel,
        height_rule=height_rule,
        height_val=height_val,
        row_flags=row_flags,
        indent_in=indent_in,
        default_border_cap=default_border_cap,
        default_border_btns=default_border_btns,
        default_shading_cap=default_shading_cap,
        default_shading_fill=default_shading_fill,
        default_shading_btns=default_shading_btns,
        default_margin_cap=default_margin_cap,
        margin_inputs=margin_inputs,
        clear_margins=clear_margins,
        done=done,
    )


def _row_widgets(row: QWidget, *, skip: int = 0) -> list[QPushButton]:
    """The buttons of a ``_row`` in layout order (its trailing stretch excluded).

    ``skip`` drops that many leading non-button widgets - the ``Fill`` piece
    of the default-shading row.
    """
    lay = row.layout()
    assert isinstance(lay, QLayout)
    out: list[QPushButton] = []
    seen = 0
    for i in range(lay.count()):
        item = lay.itemAt(i)
        if item is None:
            continue
        widget = item.widget()
        if widget is None:
            continue  # the trailing stretch item
        if seen < skip:
            seen += 1
            continue
        assert isinstance(widget, QPushButton)
        out.append(widget)
    return out


def _toggle_trio[V: str](
    choices: tuple[tuple[str, V], ...],
    current: V,
    apply: Callable[[V], None],
    *,
    theme: ThemeName,
) -> tuple[QWidget, dict[V, QPushButton]]:
    """
    Builds the three buttons, wires the live ``active`` class + palette toggle
    and returns ``(row, buttons-by-value)`` with ``current`` already
    highlighted.
    """
    buttons: dict[V, QPushButton] = {}
    state = {"current": current}

    def refresh() -> None:
        """Update the active style class plus the palette twin."""
        for key, btn in buttons.items():
            _toggle_active(btn, key == state["current"], theme)

    def make(label: str, value: V) -> QPushButton:
        def run() -> None:
            state["current"] = value
            refresh()
            apply(value)

        return _btn(label, run, theme=theme)

    built = [make(label, value) for label, value in choices]
    row = _row(*built)
    for (label, value), btn in zip(choices, built, strict=True):
        del label
        buttons[value] = btn
    refresh()
    return row, buttons
