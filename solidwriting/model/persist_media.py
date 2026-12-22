# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Persist image bytes alongside a serialized document."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

__all__ = [
    "MediaBlob",
    "media_id_for_bytes",
    "MediaStore",
    "MemoryMediaStore",
]


@dataclass(frozen=True, slots=True)
class MediaBlob:

    # sha256 hex of ``bytes`` - see media_id_for_bytes.
    media_id: str
    mime: str
    bytes: bytes


@runtime_checkable
class MediaStore(Protocol):

    def has(self, media_id: str) -> bool:
        ...

    def get(self, media_id: str) -> MediaBlob | None:
        ...

    def put(self, blob: MediaBlob) -> None:
        ...


def media_id_for_bytes(data: bytes) -> str:
    """
    The content address of some bytes: lowercase hex SHA-256. Both the client
    and the server hash with this exact algorithm so addresses agree.
    """
    return hashlib.sha256(data).hexdigest()


class MemoryMediaStore:
    """
    The application's default store for a session; also used by tests. Dicts
    keep insertion order, so ``ids()`` iterates deterministically.
    """

    __slots__ = ("_map",)

    def __init__(self) -> None:
        self._map: dict[str, MediaBlob] = {}

    def has(self, media_id: str) -> bool:
        return media_id in self._map

    def get(self, media_id: str) -> MediaBlob | None:
        return self._map.get(media_id)

    def put(self, blob: MediaBlob) -> None:
        self._map[blob.media_id] = blob

    def delete(self, media_id: str) -> None:
        """
        Drops one entry; deleting an absent id is a no-op, like ``Map.delete``.
        """
        self._map.pop(media_id, None)

    def ids(self) -> tuple[str, ...]:
        return tuple(self._map)
