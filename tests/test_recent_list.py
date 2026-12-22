# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.recent_list`` - the shared most-recently-used list."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from solidwriting.ui.preference_store import reset_preference_store, set_preference_store
from solidwriting.ui.recent_list import push_recent, read_recent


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
        raise RuntimeError("blocked")

    def set_item(self, key: str, value: str) -> None:
        raise RuntimeError("blocked")


@pytest.fixture(autouse=True)
def _fresh_storage() -> Iterator[None]:
    """A fresh store per test + reset after."""
    set_preference_store(_MapStorage())
    yield
    reset_preference_store()


# ---------------------------------------------------------------------------


def test_returns_empty_for_an_empty_unknown_key() -> None:
    """
    "returns [] for an empty/unknown key"
    """
    assert read_recent("k", 8) == ()


def test_pushes_newest_first_and_reads_back() -> None:
    """
    "pushes newest-first and reads back"
    """
    push_recent("k", "a", 8)
    push_recent("k", "b", 8)
    assert read_recent("k", 8) == ("b", "a")


def test_de_duplicates_moving_a_repeat_to_the_front() -> None:
    """
    "de-duplicates, moving a repeat to the front"
    """
    push_recent("k", "a", 8)
    push_recent("k", "b", 8)
    push_recent("k", "a", 8)
    assert read_recent("k", 8) == ("a", "b")


def test_clamps_to_the_max_length_oldest_dropped() -> None:
    """
    "clamps to the max length (oldest dropped)"
    """
    for c in ("a", "b", "c", "d"):
        push_recent("k", c, 3)
    assert read_recent("k", 3) == ("d", "c", "b")


def test_survives_a_malformed_stored_value_and_a_thrown_storage() -> None:
    """
    "survives a malformed stored value and a thrown storage"
    """
    store = _MapStorage()
    set_preference_store(store)
    store.set_item("k", "not json")
    assert read_recent("k", 8) == ()
    set_preference_store(_DeniedStorage())
    assert read_recent("k", 8) == ()
    push_recent("k", "a", 8)
