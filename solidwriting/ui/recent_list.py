# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Most-recently-used string list persisted through the preference store."""

from __future__ import annotations

import json

from solidwriting.ui.preference_store import preference_store

__all__ = ["push_recent", "read_recent"]


def read_recent(key: str, max: int) -> tuple[str, ...]:
    """Read the recent list for ``key`` (newest first), clamped to ``max``.
    storage error or malformed value.
    The parameter is named ``max`` verbatim; it shadows the builtin
    within this function, which never uses ``builtins.max``."""
    try:
        raw = preference_store().get_item(key)
        if not raw:
            return ()
        arr = json.loads(raw)
    except Exception:
        return ()
    if not isinstance(arr, list):
        return ()
    return tuple(v for v in arr if isinstance(v, str))[:max]


def push_recent(key: str, value: str, max: int) -> tuple[str, ...]:
    """Push ``value`` to the front of the recent list for ``key``.

    to ``max``, returns the new list, and swallows storage errors.
    """
    next_list = (value, *(v for v in read_recent(key, max) if v != value))[:max]
    try:
        payload = json.dumps(next_list, separators=(",", ":"), ensure_ascii=False)
        preference_store().set_item(key, payload)
    except Exception:
        pass
    return next_list
