# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Mutable model dictionaries that invalidate derived document caches."""

from __future__ import annotations

from threading import Lock
from typing import Any, Self, TypeVar

K = TypeVar("K")
V = TypeVar("V")

_MUTATION_EPOCH = 0
_MUTATION_LOCK = Lock()


def mutation_epoch() -> int:
    """Return the process-wide epoch for mutations to model dictionaries."""
    with _MUTATION_LOCK:
        return _MUTATION_EPOCH


def _mark_mutated() -> None:
    global _MUTATION_EPOCH
    with _MUTATION_LOCK:
        _MUTATION_EPOCH += 1


class VersionedDict(dict[K, V]):
    """A normal dict whose mutations advance the model-cache epoch."""

    __slots__ = ()

    def __setitem__(self, key: K, value: V) -> None:
        super().__setitem__(key, value)
        _mark_mutated()

    def __delitem__(self, key: K) -> None:
        super().__delitem__(key)
        _mark_mutated()

    def clear(self) -> None:
        if self:
            super().clear()
            _mark_mutated()

    def pop(self, key: K, *default: Any) -> V | Any:
        had_key = key in self
        value = super().pop(key, *default)
        if had_key:
            _mark_mutated()
        return value

    def popitem(self) -> tuple[K, V]:
        item = super().popitem()
        _mark_mutated()
        return item

    def setdefault(self, key: K, default: V | None = None) -> V:
        if key in self:
            return self[key]
        value = super().setdefault(key, default)  # type: ignore[arg-type]
        _mark_mutated()
        return value

    def update(self, *args: Any, **kwargs: Any) -> None:
        if args or kwargs:
            super().update(*args, **kwargs)
            _mark_mutated()

    def __ior__(self, other: Any, /) -> Self:  # type: ignore[override, misc]
        super().__ior__(other)
        _mark_mutated()
        return self
