# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML's "Paragraph" dialog for the caret paragraph(s): it gathers every control and commits
ONE patch on OK, so the whole change is a single undo step. The border-spec UI (colour /
width / style + per-edge toggles) mirrors the table Borders & Shading panel."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, Literal

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.layout.paint_style import PARA_BORDER_PAD_PX
from solidwriting.model.document import CellBorder, ParaBorders
from solidwriting.ui.dialog_shell import (
    ColorButton,
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_size,
)
from solidwriting.ui.mobile_sheet import is_mobile_viewport
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    theme_pick,
)
from solidwriting.ui.ui_tokens import (
    accent_button_hover_palette,
    accent_button_palette,
    tokens_for,
)

__all__ = [
    "EDGES",
    "EDGE_LABEL",
    "STYLES",
    "Edge",
    "LineSpacingRule",
    "ParagraphDialogCallbacks",
    "ParagraphDialogHandle",
    "ParagraphDialogInit",
    "ParaBorderStyle",
    "VerticalTextAlign",
    "border_line_style",
    "show_paragraph_dialog",
    "to_hex_color",
]

#: Row-label and edge/flag ink, per theme.
_ROW_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}
_EDGE_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}

#: The number-field/select ground, ink and border, per theme.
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

#: The section-title ink and section frame border, per theme.
_SECTION_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}
_SECTION_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}

#: Button ground, ink, border and hover ground, per theme.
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

#: Primary button ground, border, ink and hover ground, per theme.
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

ParaBorderStyle = Literal["single", "double", "dashed", "dotted"]

LineSpacingRule = Literal["auto", "exact", "atLeast"]

VerticalTextAlign = Literal["baseline", "top", "center", "bottom"]

Edge = Literal["top", "right", "bottom", "left", "between"]
EDGES: Final[tuple[Edge, ...]] = ("top", "right", "bottom", "left", "between")

EDGE_LABEL: Final[dict[Edge, str]] = {
    "top": "Top",
    "right": "Right",
    "bottom": "Bottom",
    "left": "Left",
    "between": "Between",
}

STYLES: Final[tuple[ParaBorderStyle, ...]] = ("single", "double", "dashed", "dotted")

_FLAGS: Final[tuple[tuple[str, str], ...]] = (
    ("contextual_spacing", "Contextual spacing"),
    ("widow_control", "Widow/orphan control"),
    ("mirror_indents", "Mirror indents"),
    ("suppress_line_numbers", "Suppress line numbers"),
    ("adjust_right_ind", "Adjust right indent"),
)


def to_hex_color(raw: str) -> str:
    """Normalise a colour to lowercase ``#rrggbb``; anything else becomes ``#000000``.

    The input is matched untrimmed, so a padded string falls through to black.
    """
    c = raw
    if len(c) == 7 and c[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in c[1:]):
        return c.lower()
    if len(c) == 4 and c[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in c[1:]):
        r, g, b = c[1], c[2], c[3]
        return f"#{r}{r}{g}{g}{b}{b}".lower()
    return "#000000"


def border_line_style(s: ParaBorderStyle) -> str:
    """Map a paragraph border style to a Qt border keyword."""
    if s == "double":
        return "double"
    if s == "dashed":
        return "dashed"
    if s == "dotted":
        return "dotted"
    return "solid"


def _fmt(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _round_half_up(value: float) -> int:
    """Round to the nearest integer with halves going up."""
    return math.floor(value + 0.5)


def _finite_positive(text: str) -> float | None:
    """Parse a finite ``> 0`` number, else ``None`` (the key is skipped).

    Blank/invalid/non-finite/non-positive input reads back as ``None``.
    """
    t = text.strip()
    if t == "":
        return None  # a blank reads as 0 - fails the > 0 guard anyway
    try:
        v = float(t)
    except ValueError:
        return None  # non-numeric text is NaN
    if not math.isfinite(v) or v <= 0:
        return None
    return v


def _num_seed(value: float | None, fallback: float) -> str:
    """Seed a spin box with ``value``, or ``fallback`` when the value is zero or missing."""
    return _fmt(value if value else fallback)


@dataclass(frozen=True, slots=True)
class ParagraphDialogInit:
    """Values that seed the paragraph dialog from the current paragraph-style patch."""

    borders: ParaBorders | None
    shading: str | None
    contextual_spacing: bool
    line_rule: LineSpacingRule
    #: Multiplier used when the rule is "auto".
    line_height: float
    #: Fixed line height in px for "exact"/"atLeast".
    line_height_px: float
    widow_control: bool
    text_alignment: VerticalTextAlign
    mirror_indents: bool
    suppress_line_numbers: bool
    adjust_right_ind: bool


@dataclass(frozen=True, slots=True)
class ParagraphDialogCallbacks:

    #: Commit the gathered settings as one undoable paragraph-style patch.
    apply: Callable[[dict[str, Any]], None]
    #: Optional hook to open the native Tabs dialog from the Paragraph footer.
    open_tabs: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True)
class ParagraphDialogHandle:

    shell: DialogShell
    color_btn: ColorButton
    width_in: QLineEdit
    style_sel: QComboBox
    preview_box: QFrame
    edge_boxes: dict[Edge, QCheckBox]
    fill_toggle: QCheckBox
    fill_btn: ColorButton
    rule_sel: QComboBox
    mult_in: QLineEdit
    px_in: QLineEdit
    mult_lab: QWidget
    px_lab: QWidget
    va_sel: QComboBox
    flags: dict[str, QCheckBox]
    cancel: QPushButton
    ok: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close (the shell's close-once callable)."""
        self.shell.close()


class _BorderFrame(QFrame):
    """A frame that paints its own border spec.
    Stores ``width_px``/``style``/``color`` and repaints them with a
    :class:`PySide6.QtGui.QPainter` pen; ``ground`` optionally fills the
    frame first (the preview wrap's own background), and ``radius_px``
    rounds both the fill and the border. ``border_spec`` exposes the
    ``"<w>px <style> <hex>"`` string the old widget sheet carried."""

    def __init__(
        self,
        *,
        width_px: float,
        style: str,
        color: str,
        ground: str | None = None,
        radius_px: int = 0,
    ) -> None:
        super().__init__()
        self._width_px = width_px
        self._style = style
        self._color = color
        self._ground = ground
        self._radius_px = radius_px

    @property
    def border_spec(self) -> str:
        """The border spec as ``"<w>px <style> <hex>"`` (integral w, no ``.0``)."""
        return f"{_fmt(self._width_px)}px {self._style} {self._color}"

    def set_border(self, width_px: float, style: str, color: str) -> None:
        """Repaint with a new live spec (the preview refresh path)."""
        self._width_px = width_px
        self._style = style
        self._color = color
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        painter = QPainter(self)
        if self._ground is not None:
            painter.fillPath(self._path(0.0), QColor(self._ground))
        pen = self._pen()
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self._path(pen.widthF() / 2.0))
        if self._style == "double":
            # The inner hairline of the double rule: one full width in from
            # the edge, leaving the gap a double border has between lines.
            painter.drawPath(self._path(max(1.0, self._width_px - 0.5)))

    def _path(self, inset: float) -> QPainterPath:
        """The rounded border rect inset by ``inset`` px on every side."""
        path = QPainterPath()
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        path.addRoundedRect(rect, float(self._radius_px), float(self._radius_px))
        return path

    def _pen(self) -> QPen:
        pen = QPen(QColor(self._color))
        if self._style == "dashed":
            pen.setStyle(Qt.PenStyle.DashLine)
        elif self._style == "dotted":
            pen.setStyle(Qt.PenStyle.DotLine)
        if self._style == "double":
            # A double rule is two concentric hairlines a couple of px apart -
            # the closest pen form of the line/gap/line double border.
            pen.setWidthF(1.0)
        else:
            pen.setWidthF(max(1.0, self._width_px))
        return pen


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
            self._widget.setAutoFillBackground(False)
            return False
        return False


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


def _button_palette(theme: ThemeName, *, primary: bool) -> QPalette:
    """One foot button: the regular button or its primary twin."""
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


def _piece(label_text: str, control: QWidget, theme: ThemeName) -> QWidget:
    """An intermediate label+control row wearing the row
    label ink."""
    piece = QWidget()
    lay = QHBoxLayout(piece)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)  # the label/control gap
    lab = QLabel(label_text)
    lab.setPalette(_label_palette(theme, _ROW_LABEL_TEXT))
    lay.addWidget(lab)
    lay.addWidget(control)
    return piece


def _row(*pieces: QWidget, vertical: bool = False) -> QWidget:
    row = QWidget()
    row.setObjectName("sw-pdlg-row")
    if vertical:
        lay_v = QVBoxLayout(row)
        lay_v.setContentsMargins(0, 0, 0, 0)
        lay_v.setSpacing(14)  # the row gap
        for piece in pieces:
            lay_v.addWidget(piece)
        lay_v.addStretch(1)
        return row
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(14)  # the row gap
    for piece in pieces:
        lay.addWidget(piece)
    lay.addStretch(1)
    return row


def _section(title: str, *, theme: ThemeName = "light") -> tuple[QGroupBox, QVBoxLayout]:
    """(L-6c) - the native :class:`QGroupBox` section, themed by
    palette: the title ink rides ``WindowText`` and the frame border the
    ``Light``/``Dark`` roles (where a Qt style reads a frame edge from)."""
    sec = QGroupBox(title)
    lay = QVBoxLayout(sec)
    lay.setContentsMargins(8, 4, 8, 8)
    lay.setSpacing(8)  # the title/row and row/row gaps
    sec.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.WindowText: theme_pick(_SECTION_TEXT, theme),
                QPalette.ColorRole.Light: theme_pick(_SECTION_BORDER, theme),
                QPalette.ColorRole.Mid: theme_pick(_SECTION_BORDER, theme),
                QPalette.ColorRole.Dark: theme_pick(_SECTION_BORDER, theme),
            },
        )
    )
    return (sec, lay)


def _check_row(text: str, checked: bool, theme: ThemeName) -> QCheckBox:
    box = QCheckBox(text)
    box.setChecked(checked)
    box.setPalette(_label_palette(theme, _EDGE_LABEL_TEXT))
    return box


def show_paragraph_dialog(
    init: ParagraphDialogInit,
    cb: ParagraphDialogCallbacks,
    *,
    theme: ThemeName = "light",
) -> ParagraphDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-pdlg",
            title="Paragraph",
            width=440,  # panel width
            body_gap=16,  # the body gap
            head_gap=10,  # the head gap
            theme=theme,
            mobile_fullscreen=True,
        )
    )
    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)  # the panel font
    shell.dialog.setFont(panel_font)
    view_w, view_h = dialog_viewport_size(shell.dialog)
    compact = is_mobile_viewport(view_w, view_h, shell.dialog) or (0 < view_w < 500)

    # ---- Borders spec -------------------------------------------------------
    # Seed from whichever edge exists, else a 1px black single line.
    seed: CellBorder | None = None
    if init.borders is not None:
        for e in EDGES:
            cand = getattr(init.borders, e)
            if cand is not None:
                seed = cand
                break
    color: str = seed.color if seed is not None else "#000000"
    width_px: float = seed.width_px if seed is not None else 1.0
    style_name: ParaBorderStyle = (
        seed.style if seed is not None and seed.style is not None else "single"
    )

    b_sec, b_lay = _section("Borders", theme=theme)

    color_btn = ColorButton(to_hex_color(color))
    color_btn.setObjectName("sw-pdlg-swatch")
    color_btn.setFixedSize(28, 28)  # the swatch size
    color_btn.setPalette(_field_palette(theme))  # the swatch border
    width_in = QLineEdit(_fmt(width_px))  
    width_in.setAccessibleName("Width (px)")
    width_in.setFixedSize(56, 28)  # the field size
    width_in.setPalette(_field_palette(theme))
    style_sel = QComboBox()
    for s in STYLES:  # option text is capitalised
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
    preview_wrap.setObjectName("sw-pdlg-preview")
    preview_wrap.setFixedSize(104, 56)  # the preview size
    preview_lay = QHBoxLayout(preview_wrap)
    preview_lay.setContentsMargins(0, 0, 0, 0)
    preview_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    preview_box = _BorderFrame(width_px=width_px, style="solid", color=color)
    preview_box.setObjectName("box")
    preview_box.setFixedSize(78, 34)  # the box size
    preview_lay.addWidget(preview_box)

    def refresh_preview() -> None:
        """Repaint the live border preview."""
        preview_box.set_border(
            max(1.0, width_px), border_line_style(style_name), color
        )

    def on_color(value: str) -> None:
        """The swatch edits the live ``color`` state."""
        nonlocal color
        color = value
        refresh_preview()

    def on_width_edited() -> None:
        """Accept only finite ``> 0``, then normalize + refresh."""
        nonlocal width_px
        v = _finite_positive(width_in.text())
        if v is not None:
            width_px = v
        refresh_preview()

    def on_width_finished() -> None:
        """Rewrite the field when the entry was rejected."""
        if _finite_positive(width_in.text()) is None:
            width_in.setText(_fmt(width_px))

    def on_style(_index: int) -> None:
        """The select drives the live spec."""
        nonlocal style_name
        data = style_sel.currentData()
        style_name = data if isinstance(data, str) and data in STYLES else "single"
        refresh_preview()

    color_btn.colorChanged.connect(on_color)
    width_in.textChanged.connect(lambda _t: on_width_edited())
    width_in.editingFinished.connect(on_width_finished)
    style_sel.currentIndexChanged.connect(on_style)

    spec = _row(  # colour, width, style, preview
        _piece("Color", color_btn, theme),
        _piece("Width (px)", width_in, theme),
        _piece("Style", style_sel, theme),
        preview_wrap,
        vertical=compact,
    )
    refresh_preview()

    # ---- Per-edge toggles ---------------------------------------------------
    edge_row = QWidget()
    edge_row.setObjectName("sw-pdlg-edges")
    edge_boxes: dict[Edge, QCheckBox] = {}
    if compact:
        edge_grid = QGridLayout(edge_row)
        edge_grid.setContentsMargins(0, 0, 0, 0)
        edge_grid.setHorizontalSpacing(14)
        edge_grid.setVerticalSpacing(6)
    else:
        edge_lay = QHBoxLayout(edge_row)
        edge_lay.setContentsMargins(0, 0, 0, 0)
        edge_lay.setSpacing(14)  # the edges gap
    for edge_idx, e in enumerate(EDGES):
        checked = init.borders is not None and getattr(init.borders, e) is not None
        box = _check_row(EDGE_LABEL[e], checked, theme)
        edge_boxes[e] = box
        if compact:
            edge_grid.addWidget(box, edge_idx // 2, edge_idx % 2)
        else:
            edge_lay.addWidget(box)
    if compact:
        edge_grid.setColumnStretch(2, 1)
    else:
        edge_lay.addStretch(1)
    b_lay.addWidget(spec)
    b_lay.addWidget(edge_row)
    shell.body_layout.addWidget(b_sec)

    # ---- Shading ------------------------------------------------------------
    s_sec, s_lay = _section("Shading (fill)", theme=theme)
    fill_toggle = _check_row("Fill", init.shading is not None, theme)
    # Row-tinted checkbox: the Fill toggle lives in a ``sw-pdlg-row``, whose
    # label ink is the row one (the dialog design matched QCheckBox there too).
    fill_toggle.setPalette(_label_palette(theme, _ROW_LABEL_TEXT))
    # Keep the ORIGINAL shading string until the swatch is edited.
    shading: str | None = init.shading
    fill_btn = ColorButton(to_hex_color(init.shading if init.shading else "#ffff00"))
    fill_btn.setObjectName("sw-pdlg-swatch")
    fill_btn.setFixedSize(28, 28)  # the swatch size
    fill_btn.setPalette(_field_palette(theme))  # the swatch border

    def _on_fill_color(value: str) -> None:
        nonlocal shading
        shading = value

    fill_btn.colorChanged.connect(_on_fill_color)

    s_row = QWidget()
    s_row.setObjectName("sw-pdlg-row")
    s_lay_row = QHBoxLayout(s_row)
    s_lay_row.setContentsMargins(0, 0, 0, 0)
    s_lay_row.setSpacing(14)
    s_lay_row.addWidget(fill_toggle)
    s_lay_row.addWidget(fill_btn)
    s_lay_row.addStretch(1)
    s_lay.addWidget(s_row)
    shell.body_layout.addWidget(s_sec)

    # ---- Spacing + flags ----------------------------------------------------
    o_sec, o_lay = _section("Spacing && line breaks", theme=theme)

    rule_sel = QComboBox()
    for value, lbl in (("auto", "Multiple"), ("atLeast", "At least"), ("exact", "Exactly")):
        rule_sel.addItem(lbl, value)
    rule_sel.setCurrentIndex(max(0, rule_sel.findData(init.line_rule)))
    rule_sel.setFixedHeight(28)  # the select height
    rule_sel.setPalette(_field_palette(theme))

    mult_in = QLineEdit(_num_seed(init.line_height, 1))  
    mult_in.setAccessibleName("At")
    mult_in.setFixedSize(64, 28)  # the field size
    mult_in.setPalette(_field_palette(theme))
    px_in = QLineEdit(str(_round_half_up(init.line_height_px if init.line_height_px else 16)))
    px_in.setAccessibleName("At (px)")
    px_in.setFixedSize(64, 28)  # the field size
    px_in.setPalette(_field_palette(theme))
    mult_lab = _piece("At", mult_in, theme)
    px_lab = _piece("At (px)", px_in, theme)

    def sync_rule_inputs() -> None:
        """The two numeric fields swap by rule."""
        auto = rule_sel.currentData() == "auto"
        mult_lab.setVisible(auto)
        px_lab.setVisible(not auto)

    rule_sel.currentIndexChanged.connect(lambda _i: sync_rule_inputs())
    ls_row = _row(
        _piece("Line spacing", rule_sel, theme),
        mult_lab,
        px_lab,
        vertical=compact,
    )
    sync_rule_inputs()

    va_sel = QComboBox()
    for value, lbl in (
        ("baseline", "Baseline"),
        ("top", "Top"),
        ("center", "Center"),
        ("bottom", "Bottom"),
    ):
        va_sel.addItem(lbl, value)
    va_sel.setCurrentIndex(max(0, va_sel.findData(init.text_alignment)))
    va_sel.setFixedHeight(28)  # the select height
    va_sel.setPalette(_field_palette(theme))
    va_row = _row(_piece("Vertical alignment", va_sel, theme))
    va_sel.setMinimumWidth(0)

    flag_row = QWidget()
    flag_row.setObjectName("sw-pdlg-edges")
    flag_lay = QGridLayout(flag_row)
    flag_lay.setContentsMargins(0, 4, 0, 0)
    flag_lay.setHorizontalSpacing(18 if not compact else 10)
    flag_lay.setVerticalSpacing(6)
    flag_columns = 1 if compact else 2
    flags: dict[str, QCheckBox] = {}
    for idx, (key, label) in enumerate(_FLAGS):
        initial = {
            "contextual_spacing": init.contextual_spacing,
            "widow_control": init.widow_control,
            "mirror_indents": init.mirror_indents,
            "suppress_line_numbers": init.suppress_line_numbers,
            "adjust_right_ind": init.adjust_right_ind,
        }[key]
        box = _check_row(label, initial, theme)
        flags[key] = box
        flag_lay.addWidget(box, idx // flag_columns, idx % flag_columns)

    o_lay.addWidget(ls_row)
    o_lay.addWidget(va_row)
    o_lay.addWidget(flag_row)
    shell.body_layout.addWidget(o_sec)

    # ---- Footer -------------------------------------------------------------
    cancel = QPushButton("Cancel")
    ok = QPushButton("OK")
    cancel.setObjectName("sw-pdlg-btn")
    ok.setObjectName("sw-pdlg-btn")
    ok.setProperty("primary", True)
    cancel.setFixedHeight(30)  # the button height
    ok.setFixedHeight(30)
    cancel_rest = _button_palette(theme, primary=False)
    cancel.setPalette(cancel_rest)
    cancel.setAutoFillBackground(True)
    _HoverSwap(cancel, cancel_rest, _button_hover_palette(theme, primary=False))
    ok_rest = _button_palette(theme, primary=True)
    ok.setPalette(ok_rest)
    ok.setAutoFillBackground(True)
    _HoverSwap(ok, ok_rest, _button_hover_palette(theme, primary=True))
    if cb.open_tabs is not None:
        tabs_btn = QPushButton("Tabs...")
        tabs_btn.setObjectName("sw-pdlg-btn")
        tabs_btn.setFixedHeight(30)
        tabs_rest = _button_palette(theme, primary=False)
        tabs_btn.setPalette(tabs_rest)
        tabs_btn.setAutoFillBackground(True)
        _HoverSwap(tabs_btn, tabs_rest, _button_hover_palette(theme, primary=False))
        tabs_btn.clicked.connect(cb.open_tabs)
        shell.foot_layout.addWidget(tabs_btn)
        shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(ok)
    cancel.clicked.connect(shell.close)

    def build_patch() -> dict[str, Any]:
        """The full desired paragraph state as one patch."""
        edges = {}
        for edge in EDGES:
            if not edge_boxes[edge].isChecked():
                continue
            existing = getattr(init.borders, edge) if init.borders is not None else None
            source = existing if existing is not None else seed
            edges[edge] = CellBorder(
                color=color,
                width_px=width_px,
                style=None if style_name == "single" else style_name,
                space_px=PARA_BORDER_PAD_PX if source is None else source.space_px,
            )
        patch: dict[str, Any] = {
            "borders": ParaBorders(**edges) if edges else None,
            # Keep the ORIGINAL shading string until edited; only the swatch's
            # hex overrides it, and an untouched swatch still supplies the fill
            # (the stored shading falls back to the swatch value).
            "shading": (
                (shading if shading is not None else fill_btn.value())
                if fill_toggle.isChecked()
                else None
            ),
            "contextual_spacing": flags["contextual_spacing"].isChecked(),
            "widow_control": flags["widow_control"].isChecked(),
            "mirror_indents": flags["mirror_indents"].isChecked(),
            "suppress_line_numbers": flags["suppress_line_numbers"].isChecked(),
            "adjust_right_ind": flags["adjust_right_ind"].isChecked(),
            "text_alignment": va_sel.currentData(),
        }
        rule = rule_sel.currentData()
        if rule == "auto":
            m = _finite_positive(mult_in.text())
            if m is not None:
                patch["line_height"] = m
            # An explicit clear writes None for both fixed-rule keys
            # .
            patch["line_rule"] = None
            patch["line_height_px"] = None
        else:
            patch["line_rule"] = rule
            px = _finite_positive(px_in.text())
            if px is not None:
                patch["line_height_px"] = px
        return patch

    def on_ok() -> None:
        """Apply the patch, then close."""
        cb.apply(build_patch())
        shell.close()

    ok.clicked.connect(on_ok)

    shell.show()
    return ParagraphDialogHandle(
        shell=shell,
        color_btn=color_btn,
        width_in=width_in,
        style_sel=style_sel,
        preview_box=preview_box,
        edge_boxes=edge_boxes,
        fill_toggle=fill_toggle,
        fill_btn=fill_btn,
        rule_sel=rule_sel,
        mult_in=mult_in,
        px_in=px_in,
        mult_lab=mult_lab,
        px_lab=px_lab,
        va_sel=va_sel,
        flags=flags,
        cancel=cancel,
        ok=ok,
    )
