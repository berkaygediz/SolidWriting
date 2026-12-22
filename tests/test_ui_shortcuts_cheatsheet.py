# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.shortcuts_cheatsheet - the Ctrl+/ cheat sheet.

- ``interface ShortcutGroup`` + the ``{chord,label}`` item shape - ``isMac`` - ``keysFor`` -
platform-appropriate ``<kbd>`` texts - the built-in groups (KEYMAP_ENTRIES filters +
literals), ``extraGroups`` appended, empty groups dropped - the dialog-shell hookup
(``sw-keys`` prefix/id/title) - the group/row/keycap structure the layout: head/body padding,
a two-column grid and the row gap
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QLabel, QWidget

from solidwriting.input.keymap import KEYMAP_ENTRIES
from solidwriting.ui.shortcuts_cheatsheet import (
    ShortcutGroup,
    ShortcutItem,
    ShortcutsCheatsheetHandle,
    keys_for,
    show_shortcuts_cheatsheet,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


def _open(*, extra: tuple[ShortcutGroup, ...] = (), with_close: bool = True) -> tuple[
    ShortcutsCheatsheetHandle, list[int]
]:
    """show the sheet; ``extra`` goes to ``extraGroups`` ."""
    calls: list[int] = []
    kwargs: dict[str, object] = {"extra_groups": extra}
    if with_close:
        kwargs["on_close"] = lambda: calls.append(1)
    handle = show_shortcuts_cheatsheet(**kwargs)  # type: ignore[arg-type]
    return handle, calls


def test_the_dialog_wears_no_stylesheet_and_paints_its_colours_from_the_palette() -> None:
    """The dialog wears no stylesheet and paints its colours from the palette."""
    handle, _calls = _open()
    assert handle.dialog.styleSheet() == ""
    group = handle.groups[0]
    heading = group.widget.findChildren(QLabel)[0]
    # `.sw-keys-group h3` (inactive): #5f6670, bold, uppercase at paint time.
    assert heading.palette().color(QPalette.ColorRole.WindowText).name() == "#52525b"
    assert heading.font().bold() is True
    assert heading.styleSheet() == ""
    row = group.rows[0]
    # `.sw-keys-row .lbl` (inactive): #323130.
    assert row.lbl.palette().color(QPalette.ColorRole.WindowText).name() == "#323130"
    # `.sw-keys-row kbd` (inactive): #f3f2f1 fill, #3c4043 text, #d8d6d4 border.
    kbd = row.keys.findChildren(QLabel)[0]
    kbd_pal = kbd.palette()
    assert kbd_pal.color(QPalette.ColorRole.Window).name() == "#f3f2f1"
    assert kbd_pal.color(QPalette.ColorRole.WindowText).name() == "#3c4043"
    assert kbd_pal.color(QPalette.ColorRole.Light).name() == "#d8d6d4"
    assert kbd_pal.color(QPalette.ColorRole.Dark).name() == "#d8d6d4"
    assert kbd.autoFillBackground() is True
    assert kbd.styleSheet() == ""
    handle.close()


def test_the_dark_theme_paints_the_same_roles_with_the_dark_hexes() -> None:
    """The inactive sheet's dark twins: #d0d0d0 label/keys, #1e1f22 key fill."""
    handle = show_shortcuts_cheatsheet(theme="dark")
    assert handle.dialog.styleSheet() == ""
    group = handle.groups[0]
    heading = group.widget.findChildren(QLabel)[0]
    assert heading.palette().color(QPalette.ColorRole.WindowText).name() == "#e6e6e6"
    kbd = group.rows[0].keys.findChildren(QLabel)[0]
    kbd_pal = kbd.palette()
    assert kbd_pal.color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert kbd_pal.color(QPalette.ColorRole.WindowText).name() == "#d0d0d0"
    assert kbd_pal.color(QPalette.ColorRole.Light).name() == "#4a4a4a"
    assert group.rows[0].lbl.palette().color(QPalette.ColorRole.WindowText).name() == "#d0d0d0"
    handle.close()


def test_keys_for_renders_chords_as_platform_kbd_texts() -> None:
    """``Mod``→``Ctrl`` on non-Mac, ⌘/⌥/⇧ on Mac."""
    # - non-Mac: only ``Mod`` is rewritten.
    assert keys_for("Ctrl+Shift+Z", mac=False) == ("Ctrl", "Shift", "Z")
    assert keys_for("Mod+Z", mac=False) == ("Ctrl", "Z")
    assert keys_for("Tab", mac=False) == ("Tab",)
    # - Mac: Ctrl/Mod→⌘, Alt→⌥, Shift→⇧, everything else verbatim.
    assert keys_for("Ctrl+B", mac=True) == ("⌘", "B")
    assert keys_for("Mod+Alt+Shift+X", mac=True) == ("⌘", "⌥", "⇧", "X")
    assert keys_for("Ctrl+/", mac=True) == ("⌘", "/")


def test_the_builtin_groups_come_from_keymap_entries_and_the_literal_lists() -> None:
    """The builtin groups come from keymap entries and the editor shortcuts."""
    handle, _calls = _open()
    assert [g.title for g in handle.groups] == [
        "Formatting",
        "History",
        "Breaks",
        "Clipboard",
        "Lists",
        "Navigation & Find",
        "View & Zoom",
        "Application",
    ]
    formatting = [(r.chord, r.label) for r in handle.groups[0].rows]
    assert formatting == [
        *[(e.chord, e.label) for e in KEYMAP_ENTRIES if e.label in ("Bold", "Italic", "Underline")],
        ("Ctrl+Shift+X", "Strikethrough"),
    ]
    history = [r.label for r in handle.groups[1].rows]
    assert history == [e.label for e in KEYMAP_ENTRIES if e.label in ("Undo", "Redo")]
    breaks = [(r.chord, r.label) for r in handle.groups[2].rows]
    assert breaks == [(e.chord, e.label) for e in KEYMAP_ENTRIES if "break" in e.label]
    assert [(r.chord, r.label) for r in handle.groups[3].rows] == [
        ("Ctrl+X", "Cut"),
        ("Ctrl+C", "Copy"),
        ("Ctrl+V", "Paste"),
        ("Ctrl+A", "Select all"),
    ]
    assert [(r.chord, r.label) for r in handle.groups[4].rows] == [
        ("Tab", "Demote list item"),
        ("Shift+Tab", "Promote list item"),
    ]
    assert [(r.chord, r.label) for r in handle.groups[5].rows] == [
        ("Ctrl+F", "Find"),
        ("Ctrl+H", "Find & replace"),
        ("Ctrl+G", "Go to page"),
        ("Ctrl+Click", "Open hyperlink / TOC"),
    ]
    assert [(r.chord, r.label) for r in handle.groups[6].rows] == [
        ("Ctrl++", "Zoom in"),
        ("Ctrl+-", "Zoom out"),
        ("Ctrl+F1", "Collapse / expand ribbon"),
    ]
    assert [(r.chord, r.label) for r in handle.groups[7].rows] == [
        ("Ctrl+N", "New document"),
        ("Ctrl+O", "Open document"),
        ("Ctrl+S", "Save"),
        ("Ctrl+Shift+S", "Save as"),
        ("Ctrl+P", "Print"),
        ("Ctrl+K", "Command palette"),
        ("Ctrl+/", "Keyboard shortcuts"),
    ]
    handle.close()


def test_empty_groups_are_dropped_and_extra_groups_are_appended_last() -> None:
    """``...extraGroups`` then ``items.length > 0``."""
    extra = ShortcutGroup(
        title="Embedder",
        items=(ShortcutItem(chord="Ctrl+Alt+E", label="Export chunk"),),
    )
    empty = ShortcutGroup(title="Ignored", items=())
    handle, _calls = _open(extra=(extra, empty))
    titles = [g.title for g in handle.groups]
    assert titles[-1] == "Embedder"  # - appended after the built-ins
    assert "Ignored" not in titles  # - empty item lists are filtered out
    assert [r.label for r in handle.groups[-1].rows] == ["Export chunk"]
    handle.close()


def test_the_group_and_row_structure_builds_labels_and_kbd_keys() -> None:
    """Group div, h3, row, ``.lbl``, ``.keys``."""
    handle, _calls = _open()
    first = handle.groups[0]
    assert first.widget.objectName() == "sw-keys-group"  
    heading = first.widget.findChildren(QLabel)[0]
    assert heading.text() == "Formatting"
    row = first.rows[0]
    assert row.lbl.objectName() == "lbl"  
    assert row.keys.objectName() == "keys"
    assert [k.text() for k in row.keys.findChildren(QLabel)] == list(row.key_texts)
    assert row.key_texts == ("Ctrl", "B")  # - one keycap per "+" part
    assert all(k.objectName() == "kbd" for k in row.keys.findChildren(QLabel))
    handle.close()


def test_the_unmapped_element_rules_are_applied_to_the_built_labels() -> None:
    """The inactive ``h3``/``kbd`` element rules now reach the labels as palettes.

    Those selectors named tokens with no Qt element mapping, so native theming moves
    them onto the built labels' own palettes (the same colours, no sheet).
    """
    handle, _calls = _open()
    group = handle.groups[0]
    heading = group.widget.findChildren(QLabel)[0]
    assert heading.palette().color(QPalette.ColorRole.WindowText).name() == "#52525b"
    kbd = group.rows[0].keys.findChildren(QLabel)[0]
    assert kbd.palette().color(QPalette.ColorRole.Window).name() == "#f3f2f1"
    assert kbd.palette().color(QPalette.ColorRole.WindowText).name() == "#3c4043"
    # ``text-transform:uppercase`` → QFont capitalization, text unchanged.
    assert heading.text() == "Formatting"
    handle.close()


def test_the_body_padding_and_the_two_column_grid_match_the_metrics() -> None:
    """The body padding and the two column grid match the style.

NATIVE TITLE BAR: the inactive head row (header padding) is gone -
    the sheet has no ``head_extras``, hence no ``head_layout`` - so the body
    padding leads the scaffold."""
    handle, _calls = _open()
    assert handle.shell.head_layout is None
    margins = handle.shell.body_layout.contentsMargins()
    assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (16, 4, 16, 16)
    scroll_item = handle.shell.body_layout.itemAt(1)
    assert scroll_item is not None
    scroll_area = scroll_item.widget()
    assert scroll_area is not None and scroll_area.objectName() == "sw-keys-scroll"
    inner = scroll_area.widget()
    assert inner is not None
    grid = inner.layout()
    assert grid is not None
    # 8 built-in groups -> 4 in column 0, 4 in column 1 (column balance).
    assert grid.columnCount() == 2
    assert grid.rowCount() == 4
    assert grid.count() == 8
    assert grid.horizontalSpacing() == 28
    assert grid.verticalSpacing() == 14
    handle.close()


def test_the_dialog_carries_the_native_title_and_the_os_close_closes_once() -> None:
    """``title: "Keyboard shortcuts"``; shell close.

NATIVE TITLE BAR: the title rides ``windowTitle`` (the OS title bar), and
    the inactive in-dialog × is replaced by the OS × route -
    ``closeEvent`` → ``on_window_close`` → the once-only ``close()``."""
    handle, calls = _open()
    assert handle.dialog.accessibleName() == "Keyboard shortcuts"
    assert handle.shell.title_el is None
    assert handle.dialog.windowTitle() == "Keyboard shortcuts"
    assert has_open_surface() is True

    handle.dialog.close()  # the native × (the shell's close-once closure)
    assert not has_open_surface()
    assert calls == [1]

    handle.close()  # idempotent - the shell's close
    assert calls == [1]


def test_the_handle_is_frozen_and_exposes_the_shell() -> None:
    """``void`` return plus the widgets."""
    handle, _calls = _open(with_close=False)
    assert dataclasses.is_dataclass(ShortcutsCheatsheetHandle)
    assert not hasattr(handle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        handle.groups = handle.groups  # type: ignore[misc]
    assert handle.dialog is handle.shell.dialog
    assert isinstance(handle.groups[0].widget, QWidget)
    handle.close()
