# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.input_dialog - the styled single-line prompt.

- ``InputDialogOptions``
- unique ``sw-input-field-N`` ids
- shell scaffold + label/input/error body + Cancel/``primary`` OK foot
- ``validate_now`` - error text, ``invalid`` flag, ``ok`` disabled state
- ``submit`` - validate first, close, then ``onSubmit(value)``
- ``input``/``keydown``(Enter)/Cancel/OK wiring
- validate once, then focus + select the field

Test discipline: offscreen, synthetic events only, no event loop, no clipboard;
the surface stack is drained before and after every test."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QPalette
from PySide6.QtWidgets import QApplication

from solidwriting.ui.input_dialog import (
    InputDialogHandle,
    InputDialogOptions,
    show_input_dialog,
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


def _open(**overrides: object) -> InputDialogHandle:
    """Show an input dialog ( ``show_input_dialog``) with test options."""
    options: dict[str, object] = {
        "title": "Add bookmark",
        "label": "Name",
        "initial": "hello",
        "on_submit": lambda _value: None,
    }
    options.update(overrides)
    return show_input_dialog(InputDialogOptions(**options))  # type: ignore[arg-type]


def _press_enter(widget: object) -> None:
    """the Enter keydown that calls ``submit``."""
    QApplication.sendEvent(
        widget,  # type: ignore[arg-type]
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
    )


def test_the_dialog_wears_no_stylesheet_and_paints_its_colours_from_the_palette() -> None:
    """The dialog wears no stylesheet and paints its colours from the palette."""
    handle = _open(label="Name", validate=lambda _value: None)
    assert handle.dialog.styleSheet() == ""
    # `.sw-input-body label` (inactive): #605e5c light, #9aa0a6 dark.
    assert handle.label.palette().color(QPalette.ColorRole.WindowText).name() == "#52525b"
    # `.sw-input-err` (inactive): danger ink, min-height 15px.
    assert handle.err.palette().color(QPalette.ColorRole.WindowText).name() == "#b23b34"
    assert handle.err.minimumHeight() == 15
    # `.sw-input-foot button.primary`: neutral slate fill, #fff text.
    assert handle.ok.palette().color(QPalette.ColorRole.Button).name() == "#1d4ed8"
    assert handle.ok.palette().color(QPalette.ColorRole.ButtonText).name() == "#ffffff"
    handle.close()


def test_the_dark_theme_paints_the_same_roles_with_the_dark_hexes() -> None:
    """The inactive sheet's dark twins: #9aa0a6 label, #3d6ba5 primary."""
    handle = show_input_dialog(
        InputDialogOptions(
            title="Add bookmark",
            label="Name",
            on_submit=lambda _value: None,
            theme="dark",
        )
    )
    assert handle.dialog.styleSheet() == ""
    assert handle.label.palette().color(QPalette.ColorRole.WindowText).name() == "#b0b7c3"
    assert handle.ok.palette().color(QPalette.ColorRole.Button).name() == "#548af7"
    handle.close()


def test_the_body_and_foot_match_the_expected_structure() -> None:
    """Label, field, error div, Cancel + ``primary`` OK."""
    handle = _open(label="Bookmark name", initial="abc", placeholder="type…", ok_label="Add")
    assert handle.label.text() == "Bookmark name"
    assert handle.input.text() == "abc"
    assert handle.input.placeholderText() == "type…"
    assert handle.err.text() == ""  # - no message until validation fails
    assert handle.err.objectName() == "sw-input-err"  
    assert handle.cancel.text() == "Cancel"  
    assert handle.ok.text() == "Add"  # a custom label replaces the default "OK"
    assert handle.ok.property("primary") is True  
    assert handle.shell.body_layout.count() == 3  # label, input, error
    assert handle.shell.foot_layout.count() == 3  # spacer + Cancel + OK
    handle.close()


def test_field_ids_are_unique_per_dialog() -> None:
    """``sw-input-field-${nextFieldId++}``."""
    first = _open()
    name_first = first.input.objectName()
    first.close()
    second = _open()
    name_second = second.input.objectName()
    second.close()
    assert re.fullmatch(r"sw-input-field-\d+", name_first), name_first
    assert name_first != name_second  # the counter only ever increases


def test_the_dialog_is_focused_and_the_initial_value_selected() -> None:
    """``input.focus; input.select``."""
    handle = _open(initial="hello")
    assert handle.dialog.focusWidget() is handle.input
    assert handle.input.selectedText() == "hello"
    handle.close()


def test_validation_blocks_the_ok_button_and_marks_the_field_invalid() -> None:
    """Error text, ``invalid`` flag and ``ok.disabled``."""

    def validate(value: str) -> str | None:
        return "Bad name" if not value else None

    handle = _open(initial="", validate=validate)
    assert handle.ok.isEnabled() is False
    assert handle.err.text() == "Bad name"
    assert handle.input.property("invalid") is True  # styling

    handle.input.setText("good")
    assert handle.ok.isEnabled() is True
    assert handle.err.text() == ""
    assert handle.input.property("invalid") is not True  # flag cleared again
    handle.close()


def test_a_valid_submit_closes_first_then_hands_the_value_over() -> None:
    """Validate, ``shell.close``, THEN ``onSubmit(value)``."""
    seen: list[tuple[str, bool]] = []

    def on_submit(value: str) -> None:
        seen.append((value, has_open_surface()))

    handle = _open(initial="bookmark", on_submit=on_submit)
    handle.ok.click()
    assert seen == [("bookmark", False)]  # closed before the callback
    assert not has_open_surface()


def test_an_invalid_submit_never_calls_on_submit_and_keeps_the_dialog_open() -> None:
    """An invalid submit never calls on submit and keeps the dialog open."""

    def validate(value: str) -> str | None:
        return "nope" if value == "bad" else None

    seen: list[str] = []
    handle = _open(initial="bad", validate=validate, on_submit=seen.append)
    handle.ok.click()
    assert seen == []
    assert has_open_surface()
    handle.close()


def test_enter_submits_and_escape_closes_the_dialog() -> None:
    """Enter submits and Escape closes the dialog through the shell."""
    seen: list[str] = []
    handle = _open(initial="via-enter", on_submit=seen.append)
    _press_enter(handle.input)
    assert seen == ["via-enter"]
    assert not has_open_surface()

    second = _open(initial="escape-me")
    QApplication.sendEvent(
        second.dialog,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
    )
    assert not has_open_surface()


def test_cancel_closes_without_submitting() -> None:
    """Cancel closes without submitting."""
    seen: list[str] = []
    handle = _open(on_submit=seen.append)
    handle.cancel.click()
    assert seen == []
    assert not has_open_surface()


def test_the_handle_is_frozen_and_exposes_the_shell() -> None:
    """``{close}`` plus the live widgets."""
    import dataclasses

    handle = _open()
    assert dataclasses.is_dataclass(InputDialogHandle)
    assert not hasattr(handle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        handle.input = handle.input  # type: ignore[misc]
    assert handle.dialog is handle.shell.dialog
    handle.close()
