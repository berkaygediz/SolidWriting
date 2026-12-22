# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.prefs`` - the scalar preference store."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from solidwriting.ui.preference_store import reset_preference_store, set_preference_store
from solidwriting.ui.prefs import read_pref, write_pref

THEMES = ("light", "dark", "system")


class _MapStorage:
    """Minimal in-memory preference store."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get_item(self, key: str) -> str | None:
        return self.store.get(key)

    def set_item(self, key: str, value: str) -> None:
        self.store[key] = value


class _DeniedStorage:

    def get_item(self, key: str) -> str | None:
        raise RuntimeError("denied")

    def set_item(self, key: str, value: str) -> None:
        raise RuntimeError("denied")


@pytest.fixture(autouse=True)
def _fresh_storage() -> Iterator[None]:
    """A fresh store per test + reset afterwards."""
    set_preference_store(_MapStorage())
    yield
    reset_preference_store()


# ---------------------------------------------------------------------------


def test_round_trips_an_allowed_value() -> None:
    """
    "round-trips an allowed value"
    """
    assert read_pref("solidwriting:pref:theme", THEMES) is None  # absent → None
    write_pref("solidwriting:pref:theme", "dark")
    assert read_pref("solidwriting:pref:theme", THEMES) == "dark"


def test_rejects_a_value_outside_the_allowed_set() -> None:
    """
    "rejects a value outside the allowed set"
    """
    store = _MapStorage()
    set_preference_store(store)
    store.set_item("solidwriting:pref:theme", "chartreuse")  # not one of THEMES
    assert read_pref("solidwriting:pref:theme", THEMES) is None


def test_returns_none_and_never_throws_when_storage_is_unavailable() -> None:
    """
    Returns None (never throws) when storage is unavailable.
    """
    set_preference_store(_DeniedStorage())
    assert read_pref("solidwriting:pref:theme", THEMES) is None
    write_pref("solidwriting:pref:theme", "dark")
