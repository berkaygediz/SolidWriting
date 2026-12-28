# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared defaults, option catalogs and folder helpers for Settings."""

from __future__ import annotations

import getpass
import os
from pathlib import Path
from typing import Final

__all__ = [
    "DEFAULT_AUTHOR_FALLBACK",
    "DEFAULT_AUTHOR_NAME",
    "DEFAULT_PAGE_SIZE",
    "DEFAULT_PAGE_SIZE_OPTIONS",
    "PAGE_SIZE_SETUP_NAMES",
    "SAVE_FORMAT_OPTIONS",
    "TEMPLATES_FOLDER_KEY",
    "UI_SCALE_DEFAULT",
    "UI_SCALE_MAX",
    "UI_SCALE_MIN",
    "UI_SCALE_PRESETS",
    "create_directory",
    "detect_default_author_name",
    "ensure_templates_folder",
    "normalize_ui_scale",
    "open_directory",
    "open_templates_folder",
    "page_size_setup_name",
    "resolve_author_name",
    "resolve_directory_path",
    "resolve_templates_folder",
    "ui_scale_options",
]

#: Neutral fallback used for document metadata/comments when no author name is available.
DEFAULT_AUTHOR_FALLBACK: Final[str] = "Author"
_IGNORED_OS_USERS: Final[frozenset[str]] = frozenset({"", "unknown", "root", "system"})


def detect_default_author_name() -> str:
    """Detect the current OS account name for fresh profiles, or ``""`` if unavailable."""
    try:
        raw = (getpass.getuser() or "").strip()
    except Exception:
        return ""
    if raw.lower() in _IGNORED_OS_USERS:
        return ""
    return raw


#: The editable default author name offered on fresh profiles (detected from the OS).
DEFAULT_AUTHOR_NAME: Final[str] = detect_default_author_name()

UI_SCALE_MIN: Final[int] = 50
UI_SCALE_MAX: Final[int] = 200
UI_SCALE_DEFAULT: Final[str] = "100"
UI_SCALE_PRESETS: Final[tuple[str, ...]] = (
    "50",
    "75",
    "100",
    "125",
    "150",
    "175",
    "200",
)

DEFAULT_PAGE_SIZE: Final[str] = "letter"
DEFAULT_PAGE_SIZE_OPTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("letter", "Letter"),
    ("a4", "A4"),
    ("legal", "Legal"),
    ("a3", "A3"),
    ("tabloid", "Tabloid"),
)
PAGE_SIZE_SETUP_NAMES: Final[dict[str, str]] = {
    "letter": "Letter",
    "a4": "A4",
    "legal": "Legal",
    "a3": "A3",
    "tabloid": "Tabloid",
}

#: Formats the Save As backend accepts, ordered from everyday editable
#: documents through export-only output.
SAVE_FORMAT_OPTIONS: Final[tuple[tuple[str, str], ...]] = (
    ("docx", "DOCX (OOXML)"),
    ("docm", "DOCM (OOXML, macros)"),
    ("odt", "ODT (OpenDocument)"),
    ("ott", "OTT (Template)"),
    ("fodt", "FODT (Flat XML)"),
    ("rtf", "RTF (Rich Text)"),
    ("markdown", "Markdown"),
    ("html", "HTML"),
    ("pdf", "PDF (Export)"),
)

TEMPLATES_FOLDER_KEY: Final[str] = "sw-templates-folder"


def resolve_author_name(raw: str | None) -> str:
    """Return ``raw`` trimmed, else the detected OS user, else ``"Author"``."""
    cleaned = (raw or "").strip()
    if cleaned:
        return cleaned
    detected = detect_default_author_name()
    return detected if detected else DEFAULT_AUTHOR_FALLBACK


def normalize_ui_scale(raw: str | None) -> str:
    """Clamp a saved interface scale into the supported 50-200 range."""
    text = UI_SCALE_DEFAULT if raw is None else str(raw).strip()
    try:
        value = int(text)
    except ValueError:
        return UI_SCALE_DEFAULT
    return str(max(UI_SCALE_MIN, min(UI_SCALE_MAX, value)))


def ui_scale_options(current: str | None = None) -> tuple[tuple[str, str], ...]:
    """Return the preset scale steps plus a valid non-preset saved value."""
    values = list(UI_SCALE_PRESETS)
    normalized = normalize_ui_scale(current)
    if normalized not in values:
        values.append(normalized)
        values.sort(key=int)
    return tuple((value, f"{value}%") for value in values)


def page_size_setup_name(value: str | None) -> str | None:
    """Map a stored page-size preference to a document builder size name."""
    key = (value or "").strip().lower()
    return PAGE_SIZE_SETUP_NAMES.get(key)


def resolve_directory_path(raw: str | None) -> Path | None:
    """Resolve a configured directory preference to an absolute path."""
    text = (raw or "").strip()
    if not text:
        return None
    expanded = os.path.expandvars(os.path.expanduser(text))
    try:
        path = Path(expanded)
        if not path.is_absolute():
            path = Path.home() / path
        return path.resolve()
    except (OSError, ValueError):
        return Path(expanded)


def resolve_templates_folder(raw: str | None = None) -> Path | None:
    """Resolve the configured personal templates folder."""
    if raw is None:
        from solidwriting.ui.preference_store import preference_store

        raw = preference_store().get_item(TEMPLATES_FOLDER_KEY)
    return resolve_directory_path(raw)


def create_directory(path: Path) -> Path:
    """Create ``path`` and its parents when missing."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_templates_folder(raw: str | None = None) -> Path | None:
    """Resolve the templates folder and create it on disk when configured."""
    path = resolve_templates_folder(raw)
    if path is None:
        return None
    return create_directory(path)


def open_directory(path: Path) -> bool:
    """Ask the platform to open an existing directory in its file manager."""
    if not path.is_dir():
        return False
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))


def open_templates_folder(raw: str | None = None, *, create: bool = False) -> bool:
    """Open the configured templates folder, optionally creating it first."""
    path = ensure_templates_folder(raw) if create else resolve_templates_folder(raw)
    if path is None:
        return False
    return open_directory(path)
