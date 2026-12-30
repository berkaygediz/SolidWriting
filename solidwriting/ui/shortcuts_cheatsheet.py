# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The editing chords come from ``solidwriting.input.keymap.KEYMAP_ENTRIES`` - the same
declarative list the keymap handler is defined beside - so the design can't silently drift
from what the keys actually do."""
from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from solidwriting.input.keymap import KEYMAP_ENTRIES
from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_size,
)
from solidwriting.ui.mobile_sheet import is_mobile_viewport
from solidwriting.ui.native_theme import ThemeName, palette_with
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "IS_MAC",
    "ShortcutGroup",
    "ShortcutItem",
    "ShortcutRow",
    "ShortcutsCheatsheetHandle",
    "BuiltGroup",
    "keys_for",
    "show_shortcuts_cheatsheet",
]

IS_MAC: bool = sys.platform == "darwin"


def _heading_hex(theme: ThemeName) -> str:
    """Group-heading text, per theme, from the muted ink token."""
    if theme == "dark":
        return "#e6e6e6"
    return tokens_for(theme).ink_muted


def _label_hex(theme: ThemeName) -> str:
    """Row-label text, per theme."""
    if theme == "dark":
        return "#d0d0d0"
    return tokens_for(theme).ink_primary if theme != "light" else "#323130"


def _kbd_hexes(theme: ThemeName) -> dict[QPalette.ColorRole, str]:
    """Key-cap colours as palette roles, per theme."""
    if theme == "dark":
        return {
            QPalette.ColorRole.Window: "#1e1f22",
            QPalette.ColorRole.WindowText: "#d0d0d0",
            QPalette.ColorRole.Light: "#4a4a4a",
            QPalette.ColorRole.Dark: "#4a4a4a",
        }
    if theme != "light":
        t = tokens_for(theme)
        return {
            QPalette.ColorRole.Window: t.surface_subtle,
            QPalette.ColorRole.WindowText: t.ink_primary,
            QPalette.ColorRole.Light: t.border_strong,
            QPalette.ColorRole.Dark: t.border_strong,
        }
    return {
        QPalette.ColorRole.Window: "#f3f2f1",
        QPalette.ColorRole.WindowText: "#3c4043",
        QPalette.ColorRole.Light: "#d8d6d4",
        QPalette.ColorRole.Dark: "#d8d6d4",
    }


@dataclass(frozen=True, slots=True, kw_only=True)
class ShortcutItem:

    chord: str
    label: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ShortcutGroup:

    title: str
    items: tuple[ShortcutItem, ...]


@dataclass(frozen=True, slots=True)
class ShortcutRow:
    """One built row: the label, the ``<kbd>`` wrap and its rendered key texts.
    for tests/callers."""

    chord: str
    label: str
    key_texts: tuple[str, ...]
    lbl: QLabel
    keys: QWidget


@dataclass(frozen=True, slots=True)
class BuiltGroup:
    """One built group: title, widget and rows."""

    title: str
    widget: QWidget
    rows: tuple[ShortcutRow, ...]


@dataclass(frozen=True, slots=True)
class ShortcutsCheatsheetHandle:

    shell: DialogShell
    groups: tuple[BuiltGroup, ...]

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Close the dialog once; repeated calls are no-ops."""
        self.shell.close()


def keys_for(chord: str, *, mac: bool = IS_MAC) -> tuple[str, ...]:
    """
    ``Ctrl+Shift+Z`` as platform-appropriate ``<kbd>`` texts.

    Returns the texts (the widget half lives in :func:`_keys_widget`)."""
    raw = chord
    trailing_plus = raw.endswith("++")
    if trailing_plus:
        raw = raw[:-1]
    parts = [p for p in raw.split("+") if p]
    if trailing_plus:
        parts.append("+")
    out: list[str] = []
    for part in parts:
        if mac:
            if part in ("Ctrl", "Mod"):
                out.append("⌘")
            elif part == "Alt":
                out.append("⌥")
            elif part == "Shift":
                out.append("⇧")
            else:
                out.append(part)
        else:
            out.append("Ctrl" if part == "Mod" else part)
    return tuple(out)


def _builtin_groups() -> tuple[ShortcutGroup, ...]:

    def items_for(*labels: str) -> tuple[ShortcutItem, ...]:
        return tuple(
            ShortcutItem(chord=e.chord, label=e.label)
            for e in KEYMAP_ENTRIES
            if e.label in labels
        )

    return (
        ShortcutGroup(  # Bold/Italic/Underline/Strikethrough
            title="Formatting",
            items=(
                *items_for("Bold", "Italic", "Underline"),
                ShortcutItem(chord="Ctrl+Shift+X", label="Strikethrough"),
            ),
        ),
        ShortcutGroup(  # Undo/Redo
            title="History",
            items=items_for("Undo", "Redo"),
        ),
        ShortcutGroup(  # any entry whose label contains "break"
            title="Breaks",
            items=tuple(
                ShortcutItem(chord=e.chord, label=e.label)
                for e in KEYMAP_ENTRIES
                if "break" in e.label
            ),
        ),
        ShortcutGroup(
            title="Clipboard",
            items=(
                ShortcutItem(chord="Ctrl+X", label="Cut"),
                ShortcutItem(chord="Ctrl+C", label="Copy"),
                ShortcutItem(chord="Ctrl+V", label="Paste"),
                ShortcutItem(chord="Ctrl+A", label="Select all"),
            ),
        ),
        ShortcutGroup(
            title="Lists",
            items=(
                ShortcutItem(chord="Tab", label="Demote list item"),
                ShortcutItem(chord="Shift+Tab", label="Promote list item"),
            ),
        ),
        ShortcutGroup(
            title="Navigation & Find",
            items=(
                ShortcutItem(chord="Ctrl+F", label="Find"),
                ShortcutItem(chord="Ctrl+H", label="Find & replace"),
                ShortcutItem(chord="Ctrl+G", label="Go to page"),
                ShortcutItem(chord="Ctrl+Click", label="Open hyperlink / TOC"),
            ),
        ),
        ShortcutGroup(
            title="View & Zoom",
            items=(
                ShortcutItem(chord="Ctrl++", label="Zoom in"),
                ShortcutItem(chord="Ctrl+-", label="Zoom out"),
                ShortcutItem(chord="Ctrl+F1", label="Collapse / expand ribbon"),
            ),
        ),
        ShortcutGroup(
            title="Application",
            items=(
                ShortcutItem(chord="Ctrl+N", label="New document"),
                ShortcutItem(chord="Ctrl+O", label="Open document"),
                ShortcutItem(chord="Ctrl+S", label="Save"),
                ShortcutItem(chord="Ctrl+Shift+S", label="Save as"),
                ShortcutItem(chord="Ctrl+P", label="Print"),
                ShortcutItem(chord="Ctrl+K", label="Command palette"),
                ShortcutItem(chord="Ctrl+/", label="Keyboard shortcuts"),
            ),
        ),
    )


def _keys_widget(chord: str, *, mac: bool, theme: ThemeName) -> tuple[QWidget, tuple[str, ...]]:
    texts = keys_for(chord, mac=mac)
    wrap = QWidget()
    wrap.setObjectName("keys")  # the wrapper carries the object name
    lay = QHBoxLayout(wrap)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(3)
    palette = palette_with(theme, _kbd_hexes(theme))
    for text in texts:
        k = QLabel(text)
        k.setObjectName("kbd")
        # background fill + the border as a raised box.
        k.setAutoFillBackground(True)
        k.setFrameStyle(QFrame.Shape.Box | QFrame.Shadow.Raised)
        k.setPalette(palette)
        lay.addWidget(k)
    return wrap, texts


def _build_group(group: ShortcutGroup, *, mac: bool, theme: ThemeName) -> BuiltGroup:
    widget = QWidget()
    widget.setObjectName("sw-keys-group")
    col = QVBoxLayout(widget)
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(6)

    h = QLabel(group.title)  # ``<h3>``
    # ``text-transform:uppercase`` has no QSS form - QFont does the same
    # ``font-weight:700`` becomes the same font's bold flag.
    font = h.font()
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    font.setBold(True)
    h.setFont(font)
    h.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: _heading_hex(theme)}))
    col.addWidget(h)

    rows: list[ShortcutRow] = []
    label_palette = palette_with(theme, {QPalette.ColorRole.WindowText: _label_hex(theme)})
    for item in group.items:
        row = QWidget()
        row.setObjectName("sw-keys-row")
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 3, 0, 3)
        line.setSpacing(12)
        lbl = QLabel(item.label)  # ``<span class="lbl">``
        lbl.setObjectName("lbl")
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setPalette(label_palette)
        line.addWidget(lbl, 1)
        keys, texts = _keys_widget(item.chord, mac=mac, theme=theme)  
        line.addWidget(keys, 0)
        col.addWidget(row)
        rows.append(
            ShortcutRow(
                chord=item.chord,
                label=item.label,
                key_texts=texts,
                lbl=lbl,
                keys=keys,
            )
        )
    return BuiltGroup(title=group.title, widget=widget, rows=tuple(rows))


def show_shortcuts_cheatsheet(
    extra_groups: Sequence[ShortcutGroup] = (),
    *,
    on_close: Callable[[], None] | None = None,
    theme: ThemeName = "light",
) -> ShortcutsCheatsheetHandle:
    """
    ``extra_groups`` (for example embedder commands with keybindings) are
    appended after the built-ins; groups with no items are dropped.
    """
    groups = [
        g for g in (*_builtin_groups(), *extra_groups) if len(g.items) > 0
    ]

    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-keys",
            title="Keyboard shortcuts",
            min_width=320,
            width=740,
            on_close=on_close,
            theme=theme,
        )
    )
    shell.body_layout.setContentsMargins(16, 4, 16, 16)
    shell.body_layout.setSpacing(10)

    search = QLineEdit()
    search.setObjectName("sw-keys-search")
    search.setPlaceholderText("Filter shortcuts...")
    search.setClearButtonEnabled(True)
    search.setFixedHeight(28)
    shell.body_layout.addWidget(search)

    built = tuple(_build_group(g, mac=IS_MAC, theme=theme) for g in groups)

    scroll = QScrollArea()
    scroll.setObjectName("sw-keys-scroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    view_w, view_h = dialog_viewport_size(shell.dialog)
    compact_columns = is_mobile_viewport(view_w, view_h, shell.dialog) or view_w < 560
    grid_host = QWidget(scroll)
    grid = QGridLayout(grid_host)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(28)
    grid.setVerticalSpacing(14)
    per_column = len(built) if compact_columns else (len(built) + 1) // 2
    for i, g in enumerate(built):
        column = 0 if i < per_column else 1
        row = i if i < per_column else i - per_column
        grid.addWidget(g.widget, row, column, Qt.AlignmentFlag.AlignTop)
    if compact_columns:
        grid.setColumnStretch(0, 1)
    scroll.setWidget(grid_host)
    shell.body_layout.addWidget(scroll, 1)

    def _apply_filter(query: str) -> None:
        q = query.strip().casefold()
        for g in built:
            group_hit = bool(q) and q in g.title.casefold()
            any_row = False
            for r in g.rows:
                row_widget = r.lbl.parentWidget()
                hit = (not q) or group_hit or q in r.label.casefold() or q in r.chord.casefold()
                if row_widget is not None:
                    row_widget.setVisible(hit)
                any_row |= hit
            g.widget.setVisible(any_row)

    search.textChanged.connect(_apply_filter)

    shell.show()
    return ShortcutsCheatsheetHandle(shell=shell, groups=built)
