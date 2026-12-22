# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Interface localization, locale resolution, and window geometry persistence."""

from __future__ import annotations

import json
import locale
import os
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final

from solidwriting.ui.locales import CATALOGS, LOCALE_NAMES

__all__ = [
    "CATALOGS",
    "INTERFACE_LANGUAGE_KEY",
    "LOCALE_NAMES",
    "RTL_LOCALES",
    "SUPPORTED_LOCALES",
    "WindowGeometryState",
    "add_language_listener",
    "catalog_for",
    "detect_system_locale",
    "get_active_locale",
    "is_rtl_locale",
    "language_names",
    "load_interface_locale",
    "load_window_geometry",
    "locale_name",
    "locale_options",
    "normalize_locale_tag",
    "resolve_locale",
    "save_interface_locale",
    "save_window_geometry",
    "set_active_locale",
    "stored_interface_locale",
    "tl",
]

#: Interface locales shipped with complete catalogs. Right-to-left locales are
#: intentionally excluded until the full shell has verified RTL layout.
SUPPORTED_LOCALES: Final[tuple[str, ...]] = (
    "en",
    "az",
    "de",
    "el",
    "es",
    "fr",
    "ja",
    "ko",
    "pt_BR",
    "ru",
    "rw",
    "tr",
    "zh_CN",
)
RTL_LOCALES: Final[frozenset[str]] = frozenset({"ar", "he", "fa", "ur"})
FALLBACK_LOCALE: Final[str] = "en"
INTERFACE_LANGUAGE_KEY: Final[str] = "sw-interface-language"

_FALLBACK_CATALOG: Final[Mapping[str, str]] = CATALOGS[FALLBACK_LOCALE]
_TR_CATALOG: Final[Mapping[str, str]] = CATALOGS["tr"]

_BASE_LOCALE_TAGS: Final[dict[str, str]] = {
    "az": "az",
    "de": "de",
    "el": "el",
    "en": "en",
    "es": "es",
    "fr": "fr",
    "ja": "ja",
    "ko": "ko",
    "pt": "pt_BR",
    "ru": "ru",
    "rw": "rw",
    "tr": "tr",
    "zh": "zh_CN",
}
# Windows returns locale names such as ``Turkish_Türkiye`` rather than BCP-47 tags.
_WINDOWS_LANGUAGE_NAMES: Final[dict[str, str]] = {
    "azerbaijani": "az",
    "chinese": "zh_CN",
    "english": "en",
    "french": "fr",
    "german": "de",
    "greek": "el",
    "japanese": "ja",
    "kinyarwanda": "rw",
    "korean": "ko",
    "portuguese": "pt_BR",
    "russian": "ru",
    "spanish": "es",
    "turkish": "tr",
}

_active_locale: str = FALLBACK_LOCALE


def normalize_locale_tag(raw: str | None) -> str | None:
    """Return a supported catalog tag for ``raw`` or ``None`` when unsupported."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    text = text.split(".", 1)[0].split("@", 1)[0]
    parts = [part for part in text.replace("_", "-").split("-") if part]
    if not parts:
        return None
    language = parts[0].lower()
    if language in _WINDOWS_LANGUAGE_NAMES:
        rest = " ".join(parts[1:]).lower()
        if language == "chinese" and any(
            marker in rest for marker in ("taiwan", "hong kong", "macau", "traditional")
        ):
            return None
        if language == "portuguese" and "portugal" in rest:
            return None
        return _WINDOWS_LANGUAGE_NAMES[language]
    if language not in _BASE_LOCALE_TAGS:
        return None
    tag = _BASE_LOCALE_TAGS[language]
    if language == "pt" and len(parts) > 1 and parts[1].lower() != "br":
        return None
    if language == "zh" and len(parts) > 1:
        region = parts[1].lower()
        if region not in {"cn", "hans", "hans-cn", "sg"}:
            return None
    return tag


def resolve_locale(raw: str | None, *, default: str = FALLBACK_LOCALE) -> str:
    """Resolve a locale tag, falling back to ``default`` (English by default)."""
    tag = normalize_locale_tag(raw)
    if tag is not None:
        return tag
    fallback = normalize_locale_tag(default)
    return fallback if fallback is not None else FALLBACK_LOCALE


def detect_system_locale() -> str:
    """Resolve the OS locale to a supported catalog tag, else English."""
    try:
        current, _encoding = locale.getlocale()
    except ValueError:
        current = None
    tag = normalize_locale_tag(current)
    if tag is not None:
        return tag
    if current is None or current.strip().lower() in {"", "c", "posix"}:
        for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
            value = os.environ.get(name)
            tag = normalize_locale_tag(value)
            if tag is not None:
                return tag
    return FALLBACK_LOCALE


def get_active_locale() -> str:
    return _active_locale


class _LanguageListeners:
    """Weakly-referenced callbacks notified when the active locale changes."""

    def __init__(self) -> None:
        self._items: list[weakref.ref[Any] | Callable[[str], None]] = []

    def add(self, callback: Callable[[str], None]) -> Callable[[], None]:
        entry: weakref.ref[Any] | Callable[[str], None]
        try:
            entry = weakref.WeakMethod(callback)  # type: ignore[arg-type]
        except TypeError:
            try:
                entry = weakref.ref(callback)
            except TypeError:
                entry = callback
        self._items.append(entry)

        def unsubscribe() -> None:
            if entry in self._items:
                self._items.remove(entry)

        return unsubscribe

    def emit(self, locale: str) -> None:
        alive: list[weakref.ref[Any] | Callable[[str], None]] = []
        for entry in list(self._items):
            if isinstance(entry, weakref.ref):
                callback = entry()
                if callback is None:
                    continue
                alive.append(entry)
            else:
                callback = entry
                alive.append(entry)
            try:
                callback(locale)
            except RuntimeError:
                continue
        self._items = alive


_LANGUAGE_LISTENERS = _LanguageListeners()


def add_language_listener(callback: Callable[[str], None]) -> Callable[[], None]:
    """Subscribe to active-locale changes; returns an unsubscribe callback."""
    return _LANGUAGE_LISTENERS.add(callback)


def set_active_locale(lang: str) -> str:
    """Set the active locale, falling back to English, and notify listeners."""
    global _active_locale
    previous = _active_locale
    _active_locale = resolve_locale(lang)
    if _active_locale != previous:
        _LANGUAGE_LISTENERS.emit(_active_locale)
    return _active_locale


def is_rtl_locale(lang: str | None = None) -> bool:
    code = (lang if lang is not None else _active_locale).strip().lower()
    code = code.replace("_", "-").split("-", 1)[0]
    return code in RTL_LOCALES


def language_names() -> dict[str, str]:
    """Return native display names keyed by shipped locale tag."""
    return {tag: LOCALE_NAMES[tag] for tag in SUPPORTED_LOCALES}


def locale_name(tag: str) -> str:
    """Return the native display name for one locale tag."""
    code = resolve_locale(tag)
    return LOCALE_NAMES.get(code, LOCALE_NAMES[FALLBACK_LOCALE])


def locale_options() -> tuple[tuple[str, str], ...]:
    """Return ``(tag, native name)`` pairs for the interface language picker."""
    return tuple((tag, LOCALE_NAMES[tag]) for tag in SUPPORTED_LOCALES)


@cache
def _merged_catalog(code: str) -> Mapping[str, str]:
    if code == FALLBACK_LOCALE:
        return _FALLBACK_CATALOG
    merged = dict(_FALLBACK_CATALOG)
    merged.update(CATALOGS.get(code, {}))
    return merged


def catalog_for(lang: str | None = None) -> dict[str, str]:
    """Return a copy of the merged catalog for ``lang`` (English fallback)."""
    code = resolve_locale(lang if lang is not None else _active_locale)
    return dict(_merged_catalog(code))


def tl(text: str, *, lang: str | None = None) -> str:
    """Translate a UI string for ``lang`` (defaults to the active locale)."""
    code = resolve_locale(lang if lang is not None else _active_locale)
    return _merged_catalog(code).get(text, text)


def stored_interface_locale() -> str | None:
    """Return the persisted interface locale, or ``None`` when unset/invalid."""
    from solidwriting.ui.preference_store import preference_store

    try:
        raw = preference_store().get_item(INTERFACE_LANGUAGE_KEY)
    except Exception:
        return None
    return normalize_locale_tag(raw) if raw else None


def load_interface_locale() -> str:
    """Resolve the startup locale: saved choice first, then the system locale."""
    stored = stored_interface_locale()
    return stored if stored is not None else detect_system_locale()


def save_interface_locale(language: str) -> str:
    """Apply and persist the interface locale, returning the canonical tag."""
    from solidwriting.ui.preference_store import preference_store

    active = set_active_locale(language)
    preference_store().set_item(INTERFACE_LANGUAGE_KEY, active)
    return active


@dataclass(frozen=True, slots=True)
class WindowGeometryState:
    """Persisted top-level window bounds and maximized state."""

    x: int
    y: int
    width: int
    height: int
    maximized: bool = False


def save_window_geometry(path: Path, state: WindowGeometryState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "x": int(state.x),
        "y": int(state.y),
        "width": max(320, int(state.width)),
        "height": max(240, int(state.height)),
        "maximized": bool(state.maximized),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_window_geometry(path: Path) -> WindowGeometryState | None:
    if not path.is_file():
        return None
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        return WindowGeometryState(
            x=int(raw.get("x", 80)),
            y=int(raw.get("y", 60)),
            width=max(320, int(raw.get("width", 1280))),
            height=max(240, int(raw.get("height", 820))),
            maximized=bool(raw.get("maximized", False)),
        )
    except (OSError, ValueError, TypeError):
        return None
