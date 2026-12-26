# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML-style character formatting beyond the ribbon's B/I/U: caps/small-caps/ double
strikethrough, underline style+color, baseline shift, width scale letter spacing, kerning,
fit-text width, emphasis mark. Seeds from the selection's effective run style and hands a
``Partial<CharStyle>`` patch back on Apply (one undoable edit).
``UNDERLINE_STYLES``/``EMPHASIS_MARKS`` keep their value/label pairs verbatim."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.model.document import EmphasisMark, UnderlineStyle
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
from solidwriting.ui.ui_tokens import (
    accent_button_hover_palette,
    accent_button_palette,
    tokens_for,
)

__all__ = [
    "EMPHASIS_MARKS",
    "UNDERLINE_STYLES",
    "FontDialogHandle",
    "FontDialogInitial",
    "FontDialogOptions",
    "show_font_dialog",
]

#: Section-heading colour, per theme.
_SECTION_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: Checkbox and row-label text colour, per theme.
_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}

#: The number-field/select ground, text and border, per theme.
_FIELD_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_FIELD_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_FIELD_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: Button ground, text, border and hover ground, per theme.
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

#: Primary button ground, border, text and hover ground.
_PRIMARY_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_PRIMARY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}
_PRIMARY_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_hover_fill for theme in THEME_NAMES
}

#: The dialog design's font ladder, in pixels (the panel is 13px, so every
#: widget without its own size inherits that).
_PANEL_FONT_PX = 13
_SECTION_FONT_PX = 11

UNDERLINE_STYLES: Final[tuple[tuple[str, str], ...]] = (
    ("none", "(none)"),
    ("single", "Single"),
    ("double", "Double"),
    ("thick", "Thick"),
    ("dotted", "Dotted"),
    ("dash", "Dashed"),
    ("dotDash", "Dot dash"),
    ("dotDotDash", "Dot dot dash"),
    ("wave", "Wave"),
)

EMPHASIS_MARKS: Final[tuple[tuple[str, str], ...]] = (
    ("none", "(none)"),
    ("dot", "Dot (above)"),
    ("comma", "Comma (above)"),
    ("circle", "Circle (above)"),
    ("underDot", "Dot (below)"),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FontDialogInitial:

    underline: bool
    underline_style: UnderlineStyle | None
    underline_color: str | None
    caps: bool
    small_caps: bool
    double_strikethrough: bool
    position_px: float | None
    width_scale_pct: float | None
    letter_spacing_px: float | None
    kerning_min_px: float | None
    emphasis_mark: EmphasisMark | None
    outline: bool
    shadow: bool
    emboss: bool
    imprint: bool
    fit_text_px: float | None


@dataclass(frozen=True, slots=True, kw_only=True)
class FontDialogOptions:

    initial: FontDialogInitial
    on_apply: Callable[[dict[str, Any]], None]
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class FontDialogHandle:

    shell: DialogShell
    u_style: QComboBox
    u_color: ColorButton
    u_auto: QCheckBox
    u_color_row: QWidget
    pos_in: QLineEdit
    scale_in: QLineEdit
    spacing_in: QLineEdit
    kern_in: QLineEdit
    fit_in: QLineEdit
    em_sel: QComboBox
    cancel: QPushButton
    apply: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close (the shell's close-once callable)."""
        self.shell.close()


def _num_or_undef(raw: str, min_: float | None = None, max_: float | None = None) -> float | None:
    """
    Blank, non-numeric, non-finite or out-of-range input reads back as
    ``None``, which clears the key in the patch.
    """
    t = raw.strip()
    if t == "":
        return None
    try:
        n = float(t)
    except ValueError:
        return None
    if not math.isfinite(n):
        return None
    if min_ is not None and n < min_:
        return None
    if max_ is not None and n > max_:
        return None
    return int(n) if n.is_integer() else n


def _label_palette(theme: ThemeName, hexes: dict[ThemeName, str]) -> QPalette:
    """One text colour on the theme's own ground (labels fill nothing)."""
    return palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)})


def _field_palette(theme: ThemeName) -> QPalette:
    """One number field or select: ground, ink and border.
    The ground reaches ``Window``/``Base``/``Button`` (where a Qt style reads
    an edit face from), the ink the text roles, and the border the
    ``Light``/``Mid``/``Dark`` roles (where a style reads a frame edge from)."""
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
    """One footer button, primary or secondary."""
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
    """Hover fill for a footer button (ground only)."""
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

    Qt has no hover role, so the widget
    carries two palettes and swaps between them on ``Enter``/``Leave`` (the
    ``solidwriting.ui.context_menu`` row-swap shape).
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


def _checkbox(text: str, checked: bool, theme: ThemeName) -> tuple[QWidget, QCheckBox]:
    row = QWidget()
    row.setObjectName("sw-font-check")
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)  # the row gap
    box = QCheckBox()
    box.setChecked(checked)
    box.setFixedSize(16, 16)  # the input size
    lay.addWidget(box)
    lab = QLabel(text)
    lab.setPalette(_label_palette(theme, _LABEL_TEXT))  # the check colour
    lay.addWidget(lab)
    return (row, box)


def _row(label: str, widget: QWidget, theme: ThemeName, suffix: str | None = None) -> QWidget:
    r = QWidget()
    r.setObjectName("sw-font-row")
    lay = QHBoxLayout(r)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)  # the row gap
    lbl = QLabel(label)
    lbl.setObjectName("lbl")
    lbl.setFixedWidth(150)  # the label column
    lbl.setPalette(_label_palette(theme, _LABEL_TEXT))  # the label colour
    lay.addWidget(lbl)
    lay.addWidget(widget)
    if suffix:
        lay.addWidget(QLabel(suffix))
    lay.addStretch(1)
    return r


def _section(title: str, theme: ThemeName) -> tuple[QWidget, QVBoxLayout]:
    sec = QWidget()
    sec.setObjectName("sw-font-section")
    lay = QVBoxLayout(sec)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)  # the section gap
    head = QLabel(title)
    head.setObjectName("head")
    head.setPalette(_label_palette(theme, _SECTION_LABEL_TEXT))
    font = head.font()  # the ``11px`` uppercase tracked head
    font.setPixelSize(_SECTION_FONT_PX)
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 105.0)  # ``.05em``
    head.setFont(font)
    lay.addWidget(head)
    return (sec, lay)


def _seed_text(value: float | None) -> str:
    """
    An integral seed prints without the ``.0`` (``150.0`` reads
    back as ``"150"``), the way a number input renders an integral value
    (same helper shape as ``paragraph_dialog._fmt``).
    """
    if value is None:
        return ""
    return str(int(value)) if float(value).is_integer() else str(value)


def _number_input(value: float | None, theme: ThemeName) -> QLineEdit:
    edit = QLineEdit()
    edit.setText(_seed_text(value))
    edit.setFixedSize(88, 30)  # the field size
    edit.setPalette(_field_palette(theme))
    return edit


def show_font_dialog(opts: FontDialogOptions) -> FontDialogHandle:
    theme = opts.theme
    init = opts.initial
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-font",
            title="Font",
            width=560,  # panel width
            body_gap=14,  # the body gap
            theme=theme,
            mobile_fullscreen=True,
        )
    )
    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)  # the panel font
    shell.dialog.setFont(panel_font)

    # ---- Effects ------------------------------------------------------------
    effects, effects_lay = _section("Effects", theme)
    checks = QWidget()
    checks.setObjectName("sw-font-checks")
    grid = QGridLayout(checks)  
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(18)
    grid.setVerticalSpacing(6)
    caps = _checkbox("All caps", init.caps, theme)
    small = _checkbox("Small caps", init.small_caps, theme)
    dstrike = _checkbox("Double strikethrough", init.double_strikethrough, theme)
    outline = _checkbox("Outline", init.outline, theme)
    shadow = _checkbox("Shadow", init.shadow, theme)
    emboss = _checkbox("Emboss", init.emboss, theme)
    imprint = _checkbox("Engrave (imprint)", init.imprint, theme)
    for i, (row, _box) in enumerate((caps, small, dstrike, outline, shadow, emboss, imprint)):
        grid.addWidget(row, i // 2, i % 2)
    effects_lay.addWidget(checks)
    shell.body_layout.addWidget(effects)

    # ---- Underline ----------------------------------------------------------
    underline, underline_lay = _section("Underline", theme)
    u_style = QComboBox()
    for value, label in UNDERLINE_STYLES:
        u_style.addItem(label, value)
    wanted = (init.underline_style or "single") if init.underline else "none"
    u_style.setCurrentIndex(max(0, u_style.findData(wanted)))
    u_style.setFixedHeight(30)  # the select height
    u_style.setPalette(_field_palette(theme))
    underline_lay.addWidget(_row("Underline style", u_style, theme))

    u_color_row = QWidget()
    u_color_row.setObjectName("sw-font-row")
    color_lay = QHBoxLayout(u_color_row)
    color_lay.setContentsMargins(0, 0, 0, 0)
    color_lay.setSpacing(8)
    color_lbl = QLabel("Underline color")
    color_lbl.setObjectName("lbl")
    color_lbl.setFixedWidth(150)  # the label column
    color_lbl.setPalette(_label_palette(theme, _LABEL_TEXT))
    u_color = ColorButton(init.underline_color or "#000000")
    u_color.setFixedSize(42, 30)  # the swatch size
    u_auto_row, u_auto = _checkbox("Automatic", init.underline_color is None, theme)
    color_lay.addWidget(color_lbl)
    color_lay.addWidget(u_color)
    color_lay.addWidget(u_auto_row)
    color_lay.addStretch(1)
    underline_lay.addWidget(u_color_row)
    shell.body_layout.addWidget(underline)

    # ---- Spacing / position / scaling / kerning -----------------------------
    spacing, spacing_lay = _section("Spacing & position", theme)
    pos_in = _number_input(init.position_px, theme)
    scale_in = _number_input(init.width_scale_pct, theme)
    spacing_in = _number_input(init.letter_spacing_px, theme)
    kern_in = _number_input(init.kerning_min_px, theme)
    fit_in = _number_input(init.fit_text_px, theme)
    spacing_lay.addWidget(_row("Position (raise/lower)", pos_in, theme, "px"))
    spacing_lay.addWidget(_row("Scale (width)", scale_in, theme, "%"))
    spacing_lay.addWidget(_row("Character spacing", spacing_in, theme, "px"))
    spacing_lay.addWidget(_row("Kerning at/above", kern_in, theme, "px"))
    spacing_lay.addWidget(_row("Fit text width", fit_in, theme, "px"))
    shell.body_layout.addWidget(spacing)

    # ---- Emphasis mark ------------------------------------------------------
    emphasis, emphasis_lay = _section("Emphasis mark", theme)
    em_sel = QComboBox()
    for value, label in EMPHASIS_MARKS:
        em_sel.addItem(label, value)
    em_sel.setCurrentIndex(max(0, em_sel.findData(init.emphasis_mark or "none")))
    em_sel.setFixedHeight(30)  # the select height
    em_sel.setPalette(_field_palette(theme))
    emphasis_lay.addWidget(_row("Mark", em_sel, theme))
    shell.body_layout.addWidget(emphasis)

    # ---- Footer (the shell owns the trailing stretch) -----------------------
    cancel = QPushButton("Cancel")
    apply_btn = QPushButton("Apply")
    apply_btn.setObjectName("sw-font-btn")
    apply_btn.setProperty("primary", True)
    cancel.setObjectName("sw-font-btn")
    cancel_rest = _button_palette(theme, primary=False)
    cancel.setPalette(cancel_rest)
    cancel.setAutoFillBackground(True)
    _HoverSwap(
        cancel, cancel_rest, _button_hover_palette(theme, primary=False)
    )
    apply_rest = _button_palette(theme, primary=True)
    apply_btn.setPalette(apply_rest)
    apply_btn.setAutoFillBackground(True)
    _HoverSwap(
        apply_btn, apply_rest, _button_hover_palette(theme, primary=True)
    )
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(apply_btn)

    # ---- Underline dim/disabled refresh -------------------------------------
    def refresh() -> None:
        no_underline = u_style.currentData() == "none"
        u_color_row.setProperty("dim", bool(no_underline))
        u_color.setEnabled(not no_underline and not u_auto.isChecked())
        u_auto.setEnabled(not no_underline)

    u_style.currentIndexChanged.connect(lambda _i: refresh())
    u_auto.toggled.connect(lambda _on: refresh())

    # ---- Patch assembly -----------------------------------------------------
    def read() -> dict[str, Any]:
        spacing_px = _num_or_undef(spacing_in.text())
        patch: dict[str, Any] = {
            # Explicit False for unchecked effects - the patch asserts the full
            # effect state over the selection, OOXML-style.
            "caps": caps[1].isChecked(),
            "small_caps": small[1].isChecked(),
            "double_strikethrough": dstrike[1].isChecked(),
            "outline": outline[1].isChecked(),
            "shadow": shadow[1].isChecked(),
            "emboss": emboss[1].isChecked(),
            "imprint": imprint[1].isChecked(),
            "emphasis_mark": None if em_sel.currentData() == "none" else em_sel.currentData(),
            "position_px": _num_or_undef(pos_in.text()),
            "width_scale_pct": _num_or_undef(scale_in.text(), 1, 600),
            # Letter spacing is a plain number: a blank
            # field clears to 0 rather than removing the property.
            "letter_spacing_px": spacing_px if spacing_px is not None else 0,
            "kerning_min_px": _num_or_undef(kern_in.text(), 0),
            "fit_text_px": _num_or_undef(fit_in.text(), 0),
        }
        if u_style.currentData() == "none":
            patch["underline"] = False
            patch["underline_style"] = None
            patch["underline_color"] = None
        else:
            patch["underline"] = True
            patch["underline_style"] = u_style.currentData()
            patch["underline_color"] = None if u_auto.isChecked() else u_color.value()
        return patch

    def apply_patch() -> None:
        """Hand the patch back, then close."""
        opts.on_apply(read())
        shell.close()

    cancel.clicked.connect(shell.close)
    apply_btn.clicked.connect(apply_patch)

    refresh()
    shell.show()
    return FontDialogHandle(
        shell=shell,
        u_style=u_style,
        u_color=u_color,
        u_auto=u_auto,
        u_color_row=u_color_row,
        pos_in=pos_in,
        scale_in=scale_in,
        spacing_in=spacing_in,
        kern_in=kern_in,
        fit_in=fit_in,
        em_sel=em_sel,
        cancel=cancel,
        apply=apply_btn,
    )
