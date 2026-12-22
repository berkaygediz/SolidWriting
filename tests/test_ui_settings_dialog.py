# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.settings_dialog - the Settings dialog.

- palette roles carry the dialog colours on the widgets
              that paint them
- the row / group / options interfaces
- ``segmented`` - label + hint + radiogroup strip, live ``get``/``set``
              refresh, roving-tabindex arrow navigation
- ``show_settings_dialog`` - empty groups skipped, Done closes the shell

Test discipline: offscreen, synthetic key events only, no event loop, no
clipboard; the surface stack is drained before and after every test."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFont, QKeyEvent, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from solidwriting.ui.settings_dialog import (
    SettingsDialogHandle,
    SettingsDialogOptions,
    SettingsGroup,
    SettingsRow,
    SettingsSegmentedRow,
    show_settings_dialog,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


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


class _Theme:
    """the ``get``/``set`` preference accessors around one value."""

    def __init__(self) -> None:
        self.value = "light"
        self.applied: list[str] = []
        self.close_calls = 0

    def get(self) -> str:
        return self.value

    def set(self, new_value: str) -> None:
        self.value = new_value
        self.applied.append(new_value)

    def on_close(self) -> None:
        self.close_calls += 1


def _row(theme: _Theme) -> SettingsSegmentedRow:
    """one segmented row with a hint and three options ."""
    return SettingsSegmentedRow(
        id="appearance.theme",
        label="Theme",
        hint="Applied immediately",
        options=(("light", "Light"), ("dark", "Dark"), ("system", "Match system")),
        get=theme.get,
        set=theme.set,
    )


def _open(
    *, with_empty_group: bool = True, with_close: bool = True, theme_name: str = "light"
) -> tuple[SettingsDialogHandle, _Theme]:
    """show the dialog over an ``Appearance`` group (plus an empty one)."""
    theme = _Theme()
    groups = [SettingsGroup(title="Appearance", rows=(_row(theme),))]
    if with_empty_group:
        groups.append(SettingsGroup(title="Ignored", rows=()))  # - skipped
    options: dict[str, object] = {"groups": tuple(groups), "theme": theme_name}
    if with_close:
        options["on_close"] = theme.on_close
    handle = show_settings_dialog(SettingsDialogOptions(**options))  # type: ignore[arg-type]
    return handle, theme


def _key(widget: QPushButton, key: Qt.Key) -> bool:
    """Send a key press; ``True`` means the event was claimed."""
    event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)
    return event.isAccepted()


def test_the_dialog_wears_no_stylesheet_and_paints_its_colours_from_the_palette() -> None:
    """No sheet on the dialog; the inactive hexes live on palette roles."""
    handle, _theme = _open()
    assert handle.dialog.styleSheet() == ""
    assert handle.dialog.font().pixelSize() == 13  # reference ``font:13px/1.5``

    # NATIVE TITLE BAR: the inactive ``.sw-set-head h2`` title label and the
    # ``.sw-set-x`` button have no in-dialog twin any more - the window name
    # and the close control ride the OS title bar (no sheet either).
    assert handle.shell.head is None
    assert handle.shell.title_el is None
    assert handle.shell.close_btn is None
    assert handle.dialog.windowTitle() == "Settings"

    labels = {lab.text(): lab for lab in handle.dialog.findChildren(QLabel)}
    ttl = labels["Appearance"]  # reference ``.sw-set-group-ttl``
    assert _hex(ttl, QPalette.ColorRole.WindowText) == "#52525b"
    assert ttl.font().pixelSize() == 11  # ``font-size:11px``
    assert ttl.font().weight() == QFont.Weight.Bold  # ``font-weight:700``
    assert ttl.font().capitalization() == QFont.Capitalization.AllUppercase
    row_lab = labels["Theme"]  # reference ``.sw-set-row-lab``
    assert _hex(row_lab, QPalette.ColorRole.WindowText) == "#18181b"
    assert row_lab.font().pixelSize() == 13  # ``font-size:13px``
    hint = labels["Applied immediately"]  # reference ``.sw-set-row-hint``
    assert _hex(hint, QPalette.ColorRole.WindowText) == "#52525b"
    assert hint.font().pixelSize() == 11  # ``font-size:11.5px`` floors to 11

    strip = handle.rows[0].buttons[0].parentWidget()  # reference ``.sw-set-seg``
    assert strip.autoFillBackground() is True
    assert _hex(strip, QPalette.ColorRole.Window) == "#f1f1ee"
    done = handle.done  # reference ``.sw-set-foot button``
    assert _hex(done, QPalette.ColorRole.Button) == "#1d4ed8"
    assert _hex(done, QPalette.ColorRole.ButtonText) == "#ffffff"
    assert done.font().pixelSize() == 13
    handle.close()


def test_the_active_segment_wears_the_retired_active_hexes_and_rest_swap() -> None:
    """The active segment wears the inactive active hexes and rest swap."""
    handle, pref = _open()
    strip_buttons = handle.rows[0].buttons
    active, other = strip_buttons[0], strip_buttons[1]  # pref starts on "light"
    assert _hex(active, QPalette.ColorRole.Button) == "#1d4ed8"  # ``.active``
    assert _hex(active, QPalette.ColorRole.ButtonText) == "#ffffff"
    assert active.font().weight() == QFont.Weight.DemiBold
    assert _hex(other, QPalette.ColorRole.Button) == "#f1f1ee"  # rest
    assert _hex(other, QPalette.ColorRole.ButtonText) == "#18181b"
    assert _hex(other, QPalette.ColorRole.Light) == "#d4d4d8"  # ``border-right``
    assert _hex(other, QPalette.ColorRole.Dark) == "#d4d4d8"
    assert other.font().pixelSize() == 12  # ``font-size:12.5px`` floors to 12

    assert QApplication.sendEvent(other, QEvent(QEvent.Type.Enter))
    assert _hex(other, QPalette.ColorRole.Button) == "#ecece8"  # ``:hover``
    assert QApplication.sendEvent(other, QEvent(QEvent.Type.Leave))
    assert _hex(other, QPalette.ColorRole.Button) == "#f1f1ee"  # Leave restores

    other.click()  # - apply LIVE, repaint: "dark" is now the active one
    assert pref.applied == ["dark"]
    assert _hex(other, QPalette.ColorRole.Button) == "#1d4ed8"
    assert _hex(active, QPalette.ColorRole.Button) == "#f1f1ee"
    handle.close()


def test_the_dark_theme_paints_the_settings_dialog_with_the_dark_hexes() -> None:
    """The inactive ``:root[data-theme="dark"]`` twin, role by role."""
    handle, _theme = _open(theme_name="dark")
    assert handle.dialog.styleSheet() == ""
    assert _hex(handle.dialog, QPalette.ColorRole.Window) == "#1e1f22"  
    labels = {lab.text(): lab for lab in handle.dialog.findChildren(QLabel)}
    # NATIVE TITLE BAR: the dark title ink has no in-dialog label any
    # more - the window name + × live in the OS title bar; the dialog ground
    # above carries the dark theme instead.
    assert handle.shell.title_el is None
    assert handle.dialog.windowTitle() == "Settings"
    assert (  # ``.sw-set-group-ttl`` / ``.sw-set-row-hint``
        _hex(labels["Appearance"], QPalette.ColorRole.WindowText) == "#b0b7c3"
    )
    assert _hex(labels["Theme"], QPalette.ColorRole.WindowText) == "#dfe1e5"  
    assert _hex(labels["Applied immediately"], QPalette.ColorRole.WindowText) == "#b0b7c3"

    strip = handle.rows[0].buttons[0].parentWidget()  # ``.sw-set-seg``
    assert _hex(strip, QPalette.ColorRole.Window) == "#18191c"
    active, other = handle.rows[0].buttons[0], handle.rows[0].buttons[1]
    assert _hex(active, QPalette.ColorRole.Button) == "#548af7"  # ``.active``
    assert _hex(active, QPalette.ColorRole.ButtonText) == "#0b1220"
    assert _hex(other, QPalette.ColorRole.Button) == "#18191c"  # rest
    assert _hex(other, QPalette.ColorRole.ButtonText) == "#dfe1e5"
    assert _hex(other, QPalette.ColorRole.Light) == "#3c4049"  # ``border-right-color``
    assert _hex(handle.done, QPalette.ColorRole.Button) == "#548af7"  # foot button
    handle.close()


def test_settings_row_is_the_segmented_row_type_alias() -> None:
    """``type SettingsRow = SettingsSegmentedRow``."""
    assert SettingsRow is SettingsSegmentedRow


def test_an_empty_group_is_skipped_and_the_body_holds_one_group() -> None:
    """An empty group is skipped and the body holds one group."""
    handle, _theme = _open(with_empty_group=True)
    assert handle.shell.body_layout.count() == 1  # only the non-empty group is added
    titles = [lab.text() for lab in handle.dialog.findChildren(QLabel)]
    assert "Appearance" in titles
    assert "Ignored" not in titles  # never built ( ``continue``)
    handle.close()


def test_the_row_builds_its_label_hint_and_radiogroup_strip() -> None:
    """The label, optional hint, and the accessible radio group."""
    handle, _theme = _open()
    row = handle.rows[0]
    assert row.row_id == "appearance.theme"
    assert [lab.text() for lab in row.wrap.findChildren(QLabel)] == [
        "Theme",
        "Applied immediately",
    ]  

    strips = [
        w for w in row.wrap.findChildren(QWidget) if w.property("role") == "radiogroup"
    ]
    assert len(strips) == 1  # one radio group
    assert strips[0].accessibleName() == "Theme"  # the group's accessible name

    assert [b.text() for b in row.buttons] == ["Light", "Dark", "Match system"]  
    assert [b.property("sw_value") for b in row.buttons] == ["light", "dark", "system"]  
    assert all(b.objectName() == "sw-set-seg-btn" for b in row.buttons)  
    handle.close()


def test_the_active_segment_carries_class_aria_and_roving_focus() -> None:
    """Repaint the ``active`` property, ``aria-checked`` and ``tabIndex``."""
    handle, _theme = _open()
    buttons = handle.rows[0].buttons
    assert [b.property("active") for b in buttons] == [True, False, False]
    assert [b.property("aria_checked") for b in buttons] == ["true", "false", "false"]  
    assert [b.focusPolicy() == Qt.FocusPolicy.StrongFocus for b in buttons] == [
        True,
        False,
        False,
    ]  # - roving tabindex
    assert [b.isChecked() for b in buttons] == [True, False, False]  # ``role="radio"``
    handle.close()


def test_clicking_a_segment_applies_live_and_repaints() -> None:
    """``row.set(o.value); refresh;`` with no Apply."""
    handle, theme = _open()
    buttons = handle.rows[0].buttons
    buttons[1].click()
    assert theme.applied == ["dark"]  # applied LIVE, dialog stays open
    assert theme.value == "dark"
    assert has_open_surface() is True  # still open - does not close
    assert [b.property("active") for b in buttons] == [False, True, False]
    assert [b.property("aria_checked") for b in buttons] == ["false", "true", "false"]
    assert [b.focusPolicy() == Qt.FocusPolicy.StrongFocus for b in buttons] == [
        False,
        True,
        False,
    ]
    handle.close()


def test_arrow_keys_wrap_within_the_group_and_other_keys_are_ignored() -> None:
    """Arrows are consumed; any other key ``return``s."""
    handle, theme = _open()
    buttons = handle.rows[0].buttons

    assert _key(buttons[0], Qt.Key.Key_Right) is True  # claimed
    assert theme.applied == ["dark"]  # the NEXT option is set

    assert _key(buttons[1], Qt.Key.Key_Down) is True  # Down behaves like Right
    assert theme.applied == ["dark", "system"]

    assert _key(buttons[2], Qt.Key.Key_Right) is True  # - wraps modulo the group size
    assert theme.applied == ["dark", "system", "light"]

    assert _key(buttons[0], Qt.Key.Key_Left) is True  # - Left/Up step backward
    assert theme.applied == ["dark", "system", "light", "system"]

    applied = list(theme.applied)
    assert _key(buttons[0], Qt.Key.Key_A) is False  # ``else return;`` - not consumed
    assert theme.applied == applied
    handle.close()


def test_the_refresh_callable_rereads_get_after_an_external_change() -> None:
    """``refresh`` re-reads ``row.get`` on demand."""
    handle, theme = _open()
    row = handle.rows[0]
    buttons = row.buttons
    assert buttons[0].property("active") is True

    theme.value = "dark"  # changed outside the dialog (no click, no key)
    row.refresh()  # the ``refresh`` closure stays reachable
    assert buttons[0].property("active") is False
    assert buttons[1].property("active") is True
    assert buttons[1].focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert buttons[1].isChecked() is True
    handle.close()


def test_done_closes_the_dialog_and_on_close_runs_exactly_once() -> None:
    """Done closes the dialog and on close runs exactly once."""
    handle, theme = _open()
    assert handle.done.text() == "Done"
    assert handle.dialog.focusWidget() is handle.done  # ``done.focus``

    handle.done.click()
    assert not has_open_surface()
    assert theme.close_calls == 1

    handle.close()  # idempotent - the shell's close
    assert theme.close_calls == 1
    assert not has_open_surface()


def test_a_row_without_a_hint_builds_no_hint_label() -> None:
    """A row with a hint appends the hint to the wrapper."""
    theme = _Theme()
    row = SettingsSegmentedRow(
        id="units.length",
        label="Measurement units",
        options=(("mm", "Millimeters"), ("in", "Inches")),
        get=theme.get,
        set=theme.set,
    )
    handle = show_settings_dialog(
        SettingsDialogOptions(groups=(SettingsGroup(title="Document", rows=(row,)),))
    )
    built = handle.rows[0]
    assert [lab.text() for lab in built.wrap.findChildren(QLabel)] == ["Measurement units"]
    assert [b.text() for b in built.buttons] == ["Millimeters", "Inches"]
    handle.close()


def test_the_handle_is_frozen_and_exposes_the_shell() -> None:
    """``void`` return plus the widgets."""
    handle, _theme = _open(with_close=False)
    assert dataclasses.is_dataclass(SettingsDialogHandle)
    assert not hasattr(handle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        handle.done = handle.done  # type: ignore[misc]
    assert handle.dialog is handle.shell.dialog
    handle.close()
