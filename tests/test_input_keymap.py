# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for non-Latin keyboard layout chords."""

from __future__ import annotations

from collections.abc import Callable

from solidwriting.input.keymap import KeyEventLike, KeymapDeps, create_keymap_handler


class Fn:

    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def __call__(self, *args: object) -> None:
        self.calls.append(args)


def setup() -> tuple[Callable[[KeyEventLike], None], KeymapDeps]:
    deps = KeymapDeps(dispatch=Fn(), undo=Fn(), redo=Fn(), toggle_style=Fn())  # type: ignore[arg-type]
    return create_keymap_handler(deps), deps


def kev(
    key: str,
    code: str,
    *,
    ctrl: bool = False,
    meta: bool = False,
    shift: bool = False,
    alt: bool = False,
) -> KeyEventLike:
    """``key`` is the produced character, ``code`` the physical position. Only the
    fields the handler reads are provided."""
    return KeyEventLike(
        key=key, code=code, ctrl_key=ctrl, meta_key=meta, shift_key=shift, alt_key=alt
    )




def test_ctrl_z_undoes_even_though_the_physical_z_emits_cyrillic_ya():
    """Ctrl+Z undoes even though the physical Z emits 'я' (Ukrainian layout)"""
    handle, deps = setup()
    e = kev("я", "KeyZ", ctrl=True)
    handle(e)
    assert len(deps.undo.calls) == 1
    assert deps.redo.calls == []
    assert e.prevented_default


def test_ctrl_shift_z_redoes_on_a_cyrillic_layout():
    """Ctrl+Shift+Z redoes on a Cyrillic layout"""
    handle, deps = setup()
    handle(kev("я", "KeyZ", ctrl=True, shift=True))
    assert len(deps.redo.calls) == 1


def test_ctrl_y_redoes_when_the_physical_y_emits_cyrillic_en():
    """Ctrl+Y redoes when the physical Y emits 'н'"""
    handle, deps = setup()
    handle(kev("н", "KeyY", ctrl=True))
    assert len(deps.redo.calls) == 1


def test_ctrl_b_i_u_toggle_bold_italic_underline_via_physical_position():
    """Ctrl+B/I/U toggle bold/italic/underline via physical position"""
    handle, deps = setup()
    handle(kev("и", "KeyB", ctrl=True))
    handle(kev("ш", "KeyI", ctrl=True))
    handle(kev("г", "KeyU", ctrl=True))
    assert deps.toggle_style.calls == [("bold",), ("italic",), ("underline",)]


def test_a_dvorak_ctrl_z_produced_z_on_the_physical_semicolon_key_still_undoes():
    """a Dvorak Ctrl+Z (produced 'z' on the physical ';' key) still undoes via the key path"""
    handle, deps = setup()
    handle(kev("z", "KeySemicolon", ctrl=True))
    assert len(deps.undo.calls) == 1


def test_a_plain_latin_ctrl_z_still_undoes_no_regression():
    """a plain Latin Ctrl+Z still undoes (no regression)"""
    handle, deps = setup()
    handle(kev("z", "KeyZ", ctrl=True))
    assert len(deps.undo.calls) == 1


def test_does_nothing_without_the_ctrl_meta_modifier():
    """does nothing without the Ctrl/Meta modifier"""
    handle, deps = setup()
    handle(kev("я", "KeyZ"))  # no modifier - a literal keystroke
    assert deps.undo.calls == []


# Windows reports AltGr as Ctrl+Alt, so on the layouts that need AltGr to type
# their own alphabet the physical-position fallback above would claim those
# keystrokes: AltGr+Z on Polish produces 'ż' with code 'KeyZ' and ctrlKey set,
# which looks exactly like Ctrl+Z. The character must win - a chord requires
# Ctrl WITHOUT Alt.


def test_altgr_z_typing_polish_z_dot_neither_undoes_nor_swallows_the_character():
    """AltGr+Z typing 'ż' (Polish) neither undoes nor swallows the character"""
    handle, deps = setup()
    e = kev("ż", "KeyZ", ctrl=True, alt=True)
    handle(e)
    assert deps.undo.calls == []
    assert not e.prevented_default


def test_altgr_b_i_u_type_their_characters_instead_of_toggling_formatting():
    """AltGr+B/I/U type their characters instead of toggling formatting"""
    handle, deps = setup()
    handle(kev("ḃ", "KeyB", ctrl=True, alt=True))
    handle(kev("į", "KeyI", ctrl=True, alt=True))
    handle(kev("ų", "KeyU", ctrl=True, alt=True))
    assert deps.toggle_style.calls == []


def test_still_fires_a_real_ctrl_chord_when_alt_is_absent():
    """still fires a real Ctrl chord when Alt is absent"""
    handle, deps = setup()
    handle(kev("ż", "KeyZ", ctrl=True))
    assert len(deps.undo.calls) == 1
