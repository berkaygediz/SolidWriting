# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editor for table style parts."""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Final, Literal, cast

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.model.document import CellBorder, CellBorders, CellMargin
from solidwriting.model.table_styles import (
    TABLE_COND_LABELS,
    TableCond,
    TableCondProps,
    TableStyle,
)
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
    "BORDER_STYLES",
    "PARTS",
    "TableFormWidgets",
    "TableStyleController",
    "TableStyleEditorInit",
    "TableStyleWidgets",
    "mount_table_style_editor",
    "slug_table",
    "to_hex",
]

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

#: The group heading ink (the ``Formatting`` h3), per theme.
_HEADING_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}

#: The form-button ground/ink/border and its hover ground, per theme.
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

#: The checkbox label ink, per theme.
_CHECK_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}

_LABEL_FONT_PX = 11
_HEADING_FONT_PX = 11
_CHECK_FONT_PX = 12
_BUTTON_FONT_PX = 12
_FIELD_FONT_PX = 13

_FIELD_HEIGHT = 30
_BUTTON_HEIGHT = 28
_SWATCH_SIZE = (34, 30)

PARTS: Final[tuple[TableCond, ...]] = (
    "wholeTable",
    "firstRow",
    "lastRow",
    "firstCol",
    "lastCol",
    "band1Horz",
    "band2Horz",
    "band1Vert",
    "band2Vert",
)

BORDER_STYLES: Final[
    tuple[Literal["single", "double", "dashed", "dotted"], ...]
] = ("single", "double", "dashed", "dotted")

EDGE_BUTTONS: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("All edges", ("top", "right", "bottom", "left")),
    ("Bottom", ("bottom",)),
    ("Top", ("top",)),
)


def _parse_number(text: str, fallback: float) -> float:
    """Parse a number, falling back when the text is non-numeric, empty or zero."""
    try:
        value = float(text)
    except ValueError:
        return fallback
    return fallback if value != value or value == 0.0 else value


def to_hex(c: str | None, fallback: str) -> str:
    if not c:
        return fallback
    return c if re.fullmatch(r"#[0-9a-f]{6}", c, re.IGNORECASE) else fallback


def slug_table(s: str) -> str:
    stripped = re.sub(r"\s+", "", s.strip())
    out = re.sub(r"[^\w]", "", stripped, flags=re.ASCII)
    return out or "TableStyle"


def _label_palette(theme: ThemeName, hexes: dict[ThemeName, str]) -> QPalette:
    """One text colour on the theme's own ground (labels fill nothing)."""
    return palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)})


def _field_palette(theme: ThemeName) -> QPalette:
    """One input or select: ground, ink and border."""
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
    """One form button: the ground/ink/border triple."""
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


def _check_palette(theme: ThemeName) -> QPalette:
    """One bold-text checkbox: the check ink on the theme's ground."""
    ink = theme_pick(_CHECK_TEXT, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.Text: ink,
            QPalette.ColorRole.ButtonText: ink,
        },
    )


def _field_font() -> QFont:
    """The 13px input face."""
    font = QFont()
    font.setPixelSize(_FIELD_FONT_PX)
    return font


class _HoverSwap(QObject):
    """Swap a widget between its rest and hover palettes.

    Qt has no hover palette role, so the widget carries two palettes and
    swaps between them on ``Enter`` and ``Leave``.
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


def _field(label: str, control: QWidget, *, theme: ThemeName) -> QWidget:
    """One labelled control: 11px label over a 30px input/select."""
    w = QWidget()
    w.setObjectName("sw-te-field")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)  # the 4px field gap
    lab = QLabel(label)
    lab_font = lab.font()  # the 11px label
    lab_font.setPixelSize(_LABEL_FONT_PX)
    lab.setFont(lab_font)
    lab.setPalette(_label_palette(theme, _LABEL_TEXT))
    lay.addWidget(lab)
    if isinstance(control, QLineEdit | QComboBox):
        control.setFixedHeight(_FIELD_HEIGHT)  # the input height
        control.setFont(_field_font())
        control.setPalette(_field_palette(theme))
    lay.addWidget(control)
    return w


def _option(sel: QComboBox, value: str, label: str) -> None:
    sel.addItem(label, value)


def _row(*kids: QWidget) -> QWidget:
    w = QWidget()
    w.setObjectName("sw-te-row")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)  # the 8px row gap
    for k in kids:
        lay.addWidget(k, 1)
    return w


def _hbox(cls: str, *kids: QWidget) -> QWidget:
    w = QWidget()
    w.setObjectName(cls)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)  # the 6px gap
    for k in kids:
        lay.addWidget(k)
    return w


def _button(label: str, *, theme: ThemeName) -> QPushButton:
    """One form button: inactive size, face, palette and hover twin."""
    b = QPushButton(label)
    b.setObjectName("sw-te-btn")
    b.setFixedHeight(_BUTTON_HEIGHT)  # the button height
    b_font = b.font()  # the 12px button face
    b_font.setPixelSize(_BUTTON_FONT_PX)
    b.setFont(b_font)
    rest = _button_palette(theme)
    b.setPalette(rest)
    b.setAutoFillBackground(True)
    _HoverSwap(b, rest, _button_hover_palette(theme))
    return b


def _swatch(value: str, *, theme: ThemeName) -> ColorButton:
    """One colour swatch: the 34x30 field with its border."""
    btn = ColorButton(value)
    btn.setFixedSize(*_SWATCH_SIZE)
    btn.setPalette(_field_palette(theme))
    return btn


@dataclass(frozen=True, slots=True, kw_only=True)
class TableStyleEditorInit:

    style: TableStyle
    is_new: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class TableFormWidgets:
    """The rebuilt part form's controls."""

    fill: ColorButton
    apply_fill: QPushButton
    no_fill: QPushButton
    b_color: ColorButton
    b_width: QLineEdit
    b_style: QComboBox
    edge_btns: tuple[QPushButton, ...]
    no_borders: QPushButton
    bold: QCheckBox
    text_color: ColorButton
    auto_btn: QPushButton


@dataclass(frozen=True, slots=True, kw_only=True)
class TableStyleWidgets:
    """The stable controls of the pane."""

    name_input: QLineEdit
    part_sel: QComboBox


class TableStyleController:

    __slots__ = ("_read", "_root", "_host", "_change", "widgets", "form")

    def __init__(
        self,
        read: Callable[[], TableStyle],
        root: QWidget,
        host: QWidget,
        widgets: TableStyleWidgets,
    ) -> None:
        self._read = read
        self._root = root
        self._host = host
        self.widgets = widgets
        self.form: TableFormWidgets | None = None
        self._change: Callable[[], None] | None = None

    def read(self) -> TableStyle:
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


def mount_table_style_editor(
    host: QWidget, init: TableStyleEditorInit, *, theme: ThemeName = "light"
) -> TableStyleController:
    # Deep clone so edits don't mutate the document before Apply.
    conds: dict[TableCond, dict[str, Any]] = {
        k: asdict(v) for k, v in init.style.conds.items()
    }
    style_state: dict[str, Any] = {
        "id": init.style.id,
        "name": init.style.name,
        "based_on": init.style.based_on,
        "row_band_size": init.style.row_band_size,
        "col_band_size": init.style.col_band_size,
    }

    ctl_holder: dict[str, TableStyleController] = {}
    state: dict[str, str] = {"part": "wholeTable"}  # the first part starts selected
    # see the module docstring.
    retired: deque[QWidget] = deque(maxlen=4)

    def fire() -> None:
        """The change notification of the pane's controller."""
        c = ctl_holder.get("ctl")
        if c is not None:
            c.fire()

    root = QWidget()  # the pane root
    root.setObjectName("sw-te")
    root_lay = QVBoxLayout(root)
    root_lay.setContentsMargins(0, 0, 0, 0)
    root_lay.setSpacing(14)  # the 14px pane gap

    # -- Name ----------------------------------------------------------------
    name_input = QLineEdit()
    name_input.setText(str(style_state["name"]))
    name_input.setEnabled(init.is_new)  # an existing style keeps its id

    def _name_changed(text: str) -> None:
        style_state["name"] = text  # the name IS part of the read payload
        fire()

    name_input.textChanged.connect(_name_changed)
    root_lay.addWidget(
        _field("Style name" if init.is_new else "Style id", name_input, theme=theme)
    )

    # -- Part selector -------------------------------------------------------
    part_sel = QComboBox()
    for cond in PARTS:
        _option(part_sel, cond, TABLE_COND_LABELS[cond])
    part_sel.setCurrentIndex(0)
    root_lay.addWidget(_field("Editing part", part_sel, theme=theme))

    h3 = QLabel("Formatting")  # the group heading
    h3.setObjectName("sw-te-h3")
    h3_font = h3.font()  # the 11px uppercase, tracked, 600 heading
    h3_font.setPixelSize(_HEADING_FONT_PX)
    h3_font.setCapitalization(QFont.Capitalization.AllUppercase)
    h3_font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106.0)
    h3_font.setWeight(QFont.Weight.DemiBold)
    h3.setFont(h3_font)
    h3.setPalette(_label_palette(theme, _HEADING_TEXT))
    root_lay.addWidget(h3)

    form_host = QWidget()  # the rebuilt part form's host
    form_host.setObjectName("sw-te")
    form_lay = QVBoxLayout(form_host)
    form_lay.setContentsMargins(0, 0, 0, 0)
    form_lay.setSpacing(14)
    root_lay.addWidget(form_host)

    lay = host.layout()
    if lay is None:
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(root)

    def cur() -> dict[str, Any]:
        part = cast(TableCond, state["part"])
        if part not in conds:
            conds[part] = {}
        return conds[part]

    def _clear_form() -> None:
        while form_lay.count():
            item = form_lay.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is not None:
                w.setParent(None)
                retired.append(w)  # freed by a later rebuild

    def build_form() -> None:
        _clear_form()
        props = cur()

        # -- Fill -------------------------------------------------------------
        fill = _swatch(to_hex(props.get("shading"), "#d9e2f3"), theme=theme)

        def _fill_changed(value: str) -> None:
            props["shading"] = value
            fire()

        fill.colorChanged.connect(_fill_changed)

        apply_fill = _button("Apply fill", theme=theme)

        def _apply_fill() -> None:
            props["shading"] = fill.value()  # re-reads the (picker) value
            fire()

        apply_fill.clicked.connect(_apply_fill)

        no_fill = _button("No fill", theme=theme)

        def _no_fill() -> None:
            props.pop("shading", None)
            fire()

        no_fill.clicked.connect(_no_fill)
        form_lay.addWidget(
            _field("Fill", _hbox("sw-te-color", fill, apply_fill, no_fill), theme=theme)
        )

        # -- Borders ----------------------------------------------------------
        b_color = _swatch("#000000", theme=theme)  # always starts black (the source is explicit)
        b_width = QLineEdit()
        b_width.setText("1")
        b_style = QComboBox()
        for s in BORDER_STYLES:
            _option(b_style, s, s)
        form_lay.addWidget(
            _row(
                _field("Border color", b_color, theme=theme),
                _field("Width (px)", b_width, theme=theme),
                _field("Line", b_style, theme=theme),
            )
        )

        def spec() -> CellBorder:
            return CellBorder(
                color=b_color.value(),
                width_px=_parse_number(b_width.text(), 1.0),
                style=b_style.currentData(),  # type: ignore[arg-type]
            )

        def set_edges(edges: Sequence[str]) -> None:
            border = spec()
            props["borders"] = {e: border for e in edges}
            fire()

        def _clear_borders() -> None:
            props.pop("borders", None)
            fire()

        edge_btns: list[QPushButton] = []
        btns = QWidget()  # the edge-button row
        btns.setObjectName("sw-te-btns")
        btns_lay = QHBoxLayout(btns)
        btns_lay.setContentsMargins(0, 0, 0, 0)
        btns_lay.setSpacing(6)  # the 6px gap

        def _mk(label: str, on: Callable[[], None]) -> QPushButton:
            b = _button(label, theme=theme)
            b.clicked.connect(lambda _checked=False, cb=on: cb())
            btns_lay.addWidget(b)
            return b

        def _edge_handler(edges: tuple[str, ...]) -> Callable[[], None]:

            def handler() -> None:
                set_edges(edges)

            return handler

        for label, edges in EDGE_BUTTONS:
            edge_btns.append(_mk(label, _edge_handler(edges)))

        no_borders = _mk("No borders", _clear_borders)
        form_lay.addWidget(_field("Borders", btns, theme=theme))

        # -- Text -------------------------------------------------------------
        bold = QCheckBox("Bold text")
        bold.setObjectName("sw-te-chk")
        bold_font = bold.font()  # the 12px check label
        bold_font.setPixelSize(_CHECK_FONT_PX)
        bold.setFont(bold_font)
        bold.setPalette(_check_palette(theme))
        bold.setChecked(bool((props.get("char") or {}).get("bold", False)))

        def _bold_changed(checked: bool) -> None:
            props["char"] = {**(props.get("char") or {}), "bold": checked}
            fire()

        bold.toggled.connect(_bold_changed)
        form_lay.addWidget(_field("Text", bold, theme=theme))

        text_color = _swatch(
            to_hex((props.get("char") or {}).get("color"), "#202124"), theme=theme
        )

        def _text_color_changed(value: str) -> None:
            props["char"] = {**(props.get("char") or {}), "color": value}
            fire()

        text_color.colorChanged.connect(_text_color_changed)

        auto_btn = _button("Auto", theme=theme)

        def _auto() -> None:
            if props.get("char") is not None:
                char = dict(props["char"])
                char.pop("color", None)
                props["char"] = char
            fire()

        auto_btn.clicked.connect(_auto)
        form_lay.addWidget(
            _field("Text color", _hbox("sw-te-color", text_color, auto_btn), theme=theme)
        )

        c = ctl_holder.get("ctl")
        if c is not None:
            c.form = TableFormWidgets(
                fill=fill,
                apply_fill=apply_fill,
                no_fill=no_fill,
                b_color=b_color,
                b_width=b_width,
                b_style=b_style,
                edge_btns=tuple(edge_btns),
                no_borders=no_borders,
                bold=bold,
                text_color=text_color,
                auto_btn=auto_btn,
            )

    def _part_changed(i: int) -> None:
        state["part"] = str(part_sel.itemData(i))
        build_form()

    part_sel.currentIndexChanged.connect(_part_changed)

    def read() -> TableStyle:
        new_id = slug_table(name_input.text()) if init.is_new else str(style_state["id"])
        return TableStyle(
            id=new_id,
            name=str(style_state["name"]),
            conds={k: _props_from_clone(v) for k, v in conds.items()},
            based_on=style_state["based_on"],
            row_band_size=style_state["row_band_size"],
            col_band_size=style_state["col_band_size"],
        )

    widgets = TableStyleWidgets(name_input=name_input, part_sel=part_sel)
    ctl = TableStyleController(read, root, host, widgets)
    ctl_holder["ctl"] = ctl
    build_form()  # after ``ctl`` exists, so ``ctl.form`` is populated
    return ctl


def _props_from_clone(clone: dict[str, Any]) -> TableCondProps:
    """Rebuild a frozen ``TableCondProps`` from the mutable clone.
    ``asdict`` (the deep-clone stand-in) turns the nested records into plain
    dicts, so borders/margin are re-typed on the way out."""
    borders = clone.get("borders")
    char = clone.get("char")
    para = clone.get("para")
    margin = clone.get("margin")
    typed_borders: CellBorders | None = None
    if borders:
        typed_borders = CellBorders(
            **{
                k: (v if v is None or isinstance(v, CellBorder) else CellBorder(**v))
                for k, v in borders.items()
            }
        )
    return TableCondProps(
        char=dict(char) if char is not None else None,
        para=dict(para) if para is not None else None,
        shading=clone.get("shading"),
        borders=typed_borders,
        margin=CellMargin(**margin) if isinstance(margin, dict) else margin,
    )
