# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Scalar application preferences persisted through the preference store."""

from __future__ import annotations

from collections.abc import Sequence

from solidwriting.ui.preference_store import preference_store

__all__ = ["read_pref", "write_pref"]


def read_pref(key: str, allowed: Sequence[str]) -> str | None:
    """Read the preference at ``key``, but only if it is one of ``allowed``.

    error, an absent value, or a value outside ``allowed``.
    """
    try:
        raw = preference_store().get_item(key)
        return raw if raw and raw in allowed else None
    except Exception:
        return None


def write_pref(key: str, value: str) -> None:
    """Persist ``value`` at ``key``.

    are a nicety).
    """
    try:
        preference_store().set_item(key, value)
    except Exception:
        pass
