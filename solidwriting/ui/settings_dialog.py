# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A non-blocking dialog of grouped preference rows; every control applies LIVE and there is no
Apply button. The options arrive as:class:`SettingsDialogOptions`: a tuple
of:class:`SettingsGroup`, each a title plus rows, where a row is
a:class:`SettingsSegmentedRow` (an id, a label, an optional hint and a list of ``(value,
label)`` options with live ``get``/``set`` accessors). Empty groups are skipped."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFont, QKeyEvent, QPalette
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_size,
)
from solidwriting.ui.mobile_sheet import is_mobile_viewport
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    palette_with,
    theme_pick,
)
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "ArrowFilter",
    "SegmentedRowHandle",
    "SettingsDialogHandle",
    "SettingsDialogOptions",
    "SettingsGroup",
    "SettingsRow",
    "SettingsSegmentedRow",
    "THEME_OPTIONS",
    "build_settings_row",
    "normalize_theme_value",
    "show_settings_dialog",
]

#: The workspace palettes, in the order the Theme picker offers them.
THEME_OPTIONS: tuple[tuple[str, str], ...] = (
    ("light", "Light"),
    ("dark", "Dark"),
    ("high_contrast", "High Contrast"),
    ("frutiger_aero", "Frutiger Aero"),
    ("win98", "Classic 98"),
    ("luna", "Luna"),
    ("aqua", "Aqua"),
    ("system", "System"),
)

#: Legacy spellings/aliases accepted by the Theme preference and migrated to a
#: canonical palette key.  Row ids from older settings builds are accepted too.
_LEGACY_THEME_VALUES: dict[str, str] = {
    "system": "system",
    "auto": "system",
    "light": "light",
    "dark": "dark",
    "warm_paper": "light",
    "warm-paper": "light",
    "warm paper": "light",
    "warm": "light",
    "paper": "light",
    "slate": "dark",
    "high_contrast": "high_contrast",
    "high-contrast": "high_contrast",
    "high contrast": "high_contrast",
    "contrast": "high_contrast",
    "frutiger_aero": "frutiger_aero",
    "frutiger-aero": "frutiger_aero",
    "frutiger aero": "frutiger_aero",
    "win98": "win98",
    "win_98": "win98",
    "win-98": "win98",
    "classic 98": "win98",
    "classic_98": "win98",
    "luna": "luna",
    "aqua": "aqua",
}


def normalize_theme_value(raw: str | None) -> str:
    """Return the canonical palette key for ``raw``, falling back to ``light``."""
    if not raw:
        return "light"
    key = raw.strip().lower().replace("_", " ")
    if key in _LEGACY_THEME_VALUES:
        return _LEGACY_THEME_VALUES[key]
    # Theme names may arrive with underscores; retry with the canonical spelling.
    for value, label in THEME_OPTIONS:
        if key == value.replace("_", " ") or key == label.lower():
            return value
    return "light"


#: Group-title text, shared with the hint, per theme.
_GROUP_TITLE_TEXT: dict[ThemeName, str] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: Row-label text, per theme.
_ROW_LABEL_TEXT: dict[ThemeName, str] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: Row-hint text, per theme.
_HINT_TEXT: dict[ThemeName, str] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: Segmented control ground, text, hairline border and divider, per theme.
_SEG_FILL: dict[ThemeName, str] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}
_SEG_TEXT: dict[ThemeName, str] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_SEG_BORDER: dict[ThemeName, str] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_SEG_DIVIDER: dict[ThemeName, str] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}

#: Segmented button hover and active fills, per theme.
_SEG_HOVER_FILL: dict[ThemeName, str] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}
_SEG_ACTIVE_FILL: dict[ThemeName, str] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}

#: Footer button ground and text (the accent pair in every theme).
_DONE_FILL: dict[ThemeName, str] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_DONE_TEXT: dict[ThemeName, str] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}

#: The dialog design's font ladder, in pixels. The 11.5px/12.5px steps have
#: no Qt twin - a pixel size is an integer here (11/12).
_PANEL_FONT_PX = 13
_GROUP_TITLE_FONT_PX = 11
_LABEL_FONT_PX = 13
_HINT_FONT_PX = 11
_SEG_FONT_PX = 12


@dataclass(frozen=True, slots=True, kw_only=True)
class SettingsSegmentedRow:
    """
    One labelled row of mutually exclusive options.

    ``options`` is the verbatim ``(value, label)`` pair list; ``get``/``set``
    are the live preference accessors.
    """

    id: str
    label: str
    options: tuple[tuple[str, str], ...]
    get: Callable[[], str]
    set: Callable[[str], None]
    hint: str | None = None
    presentation: Literal["auto", "combo", "segmented"] = "auto"


SettingsRow = SettingsSegmentedRow


@dataclass(frozen=True, slots=True, kw_only=True)
class SettingsGroup:

    title: str
    rows: tuple[SettingsSegmentedRow, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class SettingsDialogOptions:

    groups: tuple[SettingsGroup, ...]
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class SegmentedRowHandle:
    """One built segmented row: widget, buttons and live ``refresh``.
    added for tests/callers."""

    row_id: str
    wrap: QWidget
    buttons: tuple[QPushButton, ...]
    refresh: Callable[[], None]


@dataclass(frozen=True, slots=True)
class SettingsDialogHandle:

    shell: DialogShell
    rows: tuple[SegmentedRowHandle, ...]
    done: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Close the dialog once; repeated calls are no-ops."""
        self.shell.close()


class ArrowFilter(QObject):

    def __init__(
        self,
        buttons: tuple[QPushButton, ...],
        index: int,
        set_value: Callable[[str], None],
        refresh: Callable[[], None],
    ) -> None:
        super().__init__(buttons[index])
        self._buttons = buttons
        self._index = index
        self._set_value = set_value
        self._refresh = refresh

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        if event.type() != QEvent.Type.KeyPress or not isinstance(event, QKeyEvent):
            return False
        key = event.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            d = 1
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            d = -1
        else:
            return False
        n = len(self._buttons)  # - wrap: ``(i + d + n) % n``
        nxt = self._buttons[(self._index + d + n) % n]
        self._set_value(str(nxt.property("sw_value")))  
        self._refresh()  
        nxt.setFocus()  
        return True  # handled: do not let the key reach the dialog


def _paint_label(
    label: QLabel,
    theme: ThemeName,
    hexes: dict[ThemeName, str],
    size_px: int,
    *,
    weight: QFont.Weight | None = None,
) -> None:
    """One label: the ``color`` and ``font-size``(/``font-weight``)."""
    label.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)}))
    font = label.font()
    font.setPixelSize(size_px)
    if weight is not None:
        font.setWeight(weight)
    label.setFont(font)


def _paint_group_title(label: QLabel, theme: ThemeName) -> None:
    """The group title: 11px bold, uppercase and 6% tracking."""
    _paint_label(
        label, theme, _GROUP_TITLE_TEXT, _GROUP_TITLE_FONT_PX, weight=QFont.Weight.Bold
    )
    font = label.font()
    font.setCapitalization(QFont.Capitalization.AllUppercase)  # ``text-transform``
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106.0)  # ``.06em``
    label.setFont(font)


def _paint_done(button: QPushButton, theme: ThemeName) -> None:
    """The Done button's chrome - 13px DemiBold on the accent ground.

    Shared with :mod:`solidwriting.ui.settings_window`, whose native window
    shows the very same button, so the two surfaces cannot drift apart.  The
    fill stays on the palette (native style resolves it) and the button does
    not paint a square auto-fill block behind its rounded face.
    """
    t = tokens_for(theme)
    font = button.font()
    font.setPixelSize(_PANEL_FONT_PX)
    font.setWeight(QFont.Weight.DemiBold)
    button.setFont(font)
    button.setPalette(  # the ground/border/ink triple
        palette_with(
            theme,
            {
                QPalette.ColorRole.Window: theme_pick(_DONE_FILL, theme),
                QPalette.ColorRole.Button: theme_pick(_DONE_FILL, theme),
                QPalette.ColorRole.ButtonText: theme_pick(_DONE_TEXT, theme),
                QPalette.ColorRole.Light: theme_pick(_DONE_FILL, theme),
                QPalette.ColorRole.Dark: theme_pick(_DONE_FILL, theme),
            },
        )
    )
    button.setAutoFillBackground(False)
    button.setMinimumHeight(max(button.minimumHeight(), 32))
    button.setStyleSheet(
        f"QPushButton {{ background: {t.accent_fill}; color: {t.accent_ink}; "
        f"border: 1px solid {t.accent_fill}; border-radius: 6px; padding: 6px 16px; }}"
        f"QPushButton:hover {{ background: {t.accent_hover_fill}; "
        f"border-color: {t.accent_hover_fill}; }}"
        f"QPushButton:pressed {{ background: {t.accent_hover_fill}; }}"
        f"QPushButton:focus {{ border: 1px solid {t.focus_ring}; }}"
    )


def _seg_palette(
    theme: ThemeName, *, active: bool = False, hover: bool = False
) -> QPalette:
    """One segment button: ground, ink and the divider.

    The divider reaches the ``Light``/``Mid``/``Dark`` roles, where a Qt style
    reads a bevel edge. ``active`` beats ``hover``.
    """
    if active:
        ground, ink = theme_pick(_SEG_ACTIVE_FILL, theme), theme_pick(_DONE_TEXT, theme)
    elif hover:
        ground, ink = theme_pick(_SEG_HOVER_FILL, theme), theme_pick(_SEG_TEXT, theme)
    else:
        ground, ink = theme_pick(_SEG_FILL, theme), theme_pick(_SEG_TEXT, theme)
    divider = theme_pick(_SEG_DIVIDER, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
            QPalette.ColorRole.Text: ink,
            QPalette.ColorRole.Light: divider,
            QPalette.ColorRole.Mid: divider,
            QPalette.ColorRole.Dark: divider,
        },
    )


class _SegHover(QObject):
    """Hover fill for segment buttons.

    ``Enter`` swaps an unchecked button to the hover palette (the checked
    one never hovers - ``.active`` wins the cascade); ``Leave`` restores the
    palette the checked state asks for, so a click that flips ``active``
    under the cursor is reflected on the way out.
    """

    def __init__(self, button: QPushButton, theme: ThemeName) -> None:
        super().__init__(button)
        self._button = button
        self._theme = theme
        self._hover = _seg_palette(theme, hover=True)
        button.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter and not self._button.isChecked():
            self._button.setPalette(self._hover)
            return False
        if etype == QEvent.Type.Leave:
            self._button.setPalette(_seg_palette(self._theme, active=self._button.isChecked()))
            return False
        return False


def build_settings_row(
    row: SettingsSegmentedRow, *, theme: ThemeName = "light", compact: bool = False
) -> SegmentedRowHandle:
    wrap = QWidget()
    wrap.setObjectName("sw-set-row")
    col = QVBoxLayout(wrap)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(6)

    lab = QLabel(row.label)  # ``sw-set-row-lab``
    lab.setObjectName("sw-set-row-lab")
    lab.setWordWrap(True)
    lab.setMinimumWidth(0)
    _paint_label(lab, theme, _ROW_LABEL_TEXT, _LABEL_FONT_PX, weight=QFont.Weight.DemiBold)
    col.addWidget(lab)
    if row.hint:
        hint = QLabel(row.hint)
        hint.setObjectName("sw-set-row-hint")
        hint.setWordWrap(True)
        hint.setMinimumWidth(0)
        _paint_label(hint, theme, _HINT_TEXT, _HINT_FONT_PX)
        col.addWidget(hint)

    seg = QWidget()
    seg.setObjectName("sw-set-seg")
    seg.setProperty("role", "radiogroup")
    seg.setAccessibleName(row.label)
    seg.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Window: theme_pick(_SEG_FILL, theme),
                QPalette.ColorRole.WindowText: theme_pick(_SEG_TEXT, theme),
            },
        )
    )
    seg.setAutoFillBackground(True)
    # ``align-self:flex-start``: hug the strip to its content.
    seg.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    if compact:
        seg_grid = QGridLayout(seg)
        seg_grid.setContentsMargins(0, 0, 0, 0)
        seg_grid.setSpacing(4)
    else:
        seg_lay = QHBoxLayout(seg)
        seg_lay.setContentsMargins(0, 0, 0, 0)
        seg_lay.setSpacing(0)

    group = QButtonGroup(seg)  # ``role="radio"`` exclusivity
    group.setExclusive(True)
    buttons: list[QPushButton] = []

    def refresh() -> None:
        """Re-read ``row.get``, then repaint the active, accessible and roving state."""
        cur = row.get()
        for b in buttons:
            on = str(b.property("sw_value")) == cur
            b.setProperty("active", bool(on))
            b.setProperty("aria_checked", "true" if on else "false")  
            b.setChecked(on)
            b.setFocusPolicy(  # - roving tabindex
                Qt.FocusPolicy.StrongFocus if on else Qt.FocusPolicy.NoFocus
            )
            b.setPalette(_seg_palette(theme, active=on))
            font = b.font()
            font.setWeight(QFont.Weight.DemiBold if on else QFont.Weight.Normal)
            b.setFont(font)

    def pick(value: str) -> None:
        row.set(value)
        refresh()

    for option_index, (value, option_label) in enumerate(row.options):
        b = QPushButton(option_label)  
        b.setCheckable(True)
        b.setProperty("sw_value", value)  # the button's data value
        b.setObjectName("sw-set-seg-btn")
        b.setAutoFillBackground(True)
        font = b.font()
        font.setPixelSize(_SEG_FONT_PX)
        b.setFont(font)
        group.addButton(b)
        buttons.append(b)
        b.clicked.connect(lambda _c=False, v=value: pick(v))  
        if compact:
            seg_grid.addWidget(b, option_index // 2, option_index % 2)
        else:
            seg_lay.addWidget(b)

    # - arrow-key navigation within the radiogroup (needs all buttons).
    final_buttons = tuple(buttons)
    for i, b in enumerate(buttons):
        b.installEventFilter(ArrowFilter(final_buttons, i, row.set, refresh))
        _SegHover(b, theme)

    refresh()  
    col.addWidget(seg)  
    return SegmentedRowHandle(
        row_id=row.id, wrap=wrap, buttons=final_buttons, refresh=refresh
    )


def show_settings_dialog(o: SettingsDialogOptions) -> SettingsDialogHandle:
    """Non-blocking; every control applies live; empty groups are skipped."""
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-set",
            title="Settings",
            width=460,
            body_gap=18,
            head_gap=0,
            on_close=o.on_close,
            theme=o.theme,
        )
    )
    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)
    shell.dialog.setFont(panel_font)
    settings_view_w, settings_view_h = dialog_viewport_size(shell.dialog)
    settings_compact = is_mobile_viewport(
        settings_view_w, settings_view_h, shell.dialog
    ) or (0 < settings_view_w < 520)

    built: list[SegmentedRowHandle] = []
    for group in o.groups:  
        if len(group.rows) == 0:  
            continue
        g = QWidget()  # a group container
        g.setObjectName("sw-set-group")
        g_lay = QVBoxLayout(g)
        g_lay.setContentsMargins(0, 0, 0, 0)
        g_lay.setSpacing(10)
        ttl = QLabel(group.title)  # ``sw-set-group-ttl``
        ttl.setObjectName("sw-set-group-ttl")
        _paint_group_title(ttl, o.theme)
        g_lay.addWidget(ttl)
        for row in group.rows:  
            built_row = build_settings_row(
                row, theme=o.theme, compact=settings_compact
            )
            built.append(built_row)
            g_lay.addWidget(built_row.wrap)
        shell.body_layout.addWidget(g)

    done = QPushButton("Done")  
    _paint_done(done, o.theme)
    shell.foot_layout.addWidget(done)
    done.clicked.connect(shell.close)  

    shell.show()
    done.setFocus()
    return SettingsDialogHandle(shell=shell, rows=tuple(built), done=done)
