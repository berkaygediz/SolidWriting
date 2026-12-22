# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for platform-specific native key maps."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent

from solidwriting.ui import key_adapter


def _event(
    key: Qt.Key,
    *,
    vk: int,
    mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    text: str = "",
) -> QKeyEvent:
    return QKeyEvent(
        QKeyEvent.Type.KeyPress,
        key,
        mods,
        vk,
        vk,
        0,
        text,
        False,
        1,
    )


def test_macos_native_keycode_maps_physical_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(key_adapter, "_platform_name", lambda: "macos")
    event = _event(Qt.Key.Key_unknown, vk=0x06)
    assert key_adapter.code_name_of(event) == "KeyZ"


def test_linux_x11_keysym_maps_navigation_and_letters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(key_adapter, "_platform_name", lambda: "linux")
    assert key_adapter.code_name_of(_event(Qt.Key.Key_unknown, vk=0xFF52)) == "ArrowUp"
    assert key_adapter.code_name_of(_event(Qt.Key.Key_unknown, vk=0x61)) == "KeyA"
    assert key_adapter.code_name_of(_event(Qt.Key.Key_unknown, vk=0xFFAB)) == "NumpadAdd"


def test_option_and_altgr_use_printable_text_with_physical_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(key_adapter, "_platform_name", lambda: "macos")
    option_event = _event(
        Qt.Key.Key_Z,
        vk=0x06,
        mods=Qt.KeyboardModifier.AltModifier,
        text="Ω",
    )
    translated = key_adapter.qkey_to_key_event(option_event)
    assert translated.key == "Ω"
    assert translated.code == "KeyZ"
    assert translated.alt_key is True

    altgr_event = _event(
        Qt.Key.Key_Z,
        vk=0x5A,
        mods=(
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.GroupSwitchModifier
        ),
        text="ż",
    )
    altgr = key_adapter.qkey_to_key_event(altgr_event)
    assert altgr.key == "ż"
    assert altgr.code == "KeyZ"
    assert altgr.ctrl_key is True
    assert altgr.alt_key is True
