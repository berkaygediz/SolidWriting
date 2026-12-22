# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the persistent media store."""

from __future__ import annotations

from solidwriting.model.persist_media import (
    MediaBlob,
    MediaStore,
    MemoryMediaStore,
    media_id_for_bytes,
)


def test_memory_media_store_put_get_has_delete_and_ids() -> None:
    store = MemoryMediaStore()
    assert not store.has("a")
    assert store.get("a") is None

    blob = MediaBlob(media_id="a", mime="image/png", bytes=b"\x89PNG\r\n")
    store.put(blob)
    assert store.has("a")
    assert store.get("a") == blob
    assert store.ids() == ("a",)

    store.put(MediaBlob(media_id="b", mime="image/jpeg", bytes=b"jpeg"))

    assert store.ids() == ("a", "b")

    # Re-put replaces in place (Map.set semantics) without moving the id.
    store.put(MediaBlob(media_id="a", mime="image/webp", bytes=b"webp"))
    assert store.get("a").mime == "image/webp"  # type: ignore[union-attr]
    assert store.ids() == ("a", "b")

    store.delete("a")
    assert store.ids() == ("b",)
    store.delete("missing")  # deleting an absent id is a no-op, like Map.delete


def test_memory_media_store_satisfies_the_media_store_protocol() -> None:
    store: MediaStore = MemoryMediaStore()
    assert isinstance(store, MediaStore)  # @runtime_checkable structural match


def test_media_id_for_bytes_is_stable_and_content_addressed() -> None:
    # sha256 ids are lowercase hex, stable across calls, and dedupe identical
    # bytes while separating different ones.
    first = media_id_for_bytes(b"payload")
    assert first == media_id_for_bytes(b"payload")
    assert first != media_id_for_bytes(b"payload!")
    assert len(first) == 64
    assert set(first) <= set("0123456789abcdef")
