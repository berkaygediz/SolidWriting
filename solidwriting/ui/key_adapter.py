# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Translate Qt key events into the input layer's key records."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QKeySequence

from solidwriting.input.keymap import KeyEventLike

__all__ = [
    "QtKeyEvent",
    "code_name_of",
    "key_name_of",
    "qkey_to_key_event",
]

_NAMED_KEYS: Final[dict[int, tuple[str, str | None]]] = {
    int(Qt.Key.Key_Return): ("Enter", "Enter"),
    int(Qt.Key.Key_Enter): ("Enter", "Enter"),
    int(Qt.Key.Key_Escape): ("Escape", "Escape"),
    int(Qt.Key.Key_Backspace): ("Backspace", "Backspace"),
    int(Qt.Key.Key_Tab): ("Tab", "Tab"),
    int(Qt.Key.Key_Backtab): ("Tab", "Tab"),
    int(Qt.Key.Key_Delete): ("Delete", "Delete"),
    int(Qt.Key.Key_Insert): ("Insert", "Insert"),
    int(Qt.Key.Key_Home): ("Home", "Home"),
    int(Qt.Key.Key_End): ("End", "End"),
    int(Qt.Key.Key_PageUp): ("PageUp", "PageUp"),
    int(Qt.Key.Key_PageDown): ("PageDown", "PageDown"),
    int(Qt.Key.Key_Left): ("ArrowLeft", "ArrowLeft"),
    int(Qt.Key.Key_Up): ("ArrowUp", "ArrowUp"),
    int(Qt.Key.Key_Right): ("ArrowRight", "ArrowRight"),
    int(Qt.Key.Key_Down): ("ArrowDown", "ArrowDown"),
    int(Qt.Key.Key_Space): (" ", "Space"),
    int(Qt.Key.Key_Shift): ("Shift", None),
    int(Qt.Key.Key_Control): ("Control", None),
    int(Qt.Key.Key_Alt): ("Alt", None),
    int(Qt.Key.Key_AltGr): ("AltGraph", None),
    int(Qt.Key.Key_Meta): ("Meta", None),
    int(Qt.Key.Key_CapsLock): ("CapsLock", "CapsLock"),
    int(Qt.Key.Key_NumLock): ("NumLock", "NumLock"),
    int(Qt.Key.Key_ScrollLock): ("ScrollLock", "ScrollLock"),
    **{int(getattr(Qt.Key, f"Key_F{n}")): (f"F{n}", f"F{n}") for n in range(1, 25)},
}

_VK_CODES: Final[dict[int, str]] = {
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x1B: "Escape",
    0x14: "CapsLock",
    0x20: "Space",
    0x21: "PageUp",  # VK_PRIOR
    0x22: "PageDown",  # VK_NEXT
    0x23: "End",
    0x24: "Home",
    0x25: "ArrowLeft",
    0x26: "ArrowUp",
    0x27: "ArrowRight",
    0x28: "ArrowDown",
    0x2D: "Insert",
    0x2E: "Delete",
    0x90: "NumLock",
    0x91: "ScrollLock",
    0xBA: "Semicolon",  # VK_OEM_1
    0xBB: "Equal",  # VK_OEM_PLUS
    0xBC: "Comma",  # VK_OEM_COMMA
    0xBD: "Minus",  # VK_OEM_MINUS
    0xBE: "Period",  # VK_OEM_PERIOD
    0xBF: "Slash",  # VK_OEM_2
    0xC0: "Backquote",  # VK_OEM_3
    0xDB: "BracketLeft",  # VK_OEM_4
    0xDC: "Backslash",  # VK_OEM_5
    0xDD: "BracketRight",  # VK_OEM_6
    0xDE: "Quote",  # VK_OEM_7
    0x6A: "NumpadMultiply",
    0x6B: "NumpadAdd",
    0x6D: "NumpadSubtract",
    0x6E: "NumpadDecimal",
    0x6F: "NumpadDivide",
    **{0x70 + i: f"F{i + 1}" for i in range(24)},  # VK_F1..VK_F24
}

_PUNCT_CODES: Final[dict[str, str]] = {
    "/": "Slash",
    ".": "Period",
    ",": "Comma",
    ";": "Semicolon",
    "'": "Quote",
    "[": "BracketLeft",
    "]": "BracketRight",
    "\\": "Backslash",
    "-": "Minus",
    "=": "Equal",
    "`": "Backquote",
}

_QT_SEQ_NAMES: Final[dict[str, str]] = {
    "Return": "Enter",
    "Enter": "Enter",
    "Esc": "Escape",
    "Del": "Delete",
    "Ins": "Insert",
    "PgUp": "PageUp",
    "PgDown": "PageDown",
    "Up": "ArrowUp",
    "Down": "ArrowDown",
    "Left": "ArrowLeft",
    "Right": "ArrowRight",
    "Backspace": "Backspace",
    "Tab": "Tab",
    "Space": "Space",
}

_X11_CODES: Final[dict[int, str]] = {
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x1B: "Escape",
    0x20: "Space",
    0x21: "Exclam",
    0x22: "Quote",
    0x23: "NumberSign",
    0x24: "Dollar",
    0x25: "Percent",
    0x26: "Ampersand",
    0x27: "Apostrophe",
    0x28: "ParenLeft",
    0x29: "ParenRight",
    0x2A: "Asterisk",
    0x2B: "Plus",
    0x2C: "Comma",
    0x2D: "Minus",
    0x2E: "Period",
    0x2F: "Slash",
    0x3A: "Colon",
    0x3B: "Semicolon",
    0x3C: "Less",
    0x3D: "Equal",
    0x3E: "Greater",
    0x3F: "Question",
    0x40: "At",
    0x5B: "BracketLeft",
    0x5C: "Backslash",
    0x5D: "BracketRight",
    0x5E: "AsciiCircum",
    0x5F: "Underscore",
    0x60: "QuoteLeft",
    0x7B: "BraceLeft",
    0x7C: "Bar",
    0x7D: "BraceRight",
    0x7E: "AsciiTilde",
    0xFF08: "Backspace",
    0xFF09: "Tab",
    0xFF0D: "Enter",
    0xFF1B: "Escape",
    0xFF50: "Home",
    0xFF51: "ArrowLeft",
    0xFF52: "ArrowUp",
    0xFF53: "ArrowRight",
    0xFF54: "ArrowDown",
    0xFF55: "PageUp",
    0xFF56: "PageDown",
    0xFF57: "End",
    0xFF63: "Insert",
    0xFFFF: "Delete",
    0xFFAA: "NumpadMultiply",
    0xFFAB: "NumpadAdd",
    0xFFAD: "NumpadSubtract",
    0xFFAE: "NumpadDecimal",
    0xFFAF: "NumpadDivide",
    0xFFBE: "F1",
    0xFFBF: "F2",
    0xFFC0: "F3",
    0xFFC1: "F4",
    0xFFC2: "F5",
    0xFFC3: "F6",
    0xFFC4: "F7",
    0xFFC5: "F8",
    0xFFC6: "F9",
    0xFFC7: "F10",
    0xFFC8: "F11",
    0xFFC9: "F12",
}

_MAC_CODES: Final[dict[int, str]] = {
    0x00: "KeyA",
    0x01: "KeyS",
    0x02: "KeyD",
    0x03: "KeyF",
    0x04: "KeyH",
    0x05: "KeyG",
    0x06: "KeyZ",
    0x07: "KeyX",
    0x08: "KeyC",
    0x09: "KeyV",
    0x0B: "KeyB",
    0x0C: "KeyQ",
    0x0D: "KeyW",
    0x0E: "KeyE",
    0x0F: "KeyR",
    0x10: "KeyY",
    0x11: "KeyT",
    0x12: "Digit1",
    0x13: "Digit2",
    0x14: "Digit3",
    0x15: "Digit4",
    0x16: "Digit6",
    0x17: "Digit5",
    0x18: "Equal",
    0x19: "Digit9",
    0x1A: "Digit7",
    0x1B: "Minus",
    0x1C: "Digit8",
    0x1D: "Digit0",
    0x1E: "BracketRight",
    0x1F: "KeyO",
    0x20: "KeyU",
    0x21: "BracketLeft",
    0x22: "KeyI",
    0x23: "KeyP",
    0x24: "Enter",
    0x25: "KeyL",
    0x26: "KeyJ",
    0x27: "Quote",
    0x28: "KeyK",
    0x29: "Semicolon",
    0x2A: "Backslash",
    0x2B: "Comma",
    0x2C: "Slash",
    0x2D: "KeyN",
    0x2E: "KeyM",
    0x2F: "Period",
    0x30: "Tab",
    0x31: "Space",
    0x32: "Backquote",
    0x33: "Backspace",
    0x35: "Escape",
    0x60: "F5",
    0x61: "F6",
    0x62: "F7",
    0x63: "F3",
    0x64: "F8",
    0x65: "F9",
    0x67: "F11",
    0x6D: "F10",
    0x6F: "F12",
    0x73: "Home",
    0x74: "PageUp",
    0x75: "Delete",
    0x76: "F4",
    0x77: "End",
    0x78: "F2",
    0x79: "PageDown",
    0x7A: "F1",
    0x7B: "ArrowLeft",
    0x7C: "ArrowRight",
    0x7D: "ArrowDown",
    0x7E: "ArrowUp",
}


def _platform_name() -> str:
    """Return the native key table matching the active Qt platform."""
    if QGuiApplication.instance() is None:
        return "windows"
    name = QGuiApplication.platformName().lower()
    if name.startswith("windows"):
        return "windows"
    if name.startswith(("cocoa", "macos")):
        return "macos"
    if name.startswith(("xcb", "wayland", "linuxfb", "eglfs", "vnc")):
        return "linux"
    return "windows"


def _native_code(vk: int, platform: str) -> str | None:
    if platform == "macos":
        return _MAC_CODES.get(vk)
    if platform == "linux":
        code = _X11_CODES.get(vk)
        if code is not None:
            return code
        if 0x41 <= vk <= 0x5A or 0x61 <= vk <= 0x7A:
            return "Key" + chr(vk).upper()
        if 0x30 <= vk <= 0x39:
            return "Digit" + chr(vk)
        if 0x21 <= vk <= 0x7E:
            return _PUNCT_CODES.get(chr(vk))
        return None
    code = _VK_CODES.get(vk)
    if code is not None:
        return code
    if 0x41 <= vk <= 0x5A:
        return "Key" + chr(vk)
    if 0x30 <= vk <= 0x39:
        return "Digit" + chr(vk)
    return None


@dataclass(slots=True)
class QtKeyEvent(KeyEventLike):
    """Mutable and slots-backed like its base, so ``prevent_default()`` records
    on the instance and the record still feeds ``create_keymap_handler``."""

    #: ``KeyboardEvent.repeat`` - ``QKeyEvent.isAutoRepeat()``.
    repeat: bool = False


def _seq_string(key: int) -> str:
    """``QKeySequence(key).toString()`` - ``""`` when Qt can't name the key."""
    try:
        return QKeySequence(key).toString()
    except (TypeError, ValueError):  # pragma: no cover - exotic/unbound key ints
        return ""


def key_name_of(event: QKeyEvent) -> str:
    key = int(event.key())
    named = _NAMED_KEYS.get(key)
    if named is not None:
        return named[0]
    text = event.text()
    if text and text.isprintable():
        return text
    if 0x41 <= key <= 0x5A:  
        return chr(key + 0x20)
    if 0x30 <= key <= 0x39:
        return chr(key)
    if 0x21 <= key <= 0x7E:
        return chr(key)  # punctuation keys: Qt's key IS the ASCII char
    if 0x100 <= key <= 0x10FFFF:  # layout-produced non-Latin char (Cyrillic…)
        char = chr(key)
        if char.isprintable():
            return char
    return _seq_string(key)


def code_name_of(event: QKeyEvent) -> str | None:
    """Resolve the physical key code from the platform native key value.

    Windows VKs, macOS virtual keycodes and Linux keysyms are mapped before
    falling back to the Qt key enum and portable key sequence names.
    """
    vk = int(event.nativeVirtualKey())
    if vk:
        code = _native_code(vk, _platform_name())
        if code is not None:
            return code
        # An unknown native code falls through to the Qt-key chain rather than guessing.
    key = int(event.key())
    named = _NAMED_KEYS.get(key)
    if named is not None:
        return named[1]
    if 0x41 <= key <= 0x5A:
        return "Key" + chr(key)
    if 0x30 <= key <= 0x39:
        return "Digit" + chr(key)
    if 0x21 <= key <= 0x7E:
        code = _PUNCT_CODES.get(chr(key))
        if code is not None:
            return code
    seq = _seq_string(key)
    if not seq:
        return None
    if len(seq) == 1:
        if seq.isascii() and seq.isalpha():
            return "Key" + seq.upper()
        if seq.isascii() and seq.isdigit():
            return "Digit" + seq
        return _PUNCT_CODES.get(seq)
    return _QT_SEQ_NAMES.get(seq, seq)


def qkey_to_key_event(event: QKeyEvent) -> QtKeyEvent:
    """Translate one ``QKeyEvent`` into the record the keymap consumes.
    Pure (no event loop, no dispatch): the host stays in charge of WHEN a key
    press is routed and of
    honouring ``prevent_default()`` afterwards."""
    mods = event.modifiers()
    alt = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.GroupSwitchModifier
    return QtKeyEvent(
        key=key_name_of(event),
        code=code_name_of(event),
        ctrl_key=bool(mods & Qt.KeyboardModifier.ControlModifier),
        alt_key=bool(mods & alt),
        shift_key=bool(mods & Qt.KeyboardModifier.ShiftModifier),
        meta_key=bool(mods & Qt.KeyboardModifier.MetaModifier),
        repeat=bool(event.isAutoRepeat()),
    )
