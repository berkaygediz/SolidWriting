# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Session-scoped identifier generation."""

from __future__ import annotations

__all__ = [
    "IdGenerator",
    "create_id_generator",
    "configure_ids",
    "fresh_id",
    "current_site_id",
]

_BASE36_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _to_base36(n: int) -> str:
    """Base-36 encoding for non-negative integers."""
    if n == 0:
        return "0"
    out: list[str] = []
    while n > 0:
        out.append(_BASE36_DIGITS[n % 36])
        n //= 36
    return "".join(reversed(out))


class IdGenerator:
    """
    A plain slotted class rather than a frozen dataclass: the counter is
    intentionally mutable (``next()`` advances it).
    """

    __slots__ = ("_site_id", "_n")

    def __init__(self, site_id: str, start: int = 0) -> None:
        self._site_id = site_id
        self._n = start

    @property
    def site_id(self) -> str:
        return self._site_id

    def next(self) -> str:
        minted = f"{self._site_id}-{_to_base36(self._n)}"
        self._n += 1
        return minted

    def count(self) -> int:
        return self._n


def create_id_generator(site_id: str, start: int = 0) -> IdGenerator:
    return IdGenerator(site_id, start)


_active: IdGenerator = IdGenerator("local")


def configure_ids(site_id: str, start: int = 0) -> None:
    global _active
    _active = IdGenerator(site_id, start)


def fresh_id() -> str:
    return _active.next()


def current_site_id() -> str:
    return _active.site_id
