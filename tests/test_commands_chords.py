# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the Qt-free chord and registry helpers."""

from __future__ import annotations

from solidwriting.input.keymap import (
    EditorCommand,
    KeyEventLike,
    chord_matches,
    key_matches,
    normalize_chord,
    parse_chord,
    resolve_command_bindings,
)


def ev(key: str, *, code: str | None = None, **mods: bool) -> KeyEventLike:
    return KeyEventLike(
        key=key,
        code=code,
        ctrl_key=mods.get("ctrl_key", False),
        alt_key=mods.get("alt_key", False),
        shift_key=mods.get("shift_key", False),
        meta_key=mods.get("meta_key", False),
    )


def cmd(command_id: str, keybinding: str | tuple[str, ...] | None = None) -> EditorCommand:
    return EditorCommand(id=command_id, keybinding=keybinding, run=lambda _ctx: None)




def test_parses_modifiers_key_case_space_insensitive():
    """
    "parses modifiers + key, case/space-insensitive"
    """
    assert parse_chord("Mod+Shift+K") == parse_chord("Mod+Shift+K")  # stable (frozen)
    first = parse_chord("Mod+Shift+K")
    assert first is not None
    assert first.key == "k"
    assert first.mod is True
    assert first.ctrl is False
    assert first.alt is False
    assert first.shift is True
    assert first.meta is False
    second = parse_chord("  ctrl + alt + Enter ")
    assert second is not None
    assert second.key == "enter"
    assert second.mod is False
    assert second.ctrl is True
    assert second.alt is True
    assert second.shift is False
    assert second.meta is False


def test_treats_cmd_command_win_super_as_meta():
    """
    "treats cmd/command/win/super as meta"
    """
    cmd_p = parse_chord("Cmd+P")
    assert cmd_p is not None and cmd_p.meta is True
    super_p = parse_chord("Super+P")
    assert super_p is not None and super_p.meta is True


def test_returns_none_when_there_is_no_non_modifier_key():
    """
    Returns None when there is no non-modifier key.
    """
    assert parse_chord("Ctrl+Shift") is None
    assert parse_chord("") is None


def test_uses_the_last_non_modifier_segment_as_the_key():
    """
    "uses the last non-modifier segment as the key"
    """
    chord = parse_chord("Mod+A+B")
    assert chord is not None
    assert chord.key == "b"




def test_matches_key_exact_modifiers():
    """
    "matches key + exact modifiers"
    """
    c = parse_chord("Ctrl+Shift+K")
    assert c is not None
    assert chord_matches(c, ev("K", ctrl_key=True, shift_key=True))
    assert chord_matches(c, ev("k", ctrl_key=True, shift_key=True))  # case-insensitive
    assert not chord_matches(c, ev("k", ctrl_key=True))  # missing shift
    assert not chord_matches(c, ev("j", ctrl_key=True, shift_key=True))  # wrong key


def test_mod_resolves_to_ctrl_on_win_linux_mac_false_and_rejects_meta():
    """
    "Mod resolves to Ctrl on win/linux (mac=false) and rejects Meta"
    """
    c = parse_chord("Mod+S")
    assert c is not None
    assert chord_matches(c, ev("s", ctrl_key=True), False)
    assert not chord_matches(c, ev("s", meta_key=True), False)  # Meta is NOT Mod on windows
    assert not chord_matches(c, ev("s"), False)


def test_mod_resolves_to_meta_on_macos_mac_true_and_rejects_ctrl():
    """
    "Mod resolves to Meta on macOS (mac=true) and rejects Ctrl"
    """
    c = parse_chord("Mod+S")
    assert c is not None
    assert chord_matches(c, ev("s", meta_key=True), True)
    assert not chord_matches(c, ev("s", ctrl_key=True), True)  # Ctrl is NOT Mod on mac


def test_explicit_ctrl_does_not_match_a_bare_meta_press():
    """
    "explicit Ctrl does not match a bare Meta press"
    """
    c = parse_chord("Ctrl+S")
    assert c is not None
    assert not chord_matches(c, ev("s", meta_key=True))
    assert chord_matches(c, ev("s", ctrl_key=True))


def test_rejects_when_an_unwanted_modifier_is_held():
    """
    "rejects when an unwanted modifier is held"
    """
    c = parse_chord("Mod+K")
    assert c is not None
    assert not chord_matches(c, ev("k", ctrl_key=True, alt_key=True), False)




def test_matches_an_ascii_produced_character_a_latin_layout_case_insensitively():
    """
    "matches an ASCII produced character (a Latin layout), case-insensitively"
    """
    assert key_matches("z", KeyEventLike(key="z", code="KeyZ"))
    assert key_matches("z", KeyEventLike(key="Z", code="KeyZ"))
    assert not key_matches("z", KeyEventLike(key="y", code="KeyY"))


def test_falls_back_to_the_physical_code_when_the_produced_char_is_non_ascii_cyrillic():
    """
    "falls back to the physical code when the produced char is non-ASCII (Cyrillic)"
    """
    # Ukrainian layout: the physical Z key emits 'я', the physical A key emits 'ф'.
    assert key_matches("z", KeyEventLike(key="я", code="KeyZ"))
    assert key_matches("a", KeyEventLike(key="ф", code="KeyA"))
    assert not key_matches("z", KeyEventLike(key="я", code="KeyX"))  # wrong physical key


def test_trusts_the_ascii_char_for_deliberate_remaps_dvorak_and_ignores_the_code():
    """
    "trusts the ASCII char for deliberate remaps (Dvorak) and ignores the code"
    """
    # Dvorak: the physical ';' key produces 'z' - the user expects 'z' shortcuts there.
    assert key_matches("z", KeyEventLike(key="z", code="KeySemicolon"))
    # ...and the physical Z position (now producing ';') is NOT a 'z' shortcut.
    assert not key_matches("z", KeyEventLike(key=";", code="KeyZ"))


def test_matches_layout_independent_named_keys_directly_on_key():
    """
    "matches layout-independent named keys directly on key"
    """
    assert key_matches("enter", KeyEventLike(key="Enter", code="Enter"))
    assert key_matches("arrowup", KeyEventLike(key="ArrowUp", code="ArrowUp"))
    assert key_matches("f2", KeyEventLike(key="F2", code="F2"))
    assert not key_matches("enter", KeyEventLike(key="Escape", code="Escape"))


def test_recovers_punctuation_shortcuts_by_physical_position_when_the_char_is_non_ascii():
    """
    "recovers punctuation shortcuts by physical position when the char is non-ASCII"
    """
    assert key_matches("/", KeyEventLike(key="/", code="Slash"))  # ASCII '/', trusted
    assert key_matches("/", KeyEventLike(key="ж", code="Slash"))  # non-ASCII → physical Slash


def test_degrades_to_key_only_when_code_is_missing_virtual_keyboards():
    """Fall back to key-only matching when the code is missing."""
    assert key_matches("z", KeyEventLike(key="z"))
    assert not key_matches("z", KeyEventLike(key="я"))  # no code → cannot recover; never throws
    assert not key_matches("z", KeyEventLike(key="я", code=""))




def test_matches_ctrl_z_when_a_cyrillic_layout_emits_on_the_physical_z():
    """
    "matches Ctrl+Z when a Cyrillic layout emits 'я' on the physical Z"
    """
    chord = parse_chord("Ctrl+Z")
    assert chord is not None
    assert chord_matches(chord, ev("я", ctrl_key=True, code="KeyZ"))


def test_matches_ctrl_a_when_the_physical_a_emits():
    """
    "matches Ctrl+A when the physical A emits 'ф'"
    """
    chord = parse_chord("Ctrl+A")
    assert chord is not None
    assert chord_matches(chord, ev("ф", ctrl_key=True, code="KeyA"))


def test_still_matches_a_dvorak_user_through_the_produced_ascii_letter():
    """
    "still matches a Dvorak user through the produced ASCII letter"
    """
    chord = parse_chord("Ctrl+Z")
    assert chord is not None
    assert chord_matches(chord, ev("z", ctrl_key=True, code="KeySemicolon"))


def test_does_not_match_when_the_physical_key_is_wrong_on_a_non_latin_layout():
    """
    "does not match when the physical key is wrong on a non-Latin layout"
    """
    chord = parse_chord("Ctrl+Z")
    assert chord is not None
    assert not chord_matches(chord, ev("я", ctrl_key=True, code="KeyX"))




def test_is_order_independent():
    """
    "is order-independent"
    """
    shift_ctrl = parse_chord("Shift+Ctrl+K")
    ctrl_shift = parse_chord("Ctrl+Shift+K")
    assert shift_ctrl is not None and ctrl_shift is not None
    assert normalize_chord(shift_ctrl) == normalize_chord(ctrl_shift)


def test_resolves_mod_to_ctrl_on_win_linux_and_meta_on_mac():
    """
    "resolves Mod to Ctrl on win/linux and Meta on mac"
    """
    mod = parse_chord("Mod+K")
    ctrl = parse_chord("Ctrl+K")
    meta = parse_chord("Meta+K")
    assert mod is not None and ctrl is not None and meta is not None
    assert normalize_chord(mod, False) == normalize_chord(ctrl, False)
    assert normalize_chord(mod, True) == normalize_chord(meta, True)
    # ...and NOT the opposite modifier
    assert normalize_chord(mod, False) != normalize_chord(meta, False)




def test_flattens_single_array_bindings():
    """
    "flattens single + array bindings"
    """
    result = resolve_command_bindings(
        (cmd("a", "Mod+A"), cmd("b", ("Mod+B", "F2")))
    )
    assert [b.command_id for b in result.bindings] == ["a", "b", "b"]
    assert [b.raw for b in result.bindings] == ["Mod+A", "Mod+B", "F2"]


def test_first_command_to_claim_a_chord_wins_the_later_one_is_a_conflict():
    """
    "first command to claim a chord wins; the later one is a conflict"
    """
    result = resolve_command_bindings((cmd("a", "Mod+K"), cmd("b", "Mod+K")))
    assert len(result.bindings) == 1
    assert result.bindings[0].command_id == "a"
    assert [(c.raw, c.command_id, c.held_by) for c in result.conflicts] == [
        ("Mod+K", "b", "a")
    ]


def test_reports_duplicate_ids_and_keeps_the_first():
    """
    "reports duplicate ids and keeps the first"
    """
    result = resolve_command_bindings((cmd("a", "Mod+A"), cmd("a", "Mod+B")))
    assert list(result.duplicate_ids) == ["a"]
    # second "a" dropped entirely
    assert [b.raw for b in result.bindings] == ["Mod+A"]


def test_ignores_commands_with_no_keybinding():
    """
    "ignores commands with no keybinding"
    """
    result = resolve_command_bindings((cmd("a"), cmd("b", "Mod+B")))
    assert [b.command_id for b in result.bindings] == ["b"]


def test_detects_mod_vs_explicit_conflicts_per_platform():
    """
    "detects Mod-vs-explicit conflicts per platform"
    """
    # On win/linux, Mod == Ctrl, so "Mod+K" and "Ctrl+K" collide (but "Meta+K" doesn't).
    win = resolve_command_bindings(
        (cmd("a", "Mod+K"), cmd("b", "Ctrl+K"), cmd("c", "Meta+K")), False
    )
    assert [c.command_id for c in win.conflicts] == ["b"]
    assert [b.command_id for b in win.bindings] == ["a", "c"]
    # On macOS, Mod == Meta, so "Mod+K" collides with "Meta+K" instead.
    mac = resolve_command_bindings(
        (cmd("a", "Mod+K"), cmd("b", "Ctrl+K"), cmd("c", "Meta+K")), True
    )
    assert [c.command_id for c in mac.conflicts] == ["c"]
    assert [b.command_id for b in mac.bindings] == ["a", "b"]
