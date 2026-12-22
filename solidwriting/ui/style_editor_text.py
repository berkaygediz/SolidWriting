# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editor for paragraph and character styles."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import floor
from typing import Any, Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPalette, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyleOptionButton,
    QStyleOptionToolButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import NamedStyleSpec
from solidwriting.layout.clones import TOOLBAR_FONTS
from solidwriting.ui.dialog_shell import ColorButton
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    theme_pick,
)
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "ALIGNS",
    "BasedOnOption",
    "StyleEditorController",
    "TextEditorWidgets",
    "TextStyleEditorInit",
    "mount_text_style_editor",
    "px_to_pt",
    "pt_to_px",
    "to_hex",
]

#: The group heading ink (the h3 of a form group), per theme.
_HEADING_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}

#: The field label ink, per theme.
_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}

#: The input/select ground, ink and border, per theme.
_FIELD_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_FIELD_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_FIELD_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: The toggle's rest ground/border/ink, per theme.
_TOGGLE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}
_TOGGLE_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_TOGGLE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The ``.active`` toggle ground and ink, per theme.
_ACTIVE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_ACTIVE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}

#: The clear/None button ground and ink, per theme (its edge is the
#: input border above).
_BUTTON_FILL: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button for theme in THEME_NAMES
}
_BUTTON_TEXT: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button_text for theme in THEME_NAMES
}

#: The checkbox label ink, per theme.
_CHECK_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}

_LABEL_FONT_PX = 11
_HEADING_FONT_PX = 11
_CHECK_FONT_PX = 12
_BUTTON_FONT_PX = 12
_FIELD_FONT_PX = 13
_TOGGLE_FONT_PX = 14

_FIELD_HEIGHT = 30
_TOGGLE_SIZE = (32, 30)
_SWATCH_SIZE = (34, 30)
_CLEAR_HEIGHT = 26

ALIGNS: Final[tuple[str, ...]] = ("left", "center", "right", "justify")

GLYPHS: Final[dict[str, str]] = {
    "bold": "B",
    "italic": "I",
    "underline": "U",
    "strikethrough": "S",
}

TOGGLE_KEYS: Final[tuple[str, ...]] = ("bold", "italic", "underline", "strikethrough")


def _round_half_up(x: float) -> int:
    """Half up toward +infinity (``floor(x + 0.5)``)."""
    return floor(x + 0.5)


def px_to_pt(px: float) -> float:
    return _round_half_up(px * 0.75 * 2) / 2


def pt_to_px(pt: float) -> float:
    return (pt * 4) / 3


def to_hex(c: str | None) -> str:
    if not c:
        return "#000000"
    if len(c) == 7 and c[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in c[1:]):
        return c  # the six-digit form is kept verbatim, case included
    color = QColor(c)
    return color.name() if color.isValid() else "#000000"


def _num_text(value: float) -> str:
    """A seeded numeric field prints integral values without the ``.0``."""
    return str(int(value)) if value == int(value) else repr(value)


def _parse_number(text: str, fallback: float) -> float:
    """Parse a number, falling back when the text is non-numeric, empty or zero."""
    try:
        value = float(text)
    except ValueError:
        return fallback
    return fallback if value != value or value == 0.0 else value


class _CrispToggleButton(QToolButton):
    """Toggle button painting a clear rounded frame from its palette without QSS."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        opt = QStyleOptionToolButton()
        self.initStyleOption(opt)
        pal = self.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        fill = pal.color(QPalette.ColorRole.Button)
        edge = pal.color(QPalette.ColorRole.Light)
        ink = pal.color(QPalette.ColorRole.ButtonText)
        checked = self.isChecked()
        painter.setBrush(fill)
        painter.setPen(QPen(edge, 1.5 if checked else 1.0))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 4.0, 4.0)
        painter.setFont(self.font())
        painter.setPen(ink)
        painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self.text())
        painter.end()


class _CrispPushButton(QPushButton):
    """Push button painting a clear rounded frame from its palette without QSS."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        pal = self.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(pal.color(QPalette.ColorRole.Button))
        painter.setPen(QPen(pal.color(QPalette.ColorRole.Light), 1.0))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 4.0, 4.0)
        painter.setFont(self.font())
        painter.setPen(pal.color(QPalette.ColorRole.ButtonText))
        painter.drawText(
            self.rect().adjusted(6, 0, -6, 0),
            int(Qt.AlignmentFlag.AlignCenter),
            self.text(),
        )
        painter.end()


def _label_palette(theme: ThemeName, hexes: dict[ThemeName, str]) -> QPalette:
    """One text colour on the theme's own ground (labels fill nothing)."""
    return palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)})


def _field_palette(theme: ThemeName) -> QPalette:
    """One input or select: ground, ink and border.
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


def _toggle_palette(theme: ThemeName, *, active: bool) -> QPalette:
    """One B/I/U/S toggle: the rest pair or its ``active`` twin."""
    if active:
        ground, edge, ink = (
            theme_pick(_ACTIVE_FILL, theme),
            theme_pick(_ACTIVE_FILL, theme),
            theme_pick(_ACTIVE_TEXT, theme),
        )
    else:
        ground, edge, ink = (
            theme_pick(_TOGGLE_FILL, theme),
            theme_pick(_TOGGLE_BORDER, theme),
            theme_pick(_TOGGLE_TEXT, theme),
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


def _button_palette(theme: ThemeName) -> QPalette:
    """The clear/None button: inactive ground, ink and the input border."""
    ground, ink, edge = (
        theme_pick(_BUTTON_FILL, theme),
        theme_pick(_BUTTON_TEXT, theme),
        theme_pick(_FIELD_BORDER, theme),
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


def _check_palette(theme: ThemeName) -> QPalette:
    """One paragraph checkbox: the check ink on the theme's ground."""
    ink = theme_pick(_CHECK_TEXT, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.Text: ink,
            QPalette.ColorRole.ButtonText: ink,
        },
    )


def _toggle_face(key: str) -> QFont:
    """The font face attributes of one mark toggle."""
    font = QFont()
    font.setPixelSize(_TOGGLE_FONT_PX)
    font.setBold(key == "bold")
    font.setItalic(key == "italic")
    font.setUnderline(key == "underline")
    font.setStrikeOut(key == "strikethrough")
    return font


@dataclass(frozen=True, slots=True, kw_only=True)
class BasedOnOption:

    id: str
    name: str


@dataclass(frozen=True, slots=True, kw_only=True)
class TextStyleEditorInit:

    #: Identity + the style's OWN partials (not resolved). New -> blank partials.
    spec: NamedStyleSpec
    #: Resolved (inherited + own) values, would seed control display.
    resolved_char: Mapping[str, Any]
    resolved_para: Mapping[str, Any]
    #: Valid "based on" choices (same kind, minus self + descendants).
    based_on_options: tuple[BasedOnOption, ...]
    is_new: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class TextEditorWidgets:
    """The mounted controls; ``None`` when not a paragraph style."""

    name_input: QLineEdit
    based_sel: QComboBox
    font_sel: QComboBox
    size_input: QLineEdit
    toggles: Mapping[str, QToolButton]
    color_input: ColorButton
    hl_input: ColorButton
    hl_none: QPushButton
    va_sel: QComboBox
    is_para: bool
    align_sel: QComboBox | None = None
    line_input: QLineEdit | None = None
    before_input: QLineEdit | None = None
    after_input: QLineEdit | None = None
    ind_left: QLineEdit | None = None
    ind_right: QLineEdit | None = None
    ind_first: QLineEdit | None = None
    kwn: QCheckBox | None = None
    klt: QCheckBox | None = None
    pbb: QCheckBox | None = None
    outline_sel: QComboBox | None = None


class StyleEditorController:
    """
    A plain ``__slots__`` class (not a frozen record): the callback slot mutates
    exactly like the source's ``onChangeCb`` closure variable.
    """

    __slots__ = ("_read", "_root", "_host", "_change", "widgets")

    def __init__(
        self,
        read: Callable[[], NamedStyleSpec],
        root: QWidget,
        host: QWidget,
        widgets: TextEditorWidgets,
    ) -> None:
        self._read = read
        self._root = root
        self._host = host
        self.widgets = widgets
        self._change: Callable[[], None] | None = None

    def read(self) -> NamedStyleSpec:
        return self._read()

    def on_change(self, cb: Callable[[], None]) -> None:
        self._change = cb

    def fire(self) -> None:
        if self._change is not None:
            self._change()

    def dispose(self) -> None:
        lay = self._host.layout()
        if lay is not None:
            lay.removeWidget(self._root)
        self._root.setParent(None)


def _field(label: str, control: QWidget, *, theme: ThemeName) -> QWidget:
    """One labelled control: 11px label over a 30px input/select."""
    w = QWidget()
    w.setObjectName("sw-se-field")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)  # the 4px field gap
    lab = QLabel(label)
    lab_font = lab.font()
    lab_font.setPixelSize(_LABEL_FONT_PX)
    lab.setFont(lab_font)
    lab.setPalette(_label_palette(theme, _LABEL_TEXT))
    lay.addWidget(lab)
    if isinstance(control, QLineEdit | QComboBox):
        control.setFixedHeight(_FIELD_HEIGHT)  # the input height
        control.setFont(_field_font())  # the 13px input face
        control.setPalette(_field_palette(theme))
    lay.addWidget(control)
    return w


def _field_font() -> QFont:
    font = QFont()
    font.setPixelSize(_FIELD_FONT_PX)
    return font


def _option(sel: QComboBox, value: str, label: str) -> None:
    sel.addItem(label, value)


def _row(*kids: QWidget) -> QWidget:
    w = QWidget()
    w.setObjectName("sw-se-row")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)  # the 8px row gap
    for k in kids:
        lay.addWidget(k, 1)
    return w


def _group(title: str | None = None, *, theme: ThemeName) -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    w.setObjectName("sw-se-grp")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(9)  # the 9px group gap
    if title is not None:
        h3 = QLabel(title)
        font = h3.font()  # the 11px uppercase, tracked, 600 heading
        font.setPixelSize(_HEADING_FONT_PX)
        font.setCapitalization(QFont.Capitalization.AllUppercase)
        font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106.0)
        font.setWeight(QFont.Weight.DemiBold)
        h3.setFont(font)
        h3.setPalette(_label_palette(theme, _HEADING_TEXT))
        lay.addWidget(h3)
    return w, lay


def _bind(cb: Callable[[], None]) -> Callable[..., None]:
    """Adapt a zero-arg callback to a Qt signal slot (Qt still passes the signal args)."""

    def slot(*_args: object) -> None:
        cb()

    return slot


def _number_px(value: Any, on: Callable[[], None]) -> QLineEdit:
    i = QLineEdit()
    i.setText(str(_round_half_up(float(value or 0))))
    i.textChanged.connect(lambda _t: on())
    return i


def _checkbox(
    parent: QVBoxLayout, label: str, checked: bool, on: Callable[[], None], *, theme: ThemeName
) -> QCheckBox:
    box = QCheckBox(label)
    box.setChecked(bool(checked))
    box_font = box.font()  # the 12px check label
    box_font.setPixelSize(_CHECK_FONT_PX)
    box.setFont(box_font)
    box.setPalette(_check_palette(theme))
    box.toggled.connect(lambda _on: on())
    parent.addWidget(box)
    return box


def mount_text_style_editor(
    host: QWidget, init: TextStyleEditorInit, *, theme: ThemeName = "light"
) -> StyleEditorController:
    is_para = init.spec.type == "paragraph"
    own_char = dict(init.spec.char or {})
    own_para = dict(init.spec.para or {})
    ch = {**init.resolved_char, **own_char}
    pa = {**init.resolved_para, **own_para}
    defined_char: set[str] = set(own_char)
    defined_para: set[str] = set(own_para)

    ctl_holder: dict[str, StyleEditorController] = {}

    def fire() -> None:
        """The change notification of the pane's controller."""
        c = ctl_holder.get("ctl")
        if c is not None:
            c.fire()

    def mark_c(k: str) -> None:
        """A touched character field joins the style's own partial."""
        defined_char.add(k)

    def mark_p(k: str) -> None:
        """A touched paragraph field joins the style's own partial."""
        defined_para.add(k)

    def touched(setter: Callable[[str], None], key: str) -> Callable[[], None]:
        """The repeated mark-and-fire callback of every listener."""

        def handler() -> None:
            setter(key)
            fire()

        return handler

    def toggle_handler(key: str, btn: QToolButton) -> Callable[[bool], None]:
        """The toggle ``click`` listener: class token + palette twin."""

        def handler(on: bool) -> None:
            btn.setObjectName("sw-se-tgl")
            btn.setProperty("active", bool(on))
            btn.setPalette(_toggle_palette(theme, active=on))
            btn.setAutoFillBackground(True)
            mark_c(key)
            fire()

        return handler

    root = QWidget()  # the pane root
    root.setObjectName("sw-se")
    root_lay = QVBoxLayout(root)
    root_lay.setContentsMargins(0, 0, 0, 0)
    root_lay.setSpacing(14)  # the 14px pane gap

    # -- Identity ------------------------------------------------------------
    id_grp, id_lay = _group(theme=theme)
    name_input = QLineEdit()
    name_input.setText(init.spec.name)
    name_input.setPlaceholderText("Style name")
    name_input.textChanged.connect(lambda _t: fire())
    id_lay.addWidget(_field("Name", name_input, theme=theme))

    based_sel = QComboBox()
    _option(based_sel, "", "(no base style)")
    for o in init.based_on_options:
        _option(based_sel, o.id, o.name)
    based_idx = based_sel.findData(init.spec.based_on or "")
    if based_idx >= 0:
        based_sel.setCurrentIndex(based_idx)
    elif init.spec.based_on:  # a based-on the caller filtered out - keep it visible
        _option(based_sel, init.spec.based_on, init.spec.based_on)
        based_sel.setCurrentIndex(based_sel.count() - 1)
    based_sel.currentIndexChanged.connect(lambda _i: fire())
    id_lay.addWidget(_field("Based on", based_sel, theme=theme))
    root_lay.addWidget(id_grp)

    # -- Character / Font ----------------------------------------------------
    c_grp, c_lay = _group("Font", theme=theme)

    font_sel = QComboBox()
    for f in TOOLBAR_FONTS:
        _option(font_sel, f.value, f.label)
    font_family = ch.get("font_family")
    if font_family and not any(f.value == font_family for f in TOOLBAR_FONTS):
        _option(font_sel, str(font_family), str(font_family))
    seed_family = str(font_family) if font_family is not None else TOOLBAR_FONTS[0].value
    fam_idx = font_sel.findData(seed_family)
    if fam_idx >= 0:
        font_sel.setCurrentIndex(fam_idx)
    font_sel.currentIndexChanged.connect(_bind(touched(mark_c, "font_family")))

    size_input = QLineEdit()
    seed_size = 16.0 if ch.get("font_size_px") is None else float(ch["font_size_px"])
    size_input.setText(_num_text(px_to_pt(seed_size)))
    size_input.textChanged.connect(_bind(touched(mark_c, "font_size_px")))
    c_lay.addWidget(
        _row(
            _field("Family", font_sel, theme=theme),
            _field("Size (pt)", size_input, theme=theme),
        )
    )

    # B/I/U/S toggles.
    tgls = QWidget()
    tgls.setObjectName("sw-se-tgls")
    tgls_lay = QHBoxLayout(tgls)
    tgls_lay.setContentsMargins(0, 0, 0, 0)
    tgls_lay.setSpacing(6)  # the 6px toggle gap
    toggles: dict[str, QToolButton] = {}
    for key in TOGGLE_KEYS:
        b = _CrispToggleButton()
        b.setText(GLYPHS[key])
        b.setCheckable(True)
        b.setProperty("data-k", key)
        b.setToolTip(key)
        b.setChecked(bool(ch.get(key, False)))
        b.setObjectName("sw-se-tgl")
        b.setProperty("active", b.isChecked())
        b.setFont(_toggle_face(key))  # the per-toggle face
        b.setFixedSize(*_TOGGLE_SIZE)  # the toggle size
        # The source keeps its state in ``tglState`` and toggles the class on
        # click; Qt's checkable button already IS that state, so ``toggled`` is
        # both.
        b.setPalette(_toggle_palette(theme, active=b.isChecked()))
        b.setAutoFillBackground(False)
        b.toggled.connect(toggle_handler(key, b))
        toggles[key] = b
        tgls_lay.addWidget(b)
    c_lay.addWidget(_field("Style", tgls, theme=theme))

    # Colour.
    color_input = ColorButton(to_hex(str(ch.get("color", "#202124"))))
    color_input.colorChanged.connect(_bind(touched(mark_c, "color")))
    color_input.setFixedSize(*_SWATCH_SIZE)  # the swatch size
    color_input.setPalette(_field_palette(theme))  # the swatch edge
    c_lay.addWidget(_field("Text color", color_input, theme=theme))

    # Highlight.
    hl_wrap = QWidget()
    hl_wrap.setObjectName("sw-se-color")
    hl_lay = QHBoxLayout(hl_wrap)
    hl_lay.setContentsMargins(0, 0, 0, 0)
    hl_lay.setSpacing(6)  # the 6px gap
    hl_input = ColorButton(to_hex(str(ch.get("highlight_color", "#ffff00"))))
    hl_input.setFixedSize(*_SWATCH_SIZE)
    hl_input.setPalette(_field_palette(theme))
    hl_on = ch.get("highlight_color") is not None
    hl_none = _CrispPushButton()
    hl_none.setText("Clear" if hl_on else "None")
    hl_font = hl_none.font()  # the 12px clear button
    hl_font.setPixelSize(_BUTTON_FONT_PX)
    hl_none.setFont(hl_font)
    hl_none.setFixedHeight(_CLEAR_HEIGHT)
    hl_none.setPalette(_button_palette(theme))
    hl_none.setAutoFillBackground(False)
    hl_lay.addWidget(hl_input)
    hl_lay.addWidget(hl_none)

    def _hl_color(_v: str) -> None:
        nonlocal hl_on
        hl_on = True
        hl_none.setText("Clear")
        mark_c("highlight_color")
        fire()

    def _hl_clear() -> None:
        nonlocal hl_on
        hl_on = False
        hl_none.setText("None")
        mark_c("highlight_color")
        fire()

    hl_input.colorChanged.connect(_hl_color)
    hl_none.clicked.connect(_hl_clear)
    c_lay.addWidget(_field("Highlight", hl_wrap, theme=theme))

    va_sel = QComboBox()
    _option(va_sel, "", "Normal")
    _option(va_sel, "super", "Superscript")
    _option(va_sel, "sub", "Subscript")
    va_idx = va_sel.findData(str(ch.get("vertical_align") or ""))
    if va_idx >= 0:
        va_sel.setCurrentIndex(va_idx)
    va_sel.currentIndexChanged.connect(_bind(touched(mark_c, "vertical_align")))
    c_lay.addWidget(_field("Position", va_sel, theme=theme))
    root_lay.addWidget(c_grp)

    # -- Paragraph ------------------------------------------------------------
    align_sel: QComboBox | None = None
    line_input: QLineEdit | None = None
    before_input: QLineEdit | None = None
    after_input: QLineEdit | None = None
    ind_left: QLineEdit | None = None
    ind_right: QLineEdit | None = None
    ind_first: QLineEdit | None = None
    kwn: QCheckBox | None = None
    klt: QCheckBox | None = None
    pbb: QCheckBox | None = None
    outline_sel: QComboBox | None = None

    if is_para:
        p_grp, p_lay = _group("Paragraph", theme=theme)

        align_sel = QComboBox()
        for a in ALIGNS:
            _option(align_sel, a, a[:1].upper() + a[1:])
        a_idx = align_sel.findData(str(pa.get("align", "left")))
        if a_idx >= 0:
            align_sel.setCurrentIndex(a_idx)
        align_sel.currentIndexChanged.connect(_bind(touched(mark_p, "align")))

        line_input = QLineEdit()
        seed_lh = 1.5 if pa.get("line_height") is None else float(pa["line_height"])
        line_input.setText(_num_text(seed_lh))
        line_input.textChanged.connect(_bind(touched(mark_p, "line_height")))
        p_lay.addWidget(
            _row(
                _field("Alignment", align_sel, theme=theme),
                _field("Line spacing", line_input, theme=theme),
            )
        )

        before_input = _number_px(
            pa.get("space_before_px", 0), touched(mark_p, "space_before_px")
        )
        after_input = _number_px(
            pa.get("space_after_px", 0), touched(mark_p, "space_after_px")
        )
        p_lay.addWidget(
            _row(
                _field("Space before (px)", before_input, theme=theme),
                _field("Space after (px)", after_input, theme=theme),
            )
        )

        ind_left = _number_px(pa.get("indent_left_px", 0), touched(mark_p, "indent_left_px"))
        ind_right = _number_px(
            pa.get("indent_right_px", 0), touched(mark_p, "indent_right_px")
        )
        ind_first = _number_px(
            pa.get("indent_first_line_px", 0), touched(mark_p, "indent_first_line_px")
        )
        p_lay.addWidget(
            _row(
                _field("Indent left (px)", ind_left, theme=theme),
                _field("Indent right (px)", ind_right, theme=theme),
                _field("First line (px)", ind_first, theme=theme),
            )
        )

        checks = QWidget()
        checks.setObjectName("sw-se-checks")
        checks_lay = QVBoxLayout(checks)
        checks_lay.setContentsMargins(0, 0, 0, 0)
        checks_lay.setSpacing(5)  # the 5px check gap
        kwn = _checkbox(
            checks_lay,
            "Keep with next paragraph",
            pa.get("keep_with_next", False),
            touched(mark_p, "keep_with_next"),
            theme=theme,
        )
        klt = _checkbox(
            checks_lay,
            "Keep lines together",
            pa.get("keep_lines_together", False),
            touched(mark_p, "keep_lines_together"),
            theme=theme,
        )
        pbb = _checkbox(
            checks_lay,
            "Page break before",
            pa.get("page_break_before", False),
            touched(mark_p, "page_break_before"),
            theme=theme,
        )
        p_lay.addWidget(checks)

        outline_sel = QComboBox()
        _option(outline_sel, "", "Body text")
        for i in range(9):
            _option(outline_sel, str(i), f"Level {i + 1}")
        if pa.get("outline_level") is not None:
            o_idx = outline_sel.findData(str(pa["outline_level"]))
            if o_idx >= 0:
                outline_sel.setCurrentIndex(o_idx)
        outline_sel.currentIndexChanged.connect(_bind(touched(mark_p, "outline_level")))
        p_lay.addWidget(_field("Outline level", outline_sel, theme=theme))
        root_lay.addWidget(p_grp)

    lay = host.layout()
    if lay is None:
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(root)

    def read() -> NamedStyleSpec:
        out_char: dict[str, Any] = {}
        if "font_family" in defined_char:
            out_char["font_family"] = str(font_sel.currentData())
        if "font_size_px" in defined_char:
            out_char["font_size_px"] = min(
                96.0, max(6.0, pt_to_px(_parse_number(size_input.text(), 12.0)))
            )
        for key in TOGGLE_KEYS:
            if key in defined_char:
                out_char[key] = toggles[key].isChecked()
        if "color" in defined_char:
            out_char["color"] = to_hex(color_input.value())
        if "highlight_color" in defined_char:
            out_char["highlight_color"] = to_hex(hl_input.value()) if hl_on else None
        if "vertical_align" in defined_char:
            out_char["vertical_align"] = str(va_sel.currentData() or "") or None

        out_para: dict[str, Any] = {}
        if is_para:
            if "align" in defined_para and align_sel is not None:
                out_para["align"] = str(align_sel.currentData())
            if "line_height" in defined_para and line_input is not None:
                out_para["line_height"] = _parse_number(line_input.text(), 1.5)
            for key, widget in (
                ("space_before_px", before_input),
                ("space_after_px", after_input),
                ("indent_left_px", ind_left),
                ("indent_right_px", ind_right),
                ("indent_first_line_px", ind_first),
            ):
                if key in defined_para and widget is not None:
                    out_para[key] = _parse_number(widget.text(), 0.0)
            for key, box in (
                ("keep_with_next", kwn),
                ("keep_lines_together", klt),
                ("page_break_before", pbb),
            ):
                if key in defined_para and box is not None:
                    out_para[key] = box.isChecked()
            if "outline_level" in defined_para and outline_sel is not None:
                if outline_sel.currentData():
                    out_para["outline_level"] = int(str(outline_sel.currentData()))

        # Name + type, then id (when updating) + basedOn (when chosen).
        return NamedStyleSpec(
            name=name_input.text(),
            type=init.spec.type,
            id=init.spec.id,  # an absent id stays None
            based_on=str(based_sel.currentData()) or None,  # empty choice stays None
            char=out_char,
            para=out_para,
        )

    widgets = TextEditorWidgets(
        name_input=name_input,
        based_sel=based_sel,
        font_sel=font_sel,
        size_input=size_input,
        toggles=toggles,
        color_input=color_input,
        hl_input=hl_input,
        hl_none=hl_none,
        va_sel=va_sel,
        is_para=is_para,
        align_sel=align_sel,
        line_input=line_input,
        before_input=before_input,
        after_input=after_input,
        ind_left=ind_left,
        ind_right=ind_right,
        ind_first=ind_first,
        kwn=kwn,
        klt=klt,
        pbb=pbb,
        outline_sel=outline_sel,
    )
    ctl = StyleEditorController(read, root, host, widgets)
    ctl_holder["ctl"] = ctl
    return ctl
