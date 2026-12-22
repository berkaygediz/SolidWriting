# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for synthetic ``QKeyEvent`` → ``solidwriting.input.keymap`` (the Qt key adapter)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from solidwriting.input.keymap import KeyEventLike, KeymapDeps, create_keymap_handler
from solidwriting.ui.key_adapter import QtKeyEvent, code_name_of, key_name_of, qkey_to_key_event

#: PySide6 6.11's real ``QKeyEvent`` signature (probe-verified): type, key,
#: modifiers, nativeScanCode, nativeVirtualKey, nativeModifiers, text,
#: autoRepeat, count - the 9-arg order matters for ``nativeVirtualKey()``.
_NO_MODS = Qt.KeyboardModifier.NoModifier


def qkey(
    key: int,
    *,
    mods: Qt.KeyboardModifier = _NO_MODS,
    vk: int = 0,
    text: str = "",
    autorep: bool = False,
) -> QKeyEvent:
    """A synthetic key PRESS carrying its Windows virtual key (when it has one)."""
    return QKeyEvent(QEvent.Type.KeyPress, key, mods, vk, vk, 0, text, autorep, 1)


class Fn:
    """``vi.fn()`` stand-in (same shape as ``test_input_keymap.Fn``): records calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def __call__(self, *args: object) -> None:
        self.calls.append(args)


def handler() -> tuple[Callable[[KeyEventLike], None], KeymapDeps]:
    """A keymap handler over recording deps."""
    deps = KeymapDeps(dispatch=Fn(), undo=Fn(), redo=Fn(), toggle_style=Fn())  # type: ignore[arg-type]
    return create_keymap_handler(deps), deps


# ---------------------------------------------------------------------------
# The translation table


def test_a_shifted_digit_translates_to_the_produced_character_and_the_physical_code() -> None:
    """``key`` is the layout-produced character, ``code`` the physical position.


    the user sees") and ``ev.code`` as the physical fallback.
    """
    ev = qkey(
        int(Qt.Key.Key_1),
        mods=Qt.KeyboardModifier.ShiftModifier,
        vk=0x31,
        text="!",
    )
    rec = qkey_to_key_event(ev)
    assert (rec.key, rec.code) == ("!", "Digit1")
    assert rec.shift_key and not rec.ctrl_key


def test_a_ctrl_letter_falls_back_to_the_qt_key_when_windows_reports_a_control_code() -> None:
    """Windows hides the produced character behind ``0x1A`` for Ctrl+letter.

    The record must still carry the ASCII ``key`` (``"z"``) the chord matcher
    wants - consults ``code`` only when the
    produced character is NOT ASCII.
    """
    ev = qkey(int(Qt.Key.Key_Z), mods=Qt.KeyboardModifier.ControlModifier, vk=0x5A, text="\x1a")
    rec = qkey_to_key_event(ev)
    assert (rec.key, rec.code) == ("z", "KeyZ")
    assert rec.ctrl_key


def test_an_unmodified_non_latin_key_keeps_the_character_and_the_physical_position() -> None:
    """Ukrainian layout, physical Z (no modifiers): key ``"я"``, code ``"KeyZ"``.


    while ``ev.code`` keeps the US-QWERTY position, which is what lets the
    hybrid matcher work under non-Latin layouts.
    """
    ev = qkey(int(Qt.Key.Key_Z), vk=0x5A, text="я")
    rec = qkey_to_key_event(ev)
    assert (rec.key, rec.code) == ("я", "KeyZ")


def test_navigation_and_function_keys_map_through_the_windows_virtual_key() -> None:
    """The Windows VK is the physical anchor: ``0x26``/``0x74``/``0x21`` map to key names.


    strings ("ArrowUp", "F5", "PageUp") the keymap chords compare against.
    """
    cases = [
        (Qt.Key.Key_Up, 0x26, "", "ArrowUp", "ArrowUp"),
        (Qt.Key.Key_F5, 0x74, "", "F5", "F5"),
        (Qt.Key.Key_PageUp, 0x21, "", "PageUp", "PageUp"),
        (Qt.Key.Key_Delete, 0x2E, "", "Delete", "Delete"),
        (Qt.Key.Key_Space, 0x20, " ", " ", "Space"),
    ]
    for key, vk, text, want_key, want_code in cases:
        rec = qkey_to_key_event(qkey(int(key), vk=vk, text=text))
        assert (rec.key, rec.code) == (want_key, want_code), (want_key, want_code)


def test_without_a_virtual_key_the_qt_key_enum_supplies_the_code() -> None:
    slash = qkey_to_key_event(qkey(int(Qt.Key.Key_Slash), text="/"))
    assert (slash.key, slash.code) == ("/", "Slash")
    up = qkey_to_key_event(qkey(int(Qt.Key.Key_Up)))
    assert (up.key, up.code) == ("ArrowUp", "ArrowUp")
    five = qkey_to_key_event(qkey(int(Qt.Key.Key_5)))
    assert (five.key, five.code) == ("5", "Digit5")


def test_an_unmappable_modifier_key_degrades_to_key_only_matching() -> None:
    """Qt reports no key side (``"ShiftLeft"``/``"ShiftRight"``).
    A bare modifier therefore has ``code=None`` - the key/code distinction
    lives in the key model, so ``key_matches`` falls back to ``key``."""
    rec = qkey_to_key_event(qkey(int(Qt.Key.Key_Shift)))
    assert (rec.key, rec.code) == ("Shift", None)


def test_modifiers_translate_one_to_one_and_altgr_stays_ctrl_plus_alt() -> None:
    """Windows AltGr = Ctrl+Alt (+ X11's GroupSwitch), matching the key mapping.


    set, so an AltGr+letter on a Polish layout never reads as Ctrl+letter.
    """
    ctrl_shift = qkey(
        int(Qt.Key.Key_Z),
        mods=Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
        vk=0x5A,
        text="\x1a",
    )
    rec = qkey_to_key_event(ctrl_shift)
    assert (rec.ctrl_key, rec.shift_key, rec.alt_key, rec.meta_key) == (True, True, False, False)

    altgr = qkey(
        int(Qt.Key.Key_Z),
        mods=(
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.GroupSwitchModifier
        ),
        vk=0x5A,
        text="ż",
    )
    altgr_rec = qkey_to_key_event(altgr)
    assert altgr_rec.ctrl_key and altgr_rec.alt_key  


def test_an_exotic_key_falls_through_to_the_qkeysequence_portable_name() -> None:
    media = qkey_to_key_event(qkey(int(Qt.Key.Key_MediaPlay)))
    assert (media.key, media.code) == ("Media Play", "Media Play")
    clear = qkey_to_key_event(qkey(int(Qt.Key.Key_Clear)))
    assert (clear.key, clear.code) == ("Clear", "Clear")


def test_a_key_qt_cannot_name_yields_no_code_so_only_the_key_can_match() -> None:
    """``QKeySequence(Key_unknown)`` is ``""`` (probe) ⇒ ``code=None``.


    instead of guessing a physical position.
    """
    ev = qkey(int(Qt.Key.Key_unknown))
    assert code_name_of(ev) is None


# ---------------------------------------------------------------------------
# The adapter end-to-end with the keymap


def test_a_chord_key_fires_the_keymap_through_the_adapter_and_is_claimed() -> None:
    """One synthetic Ctrl+Z runs the undo callback and claims the event.

    The keymap reports the chord as handled; here the flag lands on the
    ``QtKeyEvent`` instance (``KeyEventLike.prevent_default``).
    """
    handle, deps = handler()
    ev = qkey_to_key_event(
        qkey(int(Qt.Key.Key_Z), mods=Qt.KeyboardModifier.ControlModifier, vk=0x5A, text="\x1a")
    )
    handle(ev)
    assert len(deps.undo.calls) == 1
    assert deps.redo.calls == [] and deps.dispatch.calls == []
    assert ev.prevented_default


def test_a_plain_character_key_is_not_claimed_by_the_keymap() -> None:
    """
    Typing a character is the text-input/IME path, never a chord.
    """
    handle, deps = handler()
    ev = qkey_to_key_event(qkey(int(Qt.Key.Key_A), vk=0x41, text="a"))
    handle(ev)
    assert deps.dispatch.calls == [] and deps.undo.calls == []
    assert not ev.prevented_default


def test_autorepeat_is_carried_by_the_qt_record_only() -> None:
    """``QKeyEvent.isAutoRepeat()`` → ``QtKeyEvent.repeat``.
    ``KeyEventLike`` has no ``repeat`` field (the keymap never reads it), so the
    flag rides on the subclass alone."""
    assert qkey_to_key_event(qkey(int(Qt.Key.Key_A), vk=0x41, text="a", autorep=True)).repeat
    assert not qkey_to_key_event(qkey(int(Qt.Key.Key_A), vk=0x41, text="a")).repeat


def test_the_qt_record_is_a_key_event_like_so_the_keymap_consumes_it_unchanged() -> None:
    """The subclass adds ``repeat`` WITHOUT disturbing the keymap contract."""
    rec = qkey_to_key_event(qkey(int(Qt.Key.Key_A), vk=0x41, text="a"))
    assert isinstance(rec, KeyEventLike)
    assert isinstance(rec, QtKeyEvent)
    assert rec.repeat is False  # default
    # Base field order/defaults are untouched - a QtKeyEvent can still be built
    # like a plain KeyEventLike (the keymap only ever reads those fields).
    plain = KeyEventLike(key="a", code="KeyA")
    assert (plain.key, plain.code, plain.prevented_default) == ("a", "KeyA", False)


def test_key_name_of_prefers_a_printable_produced_character_over_the_qt_key() -> None:
    """``text()`` wins over the Qt key enum for the SAME key (Shift+A ⇒ "A")."""
    shifted = qkey(int(Qt.Key.Key_A), mods=Qt.KeyboardModifier.ShiftModifier, vk=0x41, text="A")
    assert key_name_of(shifted) == "A"
    plain = qkey(int(Qt.Key.Key_A), vk=0x41, text="a")
    assert key_name_of(plain) == "a"
