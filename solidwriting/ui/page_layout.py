# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Page Layout dialog for page, margin, column, layout and background settings."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from typing import Final, Literal, Protocol, cast, runtime_checkable

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import apply_page_setup, page_setup_at, set_band_variant_enabled
from solidwriting.editor.state import Command, EditorState
from solidwriting.model.document import (
    ColumnEntry,
    ColumnsSpec,
    Document,
    LineNumbering,
    PageBorderEdge,
    PageBorders,
    PageMargins,
    SectionBreakType,
)
from solidwriting.model.ops import SectionGeometry
from solidwriting.model.position import DocSelection
from solidwriting.ui.dialog_shell import (
    ColorButton,
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_bounds,
)
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    theme_pick,
)
from solidwriting.ui.paragraph_dialog import _BorderFrame
from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.ui_tokens import (
    accent_button_hover_palette,
    accent_button_palette,
    tokens_for,
)
from solidwriting.ui.units import LengthUnit, format_unit, unit_to_px

__all__ = [
    "BORDER_STYLES",
    "MARGINS",
    "SIZES",
    "PageLayoutEditor",
    "PageLayoutHandle",
    "PageLayoutOptions",
    "PageLayoutWidgets",
    "show_page_layout",
]

SIZES: Final[dict[str, tuple[float, float]]] = {
    "Letter": (816.0, 1056.0),  # 8.5×11in @96dpi
    "A4": (794.0, 1123.0),
    "Legal": (816.0, 1344.0),
}

MARGINS: Final[dict[str, PageMargins]] = {
    "Normal": PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
    "Narrow": PageMargins(top=48.0, right=48.0, bottom=48.0, left=48.0),
    "Wide": PageMargins(top=96.0, right=144.0, bottom=96.0, left=144.0),
}

BORDER_STYLES: Final[tuple[str, ...]] = ("single", "double", "dashed", "dotted", "thick")

#: The model's ``PageBorderEdge["style"]`` union - the select
PageBorderStyle = Literal["single", "double", "dashed", "dotted", "thick", "none"]

#: Modal body ink, per theme. The panel resolves the same colour through
#: the theme's ``WindowText`` role, so this table records it only.
_BODY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The head ground and title ink, per theme.
_HEAD_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}
_TITLE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The muted ink of the unit label, the preview title and the field
#: labels, per theme.
_MUTED_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: The tab ink at rest and the accent the active tab takes, per theme.
_SECONDARY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}
_ACCENT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}

#: The field ground/ink/border, per theme.
_FIELD_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_FIELD_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_FIELD_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: The preview column's ground, per theme.
_RIGHT_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}

#: The preview column's left hairline - a 1px rule no palette role
#: carries, dropped with the design (see the paint deltas in the docstring).
_RIGHT_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}

#: The preview box's ground and 1px border, per theme.
_PREV_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}
_PREV_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}

#: The check-row ink, per theme.
_CHECK_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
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
_UNIT_LABEL_FONT_PX = 11
_UNIT_SEL_FONT_PX = 12
_TAB_FONT_PX = 12
_LABEL_FONT_PX = 11
_CHIP_FONT_PX = 11
_BTN_FONT_PX = 13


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


def _tab_palette(theme: ThemeName, *, active: bool) -> QPalette:
    """One tab: the rest ink, or the accent the active tab takes."""
    ink = theme_pick(_ACCENT, theme) if active else theme_pick(_SECONDARY_TEXT, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
        },
    )


def _button_palette(theme: ThemeName, *, primary: bool) -> QPalette:
    """One regular button: the ground/ink/border triple, or primary."""
    if primary:
        return accent_button_palette(theme)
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


def _button_hover_palette(theme: ThemeName, *, primary: bool) -> QPalette:
    """The button hover twin (ground and ink only)."""
    if primary:
        return accent_button_hover_palette(theme)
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


class _HoverSwap(QObject):
    """Swap one widget between its rest and its hover palette.

    Qt has no hover palette role, so the widget carries two palettes and
    swaps between them on ``Enter`` and ``Leave``, the same shape the context
    menu uses for its rows.
    """

    def __init__(self, widget: QWidget, rest: QPalette, hover: QPalette) -> None:
        super().__init__(widget)
        self._widget = widget
        self._rest = rest
        self._hover = hover
        self._auto_fill = widget.autoFillBackground()
        widget.installEventFilter(self)

    def set_rest(self, rest: QPalette) -> None:
        """Repoint the leave-palette (a rest state that changes under us)."""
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


def _stamp_button(btn: QPushButton, theme: ThemeName, *, primary: bool, font_px: int) -> None:
    """Paint one inactive chip/foot button from its rest and hover palettes."""
    font = btn.font()
    font.setPixelSize(font_px)
    btn.setFont(font)
    rest = _button_palette(theme, primary=primary)
    btn.setPalette(rest)
    btn.setAutoFillBackground(True)  # the ground
    _HoverSwap(btn, rest, _button_hover_palette(theme, primary=primary))


def _stamp_check(box: QCheckBox, theme: ThemeName) -> None:
    """Paint one inactive check row in its own ink (both text roles)."""
    box.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.WindowText: theme_pick(_CHECK_TEXT, theme),
                QPalette.ColorRole.ButtonText: theme_pick(_CHECK_TEXT, theme),
            },
        )
    )


@runtime_checkable
class PageLayoutEditor(Protocol):

    def get_document(self) -> Document:
        """Return the document being edited."""
        ...

    def get_selection(self) -> DocSelection | None:
        """Return the current selection, or ``None``."""
        ...

    def dispatch(self, cmd: Command) -> None:
        """Run one editor command."""
        ...

    def focus(self) -> None:
        """Hand keyboard focus back to the editor."""
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class PageLayoutOptions:

    #: The editor the dialog reads and drives.
    editor: PageLayoutEditor
    #: Optional close callback wired into the shell.
    on_close: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True)
class PageLayoutWidgets:
    """The builder closes over all of these (they are unreachable from outside);
    this is 's reach-through, grouped by tab in build order."""

    #: The head's unit dropdown.
    unit_sel: QComboBox
    #: The tab buttons and their panes, keyed by tab id.
    tabs: dict[str, QPushButton]
    panes: dict[str, QWidget]
    # --- Page tab --------------------------------------------------------------
    size_sel: QComboBox
    orient_sel: QComboBox
    width_num: _NumField
    height_num: _NumField
    # --- Margins tab -----------------------------------------------------------
    margin_nums: dict[str, _NumField]
    margin_chips: dict[str, QPushButton]
    #: The Page Setup "Mirror margins" switch.
    mirror_check: QCheckBox
    #: The binding strip width, w:pgMar/@w:gutter.
    gutter_num: _NumField
    # --- Columns tab -----------------------------------------------------------
    count_in: QLineEdit
    equal_check: QCheckBox
    sep_check: QCheckBox
    gap_host: QWidget
    cols_host: QWidget
    # --- Layout tab ------------------------------------------------------------
    header_num: _NumField
    footer_num: _NumField
    start_in: QLineEdit
    section_start_sel: QComboBox
    valign_sel: QComboBox
    first_check: QCheckBox
    even_check: QCheckBox
    line_num_check: QCheckBox
    ln_count_by: QLineEdit
    ln_start: QLineEdit
    ln_restart_sel: QComboBox
    ln_distance: _NumField
    ln_detail: QWidget
    # --- Background tab --------------------------------------------------------
    color_check: QCheckBox
    color_input: ColorButton
    border_check: QCheckBox
    border_style_sel: QComboBox
    border_width_num: _NumField
    border_color: ColorButton
    offset_sel: QComboBox
    # --- Preview + foot --------------------------------------------------------
    prev_ttl: QLabel
    prev_host: _BorderFrame
    preview: _PagePreview
    cancel: QPushButton
    apply: QPushButton


@dataclass(frozen=True, slots=True)
class PageLayoutHandle:

    shell: DialogShell
    widgets: PageLayoutWidgets
    build_geometry: Callable[[], SectionGeometry]

    @property
    def dialog(self) -> QDialog:
        """The floating dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close, delegated to the shell."""
        self.shell.close()


@dataclass(slots=True)
class _Draft:
    """
    The builder mutates it in place; the model dataclasses it holds
    (:class:`PageMargins`, :class:`ColumnsSpec`, …) are frozen, so the setters
    copy on write.
    """

    page_width_px: float
    page_height_px: float
    margin: PageMargins
    columns: ColumnsSpec | None
    page_number_start: int | None
    header_distance_px: float | None
    footer_distance_px: float | None
    page_color_hex: str | None
    page_borders: PageBorders | None
    break_type: SectionBreakType | None
    line_numbering: LineNumbering | None
    # w:vAlign - the section's page vertical alignment (ST_VerticalJc).
    # None = "top", the default, stored as nothing.
    valign: str | None
    # w:pgMar/@w:gutter - the binding strip, held as a plain number like the
    # model's own SectionProps.gutter_px (0.0 = no gutter).
    gutter: float
    # w:mirrorMargins - the Page Setup "Multiple pages: Mirror margins" switch.
    # A document-wide flag rather than a section one, so the dialog holds it
    # beside the geometry and hands it to apply_page_setup on Apply.
    mirror: bool

    def set_margin(self, side: str, px: float) -> None:
        """Set one margin side on the draft, in pixels."""
        m = self.margin
        if side == "top":
            self.margin = replace(m, top=px)
        elif side == "bottom":
            self.margin = replace(m, bottom=px)
        elif side == "left":
            self.margin = replace(m, left=px)
        else:
            self.margin = replace(m, right=px)

    def set_gap(self, px: float) -> None:
        """Set the column gap, when a columns spec exists."""
        if self.columns is not None:
            self.columns = replace(self.columns, gap_px=px)

    def set_column(self, index: int, px: float, *, width: bool) -> None:
        """Set one column's width or its space-after, in place."""
        spec = self.columns
        if spec is None or spec.cols is None or not 0 <= index < len(spec.cols):
            return
        entries = list(spec.cols)
        entry = entries[index]
        entries[index] = (
            replace(entry, width_px=px) if width else replace(entry, space_after_px=px)
        )
        self.columns = replace(spec, cols=tuple(entries))


#: Radix-prefixed integer spellings accepted by the number parser.
_RADIX_RE: Final = re.compile(r"[+-]?0[xXbBoO][0-9a-fA-F]+")

#: The spellings that map to positive or negative infinity.
_INFINITE_WORDS: Final = frozenset({"Infinity", "+Infinity", "-Infinity"})


def _parse_number(text: str) -> float:
    r"""Parse a numeric dialog field.

    Used for page dimensions, margins, the column count, the page-number start
    and the line-number count and start. Empty input reads as zero.
    """
    t = text.strip()  # StringNumericLiteral whitespace is trimmed first
    if t == "":
        return 0.0
    if t in _INFINITE_WORDS:
        return -math.inf if t.startswith("-") else math.inf
    if "_" in t:
        return math.nan  # Python's float() would accept 1_0 as 10
    low = t.lower()
    if low.startswith(("inf", "nan")):
        return math.nan  # only the exact Infinity spellings are valid
    if _RADIX_RE.fullmatch(t):
        try:
            return float(int(t, 0))  # Hexadecimal text such as 0x1f parses as 31.
        except ValueError:
            return math.nan
    try:
        return float(t)
    except ValueError:
        return math.nan  # Non-numeric text parses as NaN.


def _round_half_up(value: float) -> int:
    """Round half toward +Infinity: ``floor(v + 0.5)``."""
    return math.floor(value + 0.5)


def _clone_borders(b: PageBorders) -> PageBorders:
    """
    Copy each present edge; an absent one stays ``None`` (the model's spelling
    of the omitted key).
    """
    return PageBorders(
        top=replace(b.top) if b.top is not None else None,
        right=replace(b.right) if b.right is not None else None,
        bottom=replace(b.bottom) if b.bottom is not None else None,
        left=replace(b.left) if b.left is not None else None,
        offset_from=b.offset_from,
    )


def _copy_columns(spec: ColumnsSpec | None) -> ColumnsSpec | None:
    """Deep-copy the spec, its ``cols`` entries too."""
    if spec is None:
        return None
    cols = tuple(replace(c) for c in spec.cols) if spec.cols is not None else None
    return ColumnsSpec(count=spec.count, gap_px=spec.gap_px, sep=spec.sep, cols=cols)


def _preview_col_boxes(
    draft: _Draft, cx: float, content_w: float
) -> tuple[tuple[float, float], ...]:
    c = draft.columns
    if c is None or c.count <= 1:
        return ((cx, content_w),)
    if c.cols is not None and len(c.cols) == c.count:
        x = cx
        out: list[tuple[float, float]] = []
        for i, col in enumerate(c.cols):
            out.append((x, col.width_px))
            x += col.width_px + (col.space_after_px if i < c.count - 1 else 0)
        return tuple(out)
    w = (content_w - (c.count - 1) * c.gap_px) / c.count
    return tuple((cx + i * (w + c.gap_px), w) for i in range(c.count))


def _tracked(label: QLabel, theme: ThemeName) -> QLabel:
    font = label.font()
    font.setPixelSize(_LABEL_FONT_PX)
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 105.0)
    label.setFont(font)
    label.setPalette(_label_palette(theme, _MUTED_TEXT))
    return label


def _field(label_text: str, *, theme: ThemeName) -> tuple[QWidget, QLabel, QVBoxLayout]:
    field = QWidget()
    field.setObjectName("sw-pl-field")
    lay = QVBoxLayout(field)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)  # the label/control gap
    return field, _tracked(QLabel(label_text), theme), lay


def _labelled(label_text: str, control: QWidget, *, theme: ThemeName) -> QWidget:
    field, label, lay = _field(label_text, theme=theme)
    lay.addWidget(label)
    if isinstance(control, (QComboBox, QLineEdit)):
        control.setFixedHeight(30)  # the control height
        control.setPalette(_field_palette(theme))
    lay.addWidget(control)
    return field


def _relabel(nf: _NumField, label_text: str) -> QWidget:
    nf.label.setText(label_text)
    return nf.field


def _row_of(*kids: QWidget) -> QWidget:
    row = QWidget()
    row.setObjectName("sw-pl-row")
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    for kid in kids:
        lay.addWidget(kid, 1)
    return row


def _empty_children(host: QWidget) -> None:
    """
    Children are inactive in place (``takeAt`` + hide) rather than deleted, so a
    test holding a inactive ``_NumField`` keeps a valid widget; the refresh walk
    only visits items still in a layout.
    """
    lay = host.layout()
    if lay is None:
        return
    while lay.count() > 0:
        item = lay.takeAt(0)
        if item is None:  # pragma: no cover - count() > 0 guarantees an item
            break
        child = item.widget()
        if child is not None:
            child.hide()
        del item


def _refresh_layout(lay: QLayout) -> None:
    for i in range(lay.count()):
        item = lay.itemAt(i)
        if item is None:
            continue
        child_lay = item.layout()
        if child_lay is not None:
            _refresh_layout(child_lay)
        child = item.widget()
        if child is not None:
            child.updateGeometry()
    lay.activate()


def _refresh_widget(widget: QWidget) -> None:
    """``scroll.updateGeometry()`` for the body's first child."""
    lay = widget.layout()
    if lay is not None:
        _refresh_layout(lay)
    widget.updateGeometry()


def _set_combo(sel: QComboBox, value: str) -> None:
    """``sel.value = value``.
    ``findData`` returning ``-1`` reproduces a ``<select>`` whose value matches
    no option."""
    sel.blockSignals(True)
    try:
        sel.setCurrentIndex(sel.findData(value))
    finally:
        sel.blockSignals(False)


def _preset_name(draft: _Draft) -> str:
    for key, (sw, sh) in SIZES.items():
        if (sw == draft.page_width_px and sh == draft.page_height_px) or (
            sh == draft.page_width_px and sw == draft.page_height_px
        ):
            return key
    return "Custom"


class _NumField:
    """``_unit``/``_redraw`` are the closures the builder binds to the live unit
    and the preview redraw; ``_px`` is the px the text handler rebinds."""

    __slots__ = ("_min", "_on_change", "_px", "_redraw", "_unit", "field", "input", "label")

    def __init__(
        self,
        px: float,
        on_change: Callable[[float], None],
        min_px: float,
        unit_get: Callable[[], LengthUnit],
        redraw: Callable[[], None],
        *,
        theme: ThemeName,
    ) -> None:
        self._px = px
        self._min = min_px
        self._on_change = on_change
        self._unit = unit_get
        self._redraw = redraw
        self.field, self.label, lay = _field("", theme=theme)
        self.input = QLineEdit(format_unit(px, unit_get()))
        self.input.setFixedHeight(30)  # the control height
        self.input.setPalette(_field_palette(theme))
        lay.addWidget(self.label)
        lay.addWidget(self.input)
        # Seeded before connecting so setting the text does not fire
        # ``_on_text``.
        self.input.textChanged.connect(self._on_text)

    @property
    def px(self) -> float:
        """The bound pixel value."""
        return self._px

    def _read(self, text: str) -> float:
        """Parse the text in the current unit, clamp to the minimum and convert
        to pixels; fall back to the last pixel value when parsing fails."""
        v = _parse_number(text)
        if math.isfinite(v):
            return max(self._min, unit_to_px(v, self._unit()))
        return self._px

    def _on_text(self, text: str) -> None:
        """The text listener: rebind, notify, repaint."""
        self._px = self._read(text)
        self._on_change(self._px)
        self._redraw()

    def set_px(self, px: float) -> None:
        """Rebind and rewrite the text silently."""
        self._px = px
        self.input.blockSignals(True)
        try:
            self.input.setText(format_unit(px, self._unit()))
        finally:
            self.input.blockSignals(False)

    def refresh_unit(self) -> None:
        """Re-render the current px in the active unit (silent)."""
        self.input.blockSignals(True)
        try:
            self.input.setText(format_unit(self._px, self._unit()))
        finally:
            self.input.blockSignals(False)


class _PagePreview(QWidget):
    """The preview bitmap: the ``QImage`` paint half of a redraw."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._image: QImage | None = None
        self._surface_w = 1.0
        self._surface_h = 1.0
        self._dpr = 1.0

    @property
    def image(self) -> QImage | None:
        """The last rendered bitmap (``None`` = blank / degenerate page)."""
        return self._image

    @property
    def surface_size(self) -> tuple[float, float]:
        """The layout pixel size the bitmap claims, (width, height)."""
        return (self._surface_w, self._surface_h)

    @property
    def device_pixel_ratio(self) -> float:
        """The device pixel ratio the last render used."""
        return self._dpr

    def redraw(self, draft: _Draft, host_w: float, host_h: float) -> None:
        """Size the bitmap, then paint the page."""
        max_w = max(40.0, host_w - 20.0)
        max_h = max(40.0, host_h - 20.0)
        w = draft.page_width_px
        h = draft.page_height_px
        if not (w > 0.0 and h > 0.0):
            # Rounding ``0 * Infinity`` gives NaN, so clamp to a degenerate blank surface.
            self._image = None
            self._surface_w = 1.0
            self._surface_h = 1.0
            self.setFixedSize(1, 1)
            self.update()
            return
        scale = min(max_w / w, max_h / h)
        pw = _round_half_up(w * scale)
        ph = _round_half_up(h * scale)
        screen = self.screen() or QApplication.primaryScreen()
        dpr = float(screen.devicePixelRatio()) if screen is not None else 1.0
        image = QImage(
            max(1, _round_half_up(pw * dpr)),
            max(1, _round_half_up(ph * dpr)),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(QColor(0, 0, 0, 0))
        with QPainterPaintSurface(image) as ctx:
            ctx.set_transform(dpr * scale, 0.0, 0.0, dpr * scale, 0.0, 0.0)
            # Page fill
            ctx.fill_style = draft.page_color_hex if draft.page_color_hex is not None else "#ffffff"
            ctx.fill_rect(0.0, 0.0, w, h)
            # Page outline
            ctx.stroke_style = "#9aa0a6"
            ctx.line_width = 1.0 / scale
            ctx.stroke_rect(0.5 / scale, 0.5 / scale, w - 1.0 / scale, h - 1.0 / scale)
            # Page border, uniform box approximation
            borders = draft.page_borders
            if borders is not None and borders.top is not None:
                e = borders.top
                from_text = borders.offset_from == "text"
                sp = e.space_px if e.space_px is not None else 24.0
                m = draft.margin
                x0 = m.left - sp if from_text else sp
                y0 = m.top - sp if from_text else sp
                x1 = w - m.right + sp if from_text else w - sp
                y1 = h - m.bottom + sp if from_text else h - sp
                ctx.stroke_style = "#000000" if e.color == "auto" else e.color
                ctx.line_width = max(1.0 / scale, e.width_px)
                ctx.set_line_dash(_border_dash(e.style, scale))
                ctx.stroke_rect(x0, y0, x1 - x0, y1 - y0)
                ctx.set_line_dash([])
            # Margin box
            cx = draft.margin.left
            cy = draft.margin.top
            content_w = w - draft.margin.left - draft.margin.right
            ch = h - draft.margin.top - draft.margin.bottom
            ctx.stroke_style = "#c6cdd6"
            ctx.line_width = 1.0 / scale
            ctx.set_line_dash([4.0 / scale, 3.0 / scale])
            ctx.stroke_rect(cx, cy, content_w, ch)
            ctx.set_line_dash([])
            # Columns + separators
            boxes = _preview_col_boxes(draft, cx, content_w)
            ctx.fill_style = "rgba(26,115,232,0.06)"
            for bx, bw in boxes:
                ctx.fill_rect(bx, cy, bw, ch)
            if draft.columns is not None and draft.columns.sep and len(boxes) > 1:
                ctx.stroke_style = "#c0c4c9"
                ctx.line_width = 1.0 / scale
                for i in range(len(boxes) - 1):
                    sx = (boxes[i][0] + boxes[i][1] + boxes[i + 1][0]) / 2.0
                    ctx.begin_path()
                    ctx.move_to(sx, cy)
                    ctx.line_to(sx, cy + ch)
                    ctx.stroke()
        self._image = image
        self._dpr = dpr
        self._surface_w = float(pw)
        self._surface_h = float(ph)
        self.setFixedSize(pw, ph)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """Blit the prepared page bitmap."""
        super().paintEvent(event)
        if self._image is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(QRectF(0.0, 0.0, self._surface_w, self._surface_h), self._image)
        painter.end()


def _border_dash(style: str, scale: float) -> tuple[float, ...]:
    """``dashed → [6, 4]``, ``dotted → [2, 3]``, otherwise solid."""
    if style == "dashed":
        return (6.0, 4.0)
    if style == "dotted":
        return (2.0, 3.0)
    return ()


def show_page_layout(
    o: PageLayoutOptions,
    *,
    theme: ThemeName = "light",
) -> PageLayoutHandle:
    editor = o.editor

    # ---- draft state (seeded from the caret's section) ------------------------
    geo0 = page_setup_at(
        EditorState(doc=editor.get_document(), selection=editor.get_selection())
    )
    unit: LengthUnit = "in"
    draft = _Draft(
        page_width_px=geo0.page_width_px,
        page_height_px=geo0.page_height_px,
        margin=replace(geo0.margin_px),
        columns=_copy_columns(geo0.columns),
        page_number_start=geo0.page_number_start,
        header_distance_px=geo0.header_distance_px,
        footer_distance_px=geo0.footer_distance_px,
        page_color_hex=geo0.page_color_hex,
        page_borders=(
            _clone_borders(geo0.page_borders) if geo0.page_borders is not None else None
        ),
        break_type=geo0.break_type,
        line_numbering=(
            replace(geo0.line_numbering) if geo0.line_numbering is not None else None
        ),
        gutter=geo0.gutter_px,
        valign=geo0.valign,
        mirror=editor.get_document().mirror_margins,
    )

    num_fields: list[_NumField] = []

    def redraw_preview() -> None:
        preview.redraw(draft, float(prev_host.width()), float(prev_host.height()))

    def make_num(
        px: float,
        on_change: Callable[[float], None],
        min_px: float = 0.0,
    ) -> _NumField:
        """A numeric input bound to a px value."""
        nf = _NumField(px, on_change, min_px, lambda: unit, redraw_preview, theme=theme)
        num_fields.append(nf)
        return nf

    # ---- scaffold -------------------------------------------------------------
    unit_wrap = QWidget()
    unit_wrap.setObjectName("sw-pl-unit")
    unit_lay = QHBoxLayout(unit_wrap)
    unit_lay.setContentsMargins(0, 0, 0, 0)
    unit_lay.setSpacing(4)  # the unit gap
    unit_label = QLabel("Units")
    unit_label_font = unit_label.font()  # the 11px unit label
    unit_label_font.setPixelSize(_UNIT_LABEL_FONT_PX)
    unit_label.setFont(unit_label_font)
    unit_label.setPalette(_label_palette(theme, _MUTED_TEXT))
    unit_sel = QComboBox()
    unit_sel.addItem("inches", "in")
    unit_sel.addItem("cm", "cm")
    unit_sel.setFixedHeight(24)  # the select height
    unit_sel_font = unit_sel.font()  # the 12px select
    unit_sel_font.setPixelSize(_UNIT_SEL_FONT_PX)
    unit_sel.setFont(unit_sel_font)
    unit_sel.setPalette(_field_palette(theme))
    unit_lay.addWidget(unit_label)
    unit_lay.addWidget(unit_sel)

    _bx, _by, viewport_w, viewport_h = dialog_viewport_bounds(None)
    if viewport_w <= 0 or viewport_h <= 0:  # pragma: no cover - headless Qt always has a screen
        viewport_w, viewport_h = 1024, 768
    # Qt has no viewport units, so the dialog width and height are
    # evaluated in pixels here, the same recipe ``organize_pages`` uses.
    width_px = min(640, int(viewport_w * 0.95))
    max_height = int(viewport_h * 0.90)

    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-pl",
            title="Page layout",
            head_extras=(unit_wrap,),
            extra_no_drag=("sw-pl-unit",),  # the unit dropdown stays clickable (objectName match)
            on_close=o.on_close,
            width=width_px,  # panel width
            head_gap=10,  # the head gap
            body_gap=0,  # the body had no gap
            foot_gap=8,  # the foot gap
            theme=theme,
            mobile_fullscreen=True,
        )
    )
    shell.dialog.setMaximumHeight(max_height)  # the max-height
    # The head/foot padding (the head exists only with head_extras).
    if shell.head_layout is not None:
        shell.head_layout.setContentsMargins(16, 12, 16, 12)
    shell.foot_layout.setContentsMargins(16, 11, 16, 11)
    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)  # the panel font
    shell.dialog.setFont(panel_font)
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

    compact = width_px < 640
    main_col = QWidget()
    main_col.setObjectName("sw-pl-main")
    main_lay = QVBoxLayout(main_col)
    main_lay.setContentsMargins(0, 0, 0, 0)
    main_lay.setSpacing(0)
    tabs_bar = QWidget()
    tabs_bar.setObjectName("sw-pl-tabs")
    tabs_lay = QGridLayout(tabs_bar)
    tabs_lay.setContentsMargins(12, 8, 12, 0)
    tabs_lay.setHorizontalSpacing(2)
    tabs_lay.setVerticalSpacing(2)
    main_lay.addWidget(tabs_bar)
    tab_order: list[QPushButton] = []

    right = QWidget()
    right.setObjectName("sw-pl-right")
    right.setFixedWidth(200)  # the preview column width
    right.setPalette(
        palette_with(theme, {QPalette.ColorRole.Window: theme_pick(_RIGHT_FILL, theme)})
    )
    right.setAutoFillBackground(True)  # the preview column ground
    right_lay = QVBoxLayout(right)
    right_lay.setContentsMargins(12, 14, 12, 14)  # the column padding
    right_lay.setSpacing(8)  # the column gap
    if compact:
        right.setVisible(False)
    prev_ttl = QLabel("Preview")
    prev_ttl.setObjectName("sw-pl-prev-ttl")
    _tracked(prev_ttl, theme)  
    prev_host = _BorderFrame(
        width_px=1.0,
        style="solid",
        color=theme_pick(_PREV_EDGE, theme),
        ground=theme_pick(_PREV_FILL, theme),
        radius_px=6,
    )
    prev_host.setObjectName("sw-pl-prev")
    prev_host.setFixedHeight(240)  # the preview height
    prev_lay = QVBoxLayout(prev_host)
    prev_lay.setContentsMargins(0, 0, 0, 0)
    prev_lay.setSpacing(0)
    preview = _PagePreview()
    prev_lay.addWidget(preview, 0, Qt.AlignmentFlag.AlignCenter)  # centred in the box
    right_lay.addWidget(prev_ttl, 0, Qt.AlignmentFlag.AlignLeft)  # self-aligned left
    right_lay.addWidget(prev_host)

    # ---- panes ----------------------------------------------------------------
    panes: dict[str, QWidget] = {}
    tabs: dict[str, QPushButton] = {}

    def add_tab(tab_id: str, label: str) -> tuple[QWidget, QVBoxLayout]:
        """A button in the tab bar + its pane; the tab grid reflows when done."""
        tab = QPushButton(label)
        tab.setObjectName("sw-pl-tab")
        tab.setFlat(True)  # the transparent tab
        tab_font = tab.font()  # the 12px tab
        tab_font.setPixelSize(_TAB_FONT_PX)
        tab.setFont(tab_font)
        tab.setAutoFillBackground(True)  # the panel ground under the tab face
        tab.clicked.connect(lambda _checked=False, k=tab_id: select_tab(k))
        tabs[tab_id] = tab
        tab_order.append(tab)
        pane = QWidget()
        pane.setObjectName("sw-pl-pane")
        pane_lay = QVBoxLayout(pane)
        pane_lay.setContentsMargins(16, 14, 16, 14)  # the pane padding
        pane_lay.setSpacing(12)  # the pane gap
        main_lay.addWidget(pane)
        panes[tab_id] = pane
        return pane, pane_lay

    def reflow_tabs() -> None:
        main_width = width_px if compact else width_px - 200
        columns = 5 if main_width >= 440 else 3
        for tab in tab_order:
            tabs_lay.removeWidget(tab)
        for index, tab in enumerate(tab_order):
            tabs_lay.addWidget(tab, index // columns, index % columns)
        for column in range(tabs_lay.columnCount()):
            tabs_lay.setColumnStretch(column, 1 if column < columns else 0)

    def select_tab(tab_id: str) -> None:
        """One active pane + one active tab."""
        for key, pane in panes.items():
            on = key == tab_id
            pane.setVisible(on)
            pane.setProperty("active", bool(on))
            tab = tabs[key]
            tab.setProperty("active", bool(on))
            # The ``active`` property is mirrored for readers; the tab's face
            # comes from the palette: the accent ink and the DemiBold weight the
            # active tab wears.
            tab.setPalette(_tab_palette(theme, active=on))
            tab_font = tab.font()
            tab_font.setWeight(QFont.Weight.DemiBold if on else QFont.Weight.Normal)
            tab.setFont(tab_font)
        hug()

    def hug() -> None:
        if not shell.dialog.isVisible():
            return
        if bool(shell.dialog.property("_swMobileSheet")) and bool(
            shell.dialog.property("_swMobileFullscreen")
        ):
            return
        lay = shell.dialog.layout()
        if lay is None:
            return
        item = shell.body_layout.itemAt(0)
        if item is not None:
            inner = item.widget()
            if inner is not None:
                _refresh_widget(inner)
            else:
                inner_lay = item.layout()
                if inner_lay is not None:
                    _refresh_layout(inner_lay)
        shell.body_layout.activate()
        width = shell.dialog.width()
        height = (
            lay.heightForWidth(width) if lay.hasHeightForWidth() else lay.sizeHint().height()
        )
        shell.dialog.resize(width, height)  # capped by the maximum height

    # ---- Page tab: size preset + orientation + custom W×H ---------------------
    page_pane, page_lay = add_tab("page", "Page")
    size_sel = QComboBox()
    for key in SIZES:
        size_sel.addItem(key, key)
    size_sel.addItem("Custom", "Custom")
    orient_sel = QComboBox()
    orient_sel.addItem("Portrait", "portrait")
    orient_sel.addItem("Landscape", "landscape")

    def sync_orient() -> None:
        """Landscape iff the draft is wider than tall."""
        want = "landscape" if draft.page_width_px > draft.page_height_px else "portrait"
        _set_combo(orient_sel, want)

    def on_width(px: float) -> None:
        """A typed width means a custom page size."""
        draft.page_width_px = px
        _set_combo(size_sel, "Custom")
        sync_orient()

    def on_height(px: float) -> None:
        """A typed height means a custom page size."""
        draft.page_height_px = px
        _set_combo(size_sel, "Custom")
        sync_orient()

    width_num = make_num(draft.page_width_px, on_width)
    height_num = make_num(draft.page_height_px, on_height)

    def on_size(_index: int) -> None:
        """A named preset resizes the draft to the orientation."""
        data = size_sel.currentData()
        preset = SIZES.get(str(data)) if data is not None else None
        if preset is None:
            return
        landscape = orient_sel.currentData() == "landscape"
        draft.page_width_px = preset[1] if landscape else preset[0]
        draft.page_height_px = preset[0] if landscape else preset[1]
        width_num.set_px(draft.page_width_px)
        height_num.set_px(draft.page_height_px)
        redraw_preview()

    def on_orient(_index: int) -> None:
        """Swap the draft dims when the orientation flips."""
        landscape = orient_sel.currentData() == "landscape"
        if landscape != (draft.page_width_px > draft.page_height_px):
            draft.page_width_px, draft.page_height_px = (
                draft.page_height_px,
                draft.page_width_px,
            )
            width_num.set_px(draft.page_width_px)
            height_num.set_px(draft.page_height_px)
            redraw_preview()

    size_sel.currentIndexChanged.connect(on_size)
    orient_sel.currentIndexChanged.connect(on_orient)
    page_lay.addWidget(_labelled("Paper size", size_sel, theme=theme))
    page_lay.addWidget(_labelled("Orientation", orient_sel, theme=theme))
    page_lay.addWidget(
        _row_of(_relabel(width_num, "Width"), _relabel(height_num, "Height"))
    )

    # ---- Margins tab ----------------------------------------------------------
    margins_pane, margins_lay = add_tab("margins", "Margins")
    m_top = make_num(draft.margin.top, lambda px: draft.set_margin("top", px))
    m_bottom = make_num(draft.margin.bottom, lambda px: draft.set_margin("bottom", px))
    m_left = make_num(draft.margin.left, lambda px: draft.set_margin("left", px))
    m_right = make_num(draft.margin.right, lambda px: draft.set_margin("right", px))

    def apply_margin_preset(preset: PageMargins) -> None:
        """Copy the preset into the draft and re-sync the four fields."""
        draft.margin = replace(preset)
        m_top.set_px(preset.top)
        m_bottom.set_px(preset.bottom)
        m_left.set_px(preset.left)
        m_right.set_px(preset.right)
        redraw_preview()

    def set_gutter(px: float) -> None:
        """Record the binding strip width on the draft."""
        draft.gutter = px

    m_gutter = make_num(draft.gutter, set_gutter)
    mirror_check = QCheckBox("Mirror margins")
    _stamp_check(mirror_check, theme)
    mirror_check.setChecked(draft.mirror)
    # Left/Right are the inside and the outside edge once the design mirrors
    #.
    _m_left_host = _relabel(m_left, "Left")
    _m_right_host = _relabel(m_right, "Right")

    def sync_mirror_labels() -> None:
        """Swap the two side captions with the mirror switch."""
        inside, outside = ("Inside", "Outside") if draft.mirror else ("Left", "Right")
        m_left.label.setText(inside)
        m_right.label.setText(outside)

    def set_mirror(on: bool) -> None:
        draft.mirror = on
        sync_mirror_labels()
        redraw_preview()

    mirror_check.toggled.connect(set_mirror)
    sync_mirror_labels()

    margin_presets = QWidget()
    margin_presets.setObjectName("sw-pl-presets")
    presets_lay = QHBoxLayout(margin_presets)
    presets_lay.setContentsMargins(0, 0, 0, 0)
    presets_lay.setSpacing(6)
    margin_chips: dict[str, QPushButton] = {}
    for key, preset in MARGINS.items():
        chip = QPushButton(key)
        chip.setObjectName("sw-pl-chip")
        _stamp_button(chip, theme, primary=False, font_px=_CHIP_FONT_PX)
        chip.clicked.connect(lambda _c=False, m=preset: apply_margin_preset(m))
        presets_lay.addWidget(chip)
        margin_chips[key] = chip
    presets_lay.addStretch(1)
    margins_lay.addWidget(margin_presets)
    margins_lay.addWidget(_row_of(_m_left_host, _m_right_host))
    margins_lay.addWidget(_row_of(_relabel(m_top, "Top"), _relabel(m_bottom, "Bottom")))
    margins_lay.addWidget(_row_of(_relabel(m_gutter, "Gutter"), mirror_check))

    # ---- Columns tab ----------------------------------------------------------
    columns_pane, columns_lay = add_tab("columns", "Columns")
    count_in = QLineEdit(
        str(draft.columns.count) if draft.columns is not None else "1"
    )
    count_in.setAccessibleName("Number of columns")
    count_in.setFixedHeight(30)  
    equal_check = QCheckBox("Equal column width")
    equal_check.setObjectName("sw-pl-check")
    _stamp_check(equal_check, theme)
    sep_check = QCheckBox("Line between columns")
    sep_check.setObjectName("sw-pl-check")
    _stamp_check(sep_check, theme)
    gap_host = QWidget()
    gap_lay = QVBoxLayout(gap_host)
    gap_lay.setContentsMargins(0, 0, 0, 0)
    gap_lay.setSpacing(0)
    cols_host = QWidget()
    cols_host.setObjectName("sw-pl-cols")
    cols_lay = QVBoxLayout(cols_host)
    cols_lay.setContentsMargins(0, 0, 0, 0)
    cols_lay.setSpacing(6)

    def rebuild_columns() -> None:
        """Rebuild the count/equal/sep-driven column field set."""
        raw = _parse_number(count_in.text())
        value = raw if (math.isfinite(raw) and raw != 0.0) else 1.0
        count = max(1, min(6, int(value)))
        _empty_children(gap_host)
        _empty_children(cols_host)
        if count <= 1:
            draft.columns = None
            return
        if equal_check.isChecked():
            gap = draft.columns.gap_px if draft.columns is not None else 24.0
            gap_num = make_num(gap, draft.set_gap)
            gap_lay.addWidget(_relabel(gap_num, "Spacing between columns"))
            draft.columns = ColumnsSpec(
                count=count, gap_px=gap, sep=sep_check.isChecked()
            )
            return
        # Per-column widths, seeded from an even content split.
        m = draft.margin
        content_w = draft.page_width_px - m.left - m.right
        existing = draft.columns.cols if draft.columns is not None else None
        if existing is not None and len(existing) == count:
            entries = tuple(replace(c) for c in existing)
        else:
            unit_w = float(_round_half_up((content_w - (count - 1) * 24.0) / count))
            entries = tuple(
                ColumnEntry(width_px=unit_w, space_after_px=24.0) for _ in range(count)
            )
        draft.columns = ColumnsSpec(
            count=count, gap_px=24.0, sep=sep_check.isChecked(), cols=entries
        )
        for i in range(count):
            w_num = make_num(
                entries[i].width_px, partial(draft.set_column, i, width=True)
            )
            s_num = make_num(
                entries[i].space_after_px, partial(draft.set_column, i, width=False)
            )
            if i < count - 1:
                cols_lay.addWidget(
                    _row_of(
                        _relabel(w_num, f"Col {i + 1} width"),
                        _relabel(s_num, f"Col {i + 1} spacing"),
                    )
                )
            else:
                cols_lay.addWidget(_relabel(w_num, f"Col {i + 1} width"))

    def on_count(_text: str) -> None:
        """Rebuild the column fields when the count changes."""
        rebuild_columns()
        redraw_preview()

    def on_equal(_checked: bool) -> None:
        """Rebuild the column fields when the equal-width flag flips."""
        rebuild_columns()
        redraw_preview()

    def on_sep(_checked: bool) -> None:
        """Only the sep flag flips; the fields stay."""
        if draft.columns is not None:
            draft.columns = replace(draft.columns, sep=sep_check.isChecked())
        redraw_preview()

    equal_check.setChecked(draft.columns is None or draft.columns.cols is None)
    sep_check.setChecked(draft.columns is not None and bool(draft.columns.sep))
    count_in.textChanged.connect(on_count)
    equal_check.toggled.connect(on_equal)
    sep_check.toggled.connect(on_sep)
    columns_lay.addWidget(_labelled("Number of columns", count_in, theme=theme))
    columns_lay.addWidget(equal_check)
    columns_lay.addWidget(gap_host)
    columns_lay.addWidget(cols_host)
    columns_lay.addWidget(sep_check)

    # ---- Layout tab -----------------------------------------------------------
    layout_pane, layout_lay = add_tab("layout", "Layout")

    def on_header(px: float) -> None:
        """Record the header distance in the draft."""
        draft.header_distance_px = px

    def on_footer(px: float) -> None:
        """Record the footer distance in the draft."""
        draft.footer_distance_px = px

    header_num = make_num(
        draft.header_distance_px if draft.header_distance_px is not None else 48.0,
        on_header,
    )
    footer_num = make_num(
        draft.footer_distance_px if draft.footer_distance_px is not None else 48.0,
        on_footer,
    )
    start_in = QLineEdit()
    start_in.setAccessibleName("Start page number at")
    start_in.setFixedHeight(30)
    start_in.setPlaceholderText("continue")
    start_in.setText(
        "" if draft.page_number_start is None else str(draft.page_number_start)
    )

    def on_start(_text: str) -> None:
        """``""`` means "continue", otherwise a non-negative count."""
        text = start_in.text().strip()
        if text == "":
            draft.page_number_start = None
            return
        raw = _parse_number(text)
        draft.page_number_start = max(0, int(raw)) if math.isfinite(raw) else 0

    start_in.textChanged.connect(on_start)

    sec = editor.get_document().section
    first_check = QCheckBox("Different first page")
    first_check.setObjectName("sw-pl-check")
    _stamp_check(first_check, theme)
    even_check = QCheckBox("Different odd & even pages")
    even_check.setObjectName("sw-pl-check")
    _stamp_check(even_check, theme)
    first_check.setChecked(sec.header_first is not None or sec.footer_first is not None)
    even_check.setChecked(sec.header_even is not None or sec.footer_even is not None)

    def on_first(on: bool) -> None:
        """Dispatch the "first" band variant change immediately."""
        editor.dispatch(set_band_variant_enabled("first", on))

    def on_even(on: bool) -> None:
        """Dispatch the "even" band variant change immediately."""
        editor.dispatch(set_band_variant_enabled("even", on))

    first_check.toggled.connect(on_first)
    even_check.toggled.connect(on_even)

    # The section break: nextPage (default) / evenPage / oddPage.
    section_start_sel = QComboBox()
    for value, text in (
        ("nextPage", "New page"),
        ("evenPage", "Even page"),
        ("oddPage", "Odd page"),
    ):
        section_start_sel.addItem(text, value)
    _set_combo(section_start_sel, draft.break_type or "nextPage")

    def on_section_start(_index: int) -> None:
        """Store the chosen section break type in the draft."""
        draft.break_type = cast(SectionBreakType, section_start_sel.currentData())

    section_start_sel.currentIndexChanged.connect(on_section_start)

    # Line numbering: an on/off toggle revealing four sub-controls.
    line_num_check = QCheckBox("Line numbering")
    line_num_check.setObjectName("sw-pl-check")
    _stamp_check(line_num_check, theme)
    line_num_check.setChecked(draft.line_numbering is not None)
    ln_count_by = QLineEdit(
        str(draft.line_numbering.count_by)
        if draft.line_numbering is not None and draft.line_numbering.count_by is not None
        else "1"
    )
    ln_count_by.setAccessibleName("Count by")
    ln_count_by.setFixedHeight(30)
    ln_start = QLineEdit(
        str(draft.line_numbering.start)
        if draft.line_numbering is not None and draft.line_numbering.start is not None
        else "1"
    )
    ln_start.setAccessibleName("Start at")
    ln_start.setFixedHeight(30)
    ln_restart_sel = QComboBox()
    for value, text in (
        ("newPage", "Each page"),
        ("newSection", "Each section"),
        ("continuous", "Continuous"),
    ):
        ln_restart_sel.addItem(text, value)
    _set_combo(
        ln_restart_sel,
        (
            draft.line_numbering.restart
            if draft.line_numbering is not None and draft.line_numbering.restart is not None
            else "newPage"
        ),
    )

    def on_ln_distance(px: float) -> None:
        """Re-sync the line numbering after the distance changed."""
        sync_line_numbering()

    ln_distance = make_num(
        (
            draft.line_numbering.distance_px
            if draft.line_numbering is not None and draft.line_numbering.distance_px is not None
            else 0.0
        ),
        on_ln_distance,
        0.0,
    )
    ln_detail = QWidget()
    ln_detail.setObjectName("sw-pl-cols")
    ln_lay = QVBoxLayout(ln_detail)
    ln_lay.setContentsMargins(0, 0, 0, 0)
    ln_lay.setSpacing(6)
    ln_lay.addWidget(
        _row_of(
            _labelled("Count by", ln_count_by, theme=theme),
            _labelled("Start at", ln_start, theme=theme),
        )
    )
    ln_lay.addWidget(
        _row_of(
            _labelled("Restart", ln_restart_sel, theme=theme),
            _relabel(ln_distance, "Distance from text"),
        )
    )

    # Vertical alignment: the section's page-level w:vAlign.
    valign_sel = QComboBox()
    for text, value in (
        ("Top", "top"),
        ("Center", "center"),
        ("Justified", "both"),
        ("Bottom", "bottom"),
    ):
        valign_sel.addItem(text, value)
    _set_combo(valign_sel, draft.valign or "top")

    def on_valign(_index: int) -> None:
        """Store the chosen page vertical alignment in the draft."""
        draft.valign = cast(str, valign_sel.currentData())

    valign_sel.currentIndexChanged.connect(on_valign)

    def sync_line_numbering() -> None:
        """Rebuild ``draft.line_numbering`` from the four controls."""
        if not line_num_check.isChecked():
            draft.line_numbering = None
            ln_detail.hide()
            hug()
            return
        ln_detail.show()
        raw_count = _parse_number(ln_count_by.text())
        count_val = raw_count if (math.isfinite(raw_count) and raw_count != 0.0) else 1.0
        count_by = max(1, math.floor(count_val))
        raw_start = _parse_number(ln_start.text())
        start = max(0, math.floor(raw_start)) if math.isfinite(raw_start) else 1
        restart = cast(
            Literal["continuous", "newPage", "newSection"], ln_restart_sel.currentData()
        )
        dist = ln_distance.px
        draft.line_numbering = LineNumbering(
            count_by=count_by if count_by != 1 else None,
            start=start if start != 1 else None,
            restart=None if restart == "newPage" else restart,
            distance_px=dist if dist > 0 else None,
        )
        hug()

    ln_detail.setVisible(line_num_check.isChecked())
    line_num_check.toggled.connect(sync_line_numbering)
    ln_count_by.textChanged.connect(lambda _t="": sync_line_numbering())
    ln_start.textChanged.connect(lambda _t="": sync_line_numbering())
    ln_restart_sel.currentIndexChanged.connect(lambda _i: sync_line_numbering())
    layout_lay.addWidget(
        _row_of(_relabel(header_num, "Header from top"), _relabel(footer_num, "Footer from bottom"))
    )
    layout_lay.addWidget(_labelled("Start page number at", start_in, theme=theme))
    layout_lay.addWidget(_labelled("Section start", section_start_sel, theme=theme))
    layout_lay.addWidget(first_check)
    layout_lay.addWidget(even_check)
    layout_lay.addWidget(line_num_check)
    layout_lay.addWidget(ln_detail)
    layout_lay.addWidget(_labelled("Vertical alignment", valign_sel, theme=theme))

    # ---- Background tab: page color + page borders ----------------------------
    bg_pane, bg_lay = add_tab("background", "Background")
    color_check = QCheckBox("Page color")
    color_check.setObjectName("sw-pl-check")
    _stamp_check(color_check, theme)
    color_input = ColorButton(draft.page_color_hex or "#ffffff")
    color_input.setFixedSize(60, 30)  
    color_check.setChecked(draft.page_color_hex is not None)

    def on_color() -> None:
        """The checkbox decides between the value and ``None``."""
        draft.page_color_hex = color_input.value() if color_check.isChecked() else None
        redraw_preview()

    color_check.toggled.connect(lambda _on=False: on_color())
    color_input.colorChanged.connect(lambda _v="": on_color())

    border_check = QCheckBox("Page border")
    border_check.setObjectName("sw-pl-check")
    _stamp_check(border_check, theme)
    border_style_sel = QComboBox()
    for style in BORDER_STYLES:
        border_style_sel.addItem(style[:1].upper() + style[1:], style)

    def update_borders(_px: float = 0.0) -> None:
        """Rebuild the uniform four-edge box (or clear it).

        ``_px`` is ignored: the width is read back from the field.
        """
        del _px
        if not border_check.isChecked():
            draft.page_borders = None
        else:
            style_value = border_style_sel.currentData()
            style = (
                cast(PageBorderStyle, style_value) if style_value in BORDER_STYLES else "single"
            )  
            edge = PageBorderEdge(
                style=style,
                width_px=border_width_num.px,
                color=str(border_color.value()),
            )
            offset = cast(
                Literal["page", "text"], offset_sel.currentData() or "page"
            )
            draft.page_borders = PageBorders(
                offset_from=offset,
                top=replace(edge),
                right=replace(edge),
                bottom=replace(edge),
                left=replace(edge),
            )
        redraw_preview()

    border_width_num = make_num(
        (
            draft.page_borders.top.width_px
            if draft.page_borders is not None and draft.page_borders.top is not None
            else 1.0
        ),
        update_borders,
        0.0,
    )
    border_color = ColorButton(
        draft.page_borders.top.color
        if draft.page_borders is not None and draft.page_borders.top is not None
        else "#000000"
    )
    border_color.setFixedSize(60, 30)  
    offset_sel = QComboBox()
    offset_sel.addItem("From page edge", "page")
    offset_sel.addItem("From text", "text")
    _set_combo(
        offset_sel,
        (
            draft.page_borders.offset_from
            if draft.page_borders is not None and draft.page_borders.offset_from is not None
            else "page"
        ),
    )
    border_check.setChecked(draft.page_borders is not None)
    if draft.page_borders is not None and draft.page_borders.top is not None:
        _set_combo(border_style_sel, draft.page_borders.top.style)  
    border_style_sel.currentIndexChanged.connect(lambda _i: update_borders())
    border_color.colorChanged.connect(lambda _v="": update_borders())
    offset_sel.currentIndexChanged.connect(lambda _i: update_borders())
    border_check.toggled.connect(lambda _on=False: update_borders())
    bg_lay.addWidget(color_check)
    bg_lay.addWidget(_labelled("Color", color_input, theme=theme))
    bg_lay.addWidget(border_check)
    bg_lay.addWidget(
        _row_of(
            _labelled("Style", border_style_sel, theme=theme),
            _relabel(border_width_num, "Width"),
        )
    )
    bg_lay.addWidget(
        _row_of(
            _labelled("Color", border_color, theme=theme),
            _labelled("Measure", offset_sel, theme=theme),
        )
    )

    # ---- unit toggle ----------------------------------------------------------
    def on_unit(_index: int) -> None:
        """Re-render every bound field in the new unit."""
        nonlocal unit
        unit = cast(LengthUnit, unit_sel.currentData())
        for nf in num_fields:
            nf.refresh_unit()

    unit_sel.currentIndexChanged.connect(on_unit)

    # ---- footer - the shell's leading stretch plays the spacer's role -------
    cancel = QPushButton("Cancel")
    cancel.setObjectName("sw-pl-btn")
    _stamp_button(cancel, theme, primary=False, font_px=_BTN_FONT_PX)
    cancel.setFixedHeight(30)
    apply_btn = QPushButton("Apply to this section")
    apply_btn.setObjectName("sw-pl-btn")
    apply_btn.setProperty("primary", True)
    _stamp_button(apply_btn, theme, primary=True, font_px=_BTN_FONT_PX)
    apply_btn.setFixedHeight(30)
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(apply_btn)

    body_row = QHBoxLayout()
    body_row.setContentsMargins(0, 0, 0, 0)
    body_row.setSpacing(0)
    body_row.addWidget(main_col, 1)
    body_row.addWidget(right)
    shell.body_layout.addLayout(body_row)
    reflow_tabs()

    # ---- init order -----------------------------------------------------------
    rebuild_columns()
    sync_orient()
    _set_combo(size_sel, _preset_name(draft))
    select_tab("page")
    shell.show()  # Qt builds hidden, show reveals the window
    hug()  
    redraw_preview()  

    # ---- lifecycle ------------------------------------------------------------
    def build_geometry() -> SectionGeometry:
        return SectionGeometry(
            page_width_px=draft.page_width_px,
            page_height_px=draft.page_height_px,
            margin_px=replace(draft.margin),
            columns=_copy_columns(draft.columns),
            page_number_start=draft.page_number_start,
            header_distance_px=draft.header_distance_px,
            footer_distance_px=draft.footer_distance_px,
            page_color_hex=draft.page_color_hex,
            page_borders=(
                _clone_borders(draft.page_borders) if draft.page_borders is not None else None
            ),
            # "New page" is the default, stored as None.
            break_type=(
                draft.break_type
                if draft.break_type is not None and draft.break_type != "nextPage"
                else None
            ),
            line_numbering=(
                replace(draft.line_numbering) if draft.line_numbering is not None else None
            ),
            gutter_px=draft.gutter,
            valign=draft.valign,
        )

    def apply_clicked() -> None:
        """Dispatch the page setup, close, and hand focus back to the editor."""
        editor.dispatch(
            apply_page_setup(build_geometry(), mirror_margins=draft.mirror)
        )
        shell.close()
        editor.focus()

    cancel.clicked.connect(shell.close)
    apply_btn.clicked.connect(apply_clicked)

    return PageLayoutHandle(
        shell=shell,
        widgets=PageLayoutWidgets(
            unit_sel=unit_sel,
            tabs=tabs,
            panes=panes,
            size_sel=size_sel,
            orient_sel=orient_sel,
            width_num=width_num,
            height_num=height_num,
            margin_nums={
                "top": m_top,
                "bottom": m_bottom,
                "left": m_left,
                "right": m_right,
            },
            margin_chips=margin_chips,
            mirror_check=mirror_check,
            gutter_num=m_gutter,
            count_in=count_in,
            equal_check=equal_check,
            sep_check=sep_check,
            gap_host=gap_host,
            cols_host=cols_host,
            header_num=header_num,
            footer_num=footer_num,
            start_in=start_in,
            section_start_sel=section_start_sel,
            valign_sel=valign_sel,
            first_check=first_check,
            even_check=even_check,
            line_num_check=line_num_check,
            ln_count_by=ln_count_by,
            ln_start=ln_start,
            ln_restart_sel=ln_restart_sel,
            ln_distance=ln_distance,
            ln_detail=ln_detail,
            color_check=color_check,
            color_input=color_input,
            border_check=border_check,
            border_style_sel=border_style_sel,
            border_width_num=border_width_num,
            border_color=border_color,
            offset_sel=offset_sel,
            prev_ttl=prev_ttl,
            prev_host=prev_host,
            preview=preview,
            cancel=cancel,
            apply=apply_btn,
        ),
        build_geometry=build_geometry,
    )
