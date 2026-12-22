# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Small persistent preference store backed by JSON or memory."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Protocol

__all__ = [
    "PreferenceStore",
    "JsonPreferenceStore",
    "MemoryPreferenceStore",
    "preference_directory",
    "preference_store",
    "reset_preference_store",
    "set_preference_store",
]


class PreferenceStore(Protocol):
    """Key/value storage for UI preferences."""

    def get_item(self, key: str) -> str | None:
        ...

    def set_item(self, key: str, value: str) -> None:
        ...


class MemoryPreferenceStore:
    """In-memory backend, installed as the process default.

    Tests and the persistent shell store can replace it through
    :func:`set_preference_store`, so callers never guard a missing backend.
    """

    __slots__ = ("_data",)

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get_item(self, key: str) -> str | None:
        return self._data.get(key)

    def set_item(self, key: str, value: str) -> None:
        self._data[key] = value


def preference_directory() -> Path:
    """Return the per-user configuration directory."""
    override = os.environ.get("SOLIDWRITING_CONFIG_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        root = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return root / "SolidWriting"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "SolidWriting"
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "solidwriting"


class JsonPreferenceStore:
    """Read scalar settings and replace the preferences file atomically."""

    schema_version = 1

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = RLock()
        self._root: dict[str, object] = {}
        self._values: dict[str, object] = {}
        self._writable = True
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(payload, dict):
            if "schema_version" not in payload:
                self._values = payload
            else:
                self._root = payload
                self._writable = payload["schema_version"] == self.schema_version
                values = payload.get("preferences")
                if isinstance(values, dict):
                    self._values = values

    def get_item(self, key: str) -> str | None:
        with self._lock:
            value = self._values.get(key)
            return value if isinstance(value, str) else None

    def set_item(self, key: str, value: str) -> None:
        with self._lock:
            if self._values.get(key) == value:
                return
            values = {**self._values, key: value}
            if self._writable:
                self._save(values)
            self._values = values

    def _save(self, values: dict[str, object]) -> None:
        payload = {**self._root, "schema_version": self.schema_version, "preferences": values}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        pending: Path | None = None
        try:
            with NamedTemporaryFile(
                mode="w", dir=self.path.parent, encoding="utf-8", delete=False
            ) as handle:
                pending = Path(handle.name)
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            pending.replace(self.path)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)


#: The process-wide backend, resolved at call time. Swappable via
#: :func:`set_preference_store` / :func:`reset_preference_store`.
_storage: PreferenceStore = MemoryPreferenceStore()


def preference_store() -> PreferenceStore:
    """The current backend."""
    return _storage


def set_preference_store(storage: PreferenceStore) -> None:
    """Install ``storage`` as the backend (tests / the persistent shell store)."""
    global _storage
    _storage = storage


def reset_preference_store() -> None:
    """Restore the default in-memory backend (TEST ONLY - autouse fixtures)."""
    global _storage
    _storage = MemoryPreferenceStore()
