# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editing shortcuts → commands - the modifier-chord editing surface."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final, Literal

from solidwriting.editor.commands import insert_column_break, insert_page_break
from solidwriting.editor.state import Command

__all__ = [
    "CommandBinding",
    "Conflict",
    "EditorCommand",
    "KEYMAP_ENTRIES",
    "KeyEventLike",
    "KeymapDeps",
    "KeymapEntry",
    "ParsedChord",
    "ResolveResult",
    "StyleKey",
    "chord_matches",
    "create_keymap_handler",
    "key_matches",
    "normalize_chord",
    "parse_chord",
    "resolve_command_bindings",
]

StyleKey = Literal[
    "bold",
    "italic",
    "underline",
    "strikethrough",
    "caps",
    "smallCaps",
    "doubleStrikethrough",
]


@dataclass(slots=True)
class KeyEventLike:

    key: str
    code: str | None = None
    ctrl_key: bool = False
    alt_key: bool = False
    shift_key: bool = False
    meta_key: bool = False
    prevented_default: bool = False

    def prevent_default(self) -> None:
        self.prevented_default = True


@dataclass(frozen=True, slots=True)
class KeymapDeps:

    dispatch: Callable[[Command], None]
    undo: Callable[[], None]
    redo: Callable[[], None]
    # Range -> restyle ops; collapsed caret -> pending typing style.
    toggle_style: Callable[[StyleKey], None]


@dataclass(frozen=True, slots=True)
class KeymapEntry:

    chord: str
    label: str


KEYMAP_ENTRIES: tuple[KeymapEntry, ...] = (
    KeymapEntry("Ctrl+B", "Bold"),
    KeymapEntry("Ctrl+I", "Italic"),
    KeymapEntry("Ctrl+U", "Underline"),
    KeymapEntry("Ctrl+Z", "Undo"),
    KeymapEntry("Ctrl+Shift+Z", "Redo"),
    KeymapEntry("Ctrl+Y", "Redo"),
    KeymapEntry("Ctrl+Enter", "Page break"),
    KeymapEntry("Ctrl+Shift+Enter", "Column break"),
)


def _physical_code_for(target: str) -> str | None:
    """
    The ``KeyboardEvent.code`` for a single-character shortcut target at its
    US-QWERTY physical position (letters → ``KeyX``, digits → ``DigitN``,
    common punctuation). Returns None for a target with no stable physical
    mapping.
    """
    if "a" <= target <= "z":
        return "Key" + target.upper()
    if "0" <= target <= "9":
        return "Digit" + target
    punct = {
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
    return punct.get(target)


def key_matches(target: str, ev: KeyEventLike) -> bool:
    """Does a keyboard event's key match the shortcut target ``target`` (a lower-cased key name -
    "z", "/", "enter", "arrowup", "f2")? HYBRID layout handling, the crux of the fix for
    non-Latin keyboards:

    - ``KeyboardEvent.key`` carries the LAYOUT-PRODUCED character, so on a Cyrillic layout the
    physical Z key yields the Cyrillic letter я and no ASCII shortcut matches - every
    Ctrl-chord was silently dead for those users; - We match the produced character when it is
    ASCII (a Latin layout, or a deliberate remap like Dvorak/AZERTY whose users expect the
    """
    t = target.lower()
    raw_key = ev.key
    key = raw_key.lower()
    # Named (multi-char) keys are layout-independent - compare directly.
    if len(t) != 1:
        return key == t
    # Single-char target: an ASCII produced character is authoritative (do NOT also
    # consult code, so a remapped 'z' matches key 'z' and not physical KeyZ).
    if len(raw_key) == 1 and ord(raw_key) < 128:
        return key == t
    # Produced character is non-ASCII (or absent) → use the physical key position.
    code = ev.code or ""
    if not code:
        return key == t  # no code available → degrade to key-only
    want = _physical_code_for(t)
    return want is not None and code == want




@dataclass(frozen=True, slots=True)
class ParsedChord:
    """
    ``mod`` is the platform-agnostic Ctrl/Cmd modifier; when set it matches
    Ctrl OR Meta so a single binding works on every OS.
    """

    key: str  # lower-cased KeyboardEvent.key
    mod: bool
    ctrl: bool
    alt: bool
    shift: bool
    meta: bool


_MODIFIERS: Final[frozenset[str]] = frozenset(
    {
        "mod",
        "ctrl",
        "control",
        "alt",
        "option",
        "shift",
        "meta",
        "cmd",
        "command",
        "win",
        "super",
    }
)


@dataclass(frozen=True, slots=True)
class EditorCommand:
    """``keybinding`` is a chord string ("Mod+Shift+K") or a tuple of them; omit
    it for a command that is only invoked programmatically. ``run`` receives
    the editor-handle context and"""

    id: str
    label: str | None = None
    keybinding: str | tuple[str, ...] | None = None
    # needs it keyword-only (a required field cannot follow defaulted ones).
    run: Callable[..., None] = field(kw_only=True)


def parse_chord(binding: str) -> ParsedChord | None:
    """
    Parse a chord string ("Mod+Shift+K") into a ``ParsedChord``, or None if it
    has no non-modifier key. Whitespace and case are ignored; ``+`` separates
    segments.
    """
    key = ""
    mod = ctrl = alt = shift = meta = False
    parts = [p for p in (s.strip() for s in binding.split("+")) if p]
    for part in parts:
        lower = part.lower()
        if lower in _MODIFIERS:
            if lower == "mod":
                mod = True
            elif lower in ("ctrl", "control"):
                ctrl = True
            elif lower in ("alt", "option"):
                alt = True
            elif lower == "shift":
                shift = True
            else:
                meta = True  # meta / cmd / command / win / super
        else:
            # The final non-modifier segment is the key (last one wins).
            key = lower
    if not key:
        return None
    return ParsedChord(key=key, mod=mod, ctrl=ctrl, alt=alt, shift=shift, meta=meta)


def _effective_modifiers(chord: ParsedChord, mac: bool) -> tuple[bool, bool]:
    return (chord.ctrl or (chord.mod and not mac), chord.meta or (chord.mod and mac))


def chord_matches(chord: ParsedChord, ev: KeyEventLike, mac: bool = False) -> bool:
    """
    Does an event satisfy a parsed chord? ``mod`` resolves to Ctrl on
    Windows/Linux and Meta (⌘) on macOS (via ``mac``), and the OPPOSITE
    modifier must be absent - so a Windows "Mod+S" fires on Ctrl+S but not on
    the Windows/Meta key. Explicit ``ctrl``/``meta`` still require that exact
    modifier. All four modifiers are matched exactly, so an extra held
    modifier never counts as a match.
    """
    if not key_matches(chord.key, ev):
        return False  # hybrid key/code match (non-Latin layouts)
    if chord.shift != ev.shift_key:
        return False
    if chord.alt != ev.alt_key:
        return False
    ctrl, meta = _effective_modifiers(chord, mac)
    return ev.ctrl_key == ctrl and ev.meta_key == meta


def normalize_chord(chord: ParsedChord, mac: bool = False) -> str:
    """
    A canonical, order-independent string for a chord - would detect two
    commands claiming the same shortcut. ``mac`` resolves ``mod`` to its
    concrete modifier so, e.g., "Mod+K" and "Ctrl+K" are the same chord on
    Windows/Linux (and "Mod+K" and "Meta+K" on macOS).
    """
    ctrl, meta = _effective_modifiers(chord, mac)
    mods: list[str] = []
    if ctrl:
        mods.append("ctrl")
    if meta:
        mods.append("meta")
    if chord.alt:
        mods.append("alt")
    if chord.shift:
        mods.append("shift")
    mods.sort()
    return "+".join([*mods, chord.key])


@dataclass(frozen=True, slots=True)
class CommandBinding:

    chord: ParsedChord
    command_id: str
    raw: str  # the raw binding string, for diagnostics


@dataclass(frozen=True, slots=True)
class Conflict:

    raw: str
    command_id: str
    held_by: str


@dataclass(frozen=True, slots=True)
class ResolveResult:

    bindings: tuple[CommandBinding, ...]
    conflicts: tuple[Conflict, ...]
    duplicate_ids: tuple[str, ...]


def resolve_command_bindings(
    commands: tuple[EditorCommand, ...], mac: bool = False
) -> ResolveResult:
    """Flatten commands into an ordered binding list and report conflicts.
    - Skips commands with a duplicate ``id`` (first registration wins).
    - A later binding on the same normalized chord is dropped and reported in
      ``conflicts`` so the wiring can warn - first-registered shortcut wins,
      which keeps behavior deterministic regardless of registration timing."""
    bindings: list[CommandBinding] = []
    conflicts: list[Conflict] = []
    duplicate_ids: list[str] = []
    seen_ids: set[str] = set()
    claimed: dict[str, str] = {}  # normalized chord → commandId

    for cmd in commands:
        if cmd.id in seen_ids:
            duplicate_ids.append(cmd.id)
            continue
        seen_ids.add(cmd.id)
        if cmd.keybinding is None:
            raws: tuple[str, ...] = ()
        elif isinstance(cmd.keybinding, str):
            raws = (cmd.keybinding,)
        else:
            raws = cmd.keybinding
        for raw in raws:
            chord = parse_chord(raw)
            if chord is None:
                continue
            norm = normalize_chord(chord, mac)
            held_by = claimed.get(norm)
            if held_by is not None:
                conflicts.append(Conflict(raw=raw, command_id=cmd.id, held_by=held_by))
                continue
            claimed[norm] = cmd.id
            bindings.append(CommandBinding(chord=chord, command_id=cmd.id, raw=raw))
    return ResolveResult(
        bindings=tuple(bindings), conflicts=tuple(conflicts), duplicate_ids=tuple(duplicate_ids)
    )


def create_keymap_handler(deps: KeymapDeps) -> Callable[[KeyEventLike], None]:

    def handler(ev: KeyEventLike) -> None:
        ctrl = ev.ctrl_key or ev.meta_key
        # Alt must be absent: Windows reports AltGr as Ctrl+Alt, and the physical-code
        # fallback below would otherwise read AltGr+Z on a Polish layout (produces 'ż',
        # code 'KeyZ') as Ctrl+Z - swallowing a character the user meant to type.
        if not ctrl or ev.alt_key:
            return
        # Match via key_matches (hybrid key/physical-code) so these chords fire under
        # non-Latin keyboard layouts, where ev.key is the produced character (e.g. 'я'
        # for the physical Z), not the Latin letter.
        if key_matches("enter", ev):
            # Ctrl+Enter = page break; Ctrl+Shift+Enter = column break (OOXML).
            factory = insert_column_break if ev.shift_key else insert_page_break
            deps.dispatch(factory())
            ev.prevent_default()  # also stops the proxy from splitting or softening the key
            return
        if key_matches("z", ev):
            if ev.shift_key:
                deps.redo()
            else:
                deps.undo()
            ev.prevent_default()
            return
        if key_matches("y", ev):
            deps.redo()
            ev.prevent_default()
            return
        if key_matches("b", ev):
            deps.toggle_style("bold")
            ev.prevent_default()
            return
        if key_matches("i", ev):
            deps.toggle_style("italic")
            ev.prevent_default()
            return
        if key_matches("u", ev):
            deps.toggle_style("underline")
            ev.prevent_default()
            return

    return handler
