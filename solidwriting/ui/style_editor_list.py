# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editor for list definition levels."""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass
from math import floor
from typing import Any, Final

from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from solidwriting.model.lists import ListDefinition, ListLevel, ListNumberFormat
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    theme_pick,
)
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "FORMATS",
    "LevelFormWidgets",
    "ListStyleController",
    "ListStyleEditorInit",
    "ListStyleWidgets",
    "mount_list_style_editor",
    "slug_list",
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

#: The group heading ink (the ``Level format`` h3), per theme.
_HEADING_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}

_LABEL_FONT_PX = 11
_HEADING_FONT_PX = 11
_FIELD_FONT_PX = 13

_FIELD_HEIGHT = 30

FORMATS: Final[tuple[tuple[ListNumberFormat, str], ...]] = (
    ("bullet", "Bullet"),
    ("decimal", "1, 2, 3"),
    ("lowerLetter", "a, b, c"),
    ("upperLetter", "A, B, C"),
    ("lowerRoman", "i, ii, iii"),
    ("upperRoman", "I, II, III"),
)


def _parse_number(text: str, fallback: float) -> float:
    """Parse a number, falling back when the text is non-numeric, empty or zero."""
    try:
        value = float(text)
    except ValueError:
        return fallback
    return fallback if value != value or value == 0.0 else value


def _round_half_up(x: float) -> int:
    """Half up toward +infinity (``floor(x + 0.5)``)."""
    return floor(x + 0.5)


def slug_list(s: str) -> str:
    out = re.sub(r"[^\w-]", "", re.sub(r"\s+", "-", s.strip()), flags=re.ASCII)
    return out.lower() or "list"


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


def _field_font() -> QFont:
    """The 13px input face."""
    font = QFont()
    font.setPixelSize(_FIELD_FONT_PX)
    return font


def _field(label: str, control: QWidget, *, theme: ThemeName) -> QWidget:
    """One labelled control: 11px label over a 30px input/select."""
    w = QWidget()
    w.setObjectName("sw-le-field")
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
    w.setObjectName("sw-le-row")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)  # the 8px row gap
    for k in kids:
        lay.addWidget(k, 1)
    return w


@dataclass(frozen=True, slots=True, kw_only=True)
class ListStyleEditorInit:

    definition: ListDefinition
    is_new: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class LevelFormWidgets:
    """The rebuilt level form's controls."""

    fmt_sel: QComboBox
    bullet: QLineEdit | None = None
    pattern: QLineEdit | None = None
    start: QLineEdit | None = None
    indent: QLineEdit | None = None
    hanging: QLineEdit | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ListStyleWidgets:
    """The stable controls of the pane."""

    name_input: QLineEdit
    level_sel: QComboBox


class ListStyleController:

    __slots__ = ("_read", "_root", "_host", "_change", "widgets", "form")

    def __init__(
        self,
        read: Callable[[], ListDefinition],
        root: QWidget,
        host: QWidget,
        widgets: ListStyleWidgets,
    ) -> None:
        self._read = read
        self._root = root
        self._host = host
        self.widgets = widgets
        self.form: LevelFormWidgets | None = None
        self._change: Callable[[], None] | None = None

    def read(self) -> ListDefinition:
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


def mount_list_style_editor(
    host: QWidget, init: ListStyleEditorInit, *, theme: ThemeName = "light"
) -> ListStyleController:
    # Deep clone so edits don't mutate the document before Apply.
    levels: list[dict[str, Any]] = [asdict(lv) for lv in init.definition.levels]
    doc_id = init.definition.id

    ctl_holder: dict[str, ListStyleController] = {}
    state: dict[str, int] = {"active": 0}  # the first level starts selected
    # the previous level forms are inactive instead of dropped
    # being destroyed inside its OWN signal handler is unsafe, and the bounded
    # deque keeps the last builds alive until the next rebuild frees them.
    retired: deque[QWidget] = deque(maxlen=4)

    def fire() -> None:
        """The change notification of the pane's controller."""
        c = ctl_holder.get("ctl")
        if c is not None:
            c.fire()

    root = QWidget()  # the pane root
    root.setObjectName("sw-le")
    root_lay = QVBoxLayout(root)
    root_lay.setContentsMargins(0, 0, 0, 0)
    root_lay.setSpacing(14)  # the 14px pane gap

    # -- Name -> id ----------------------------------------------------------
    name_input = QLineEdit()
    name_input.setText(doc_id)
    name_input.setEnabled(init.is_new)  # an existing list keeps its id
    name_input.textChanged.connect(lambda _t: fire())
    root_lay.addWidget(
        _field("List name" if init.is_new else "List id", name_input, theme=theme)
    )

    # -- Level selector ------------------------------------------------------
    level_sel = QComboBox()
    for i in range(len(levels)):
        _option(level_sel, str(i), f"Level {i + 1}")
    level_sel.setCurrentIndex(0)
    root_lay.addWidget(_field("Editing level", level_sel, theme=theme))

    h3 = QLabel("Level format")  # the group heading
    h3.setObjectName("sw-le-h3")
    h3_font = h3.font()  # the 11px uppercase, tracked, 600 heading
    h3_font.setPixelSize(_HEADING_FONT_PX)
    h3_font.setCapitalization(QFont.Capitalization.AllUppercase)
    h3_font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106.0)
    h3_font.setWeight(QFont.Weight.DemiBold)
    h3.setFont(h3_font)
    h3.setPalette(_label_palette(theme, _HEADING_TEXT))
    root_lay.addWidget(h3)

    form_host = QWidget()  # the rebuilt level form's host
    form_host.setObjectName("sw-le")
    form_lay = QVBoxLayout(form_host)
    form_lay.setContentsMargins(0, 0, 0, 0)
    form_lay.setSpacing(14)
    root_lay.addWidget(form_host)

    lay = host.layout()
    if lay is None:
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(root)

    def _clear_form() -> None:
        while form_lay.count():
            item = form_lay.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is not None:
                w.setParent(None)
                retired.append(w)  # freed by a later rebuild

    def build_level_form() -> None:
        _clear_form()
        lvl = levels[state["active"]]

        fmt_sel = QComboBox()
        for value, label in FORMATS:
            _option(fmt_sel, value, label)
        fmt_idx = fmt_sel.findData(lvl["format"])
        if fmt_idx >= 0:
            fmt_sel.setCurrentIndex(fmt_idx)

        def _fmt_changed(_i: int) -> None:
            # Mutate, rebuild (the branch below changed), then notify.
            lvl["format"] = str(fmt_sel.currentData())
            build_level_form()
            fire()

        fmt_sel.currentIndexChanged.connect(_fmt_changed)
        form_lay.addWidget(_field("Format", fmt_sel, theme=theme))

        bullet: QLineEdit | None = None
        pattern: QLineEdit | None = None
        start: QLineEdit | None = None

        if lvl["format"] == "bullet":
            bullet = QLineEdit()
            bullet.setMaxLength(4)  # a glyph field, not a phrase
            bullet.setText(str(lvl.get("bullet_char") or "•"))

            def _bullet_changed(text: str) -> None:
                lvl["bullet_char"] = text or "•"
                fire()

            bullet.textChanged.connect(_bullet_changed)
            form_lay.addWidget(_field("Bullet character", bullet, theme=theme))
        else:
            pattern = QLineEdit()
            pattern.setText(str(lvl.get("text") or f"%{state['active'] + 1}."))
            pattern.setToolTip("%N = level N's counter, e.g. %1.%2.")

            def _pattern_changed(text: str) -> None:
                lvl["text"] = text  # empty text is stored as-is
                fire()

            pattern.textChanged.connect(_pattern_changed)
            form_lay.addWidget(
                _field("Number pattern (%1, %2…)", pattern, theme=theme)
            )

            start = QLineEdit()
            start.setText(str(lvl.get("start", 1)))

            def _start_changed(text: str) -> None:
                # A missing or unparseable start falls back to 1.
                lvl["start"] = max(0, int(_parse_number(text, 1.0)))
                fire()

            start.textChanged.connect(_start_changed)
            form_lay.addWidget(_field("Start at", start, theme=theme))

        # The indent / hanging row is built for BOTH branches.
        indent = QLineEdit()
        indent.setText(str(_round_half_up(float(lvl.get("indent_left_px") or 0))))

        def _indent_changed(text: str) -> None:
            lvl["indent_left_px"] = _parse_number(text, 0.0)
            fire()

        indent.textChanged.connect(_indent_changed)

        hanging = QLineEdit()
        hanging.setText(str(_round_half_up(float(lvl.get("hanging_px") or 0))))

        def _hanging_changed(text: str) -> None:
            lvl["hanging_px"] = _parse_number(text, 0.0)
            fire()

        hanging.textChanged.connect(_hanging_changed)
        form_lay.addWidget(
            _row(
                _field("Indent (px)", indent, theme=theme),
                _field("Marker hang (px)", hanging, theme=theme),
            )
        )

        c = ctl_holder.get("ctl")
        if c is not None:
            c.form = LevelFormWidgets(
                fmt_sel=fmt_sel,
                bullet=bullet,
                pattern=pattern,
                start=start,
                indent=indent,
                hanging=hanging,
            )

    def _level_changed(i: int) -> None:
        state["active"] = i
        build_level_form()

    level_sel.currentIndexChanged.connect(_level_changed)

    def read() -> ListDefinition:
        new_id = slug_list(name_input.text()) if init.is_new else doc_id
        return ListDefinition(
            id=new_id,
            levels=tuple(ListLevel(**lvl) for lvl in levels),
        )

    widgets = ListStyleWidgets(name_input=name_input, level_sel=level_sel)
    ctl = ListStyleController(read, root, host, widgets)
    ctl_holder["ctl"] = ctl
    build_level_form()  # after ``ctl`` exists, so ``ctl.form`` is populated
    return ctl
