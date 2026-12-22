# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The session image registry bounds decoded images without losing media bytes."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage

from solidwriting.ui import image_registry


@pytest.fixture(autouse=True)
def _fresh_image_registry() -> Iterator[None]:
    image_registry.clear_images()
    yield
    image_registry.clear_images()


def _png(color: str) -> tuple[bytes, int]:
    image = QImage(1024, 1024, QImage.Format.Format_RGBA8888)
    image.fill(QColor(color))
    buffer = QBuffer()
    assert buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    payload = bytes(buffer.data())
    buffer.close()
    return payload, image.sizeInBytes()


def _assert_color(image: image_registry.QtPaintImage | None, color: str) -> None:
    assert image is not None
    assert image.image.pixelColor(10, 20).rgba() == QColor(color).rgba()


def test_decoded_image_cache_evicts_least_recently_used_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Eviction drops only cache references; owners can still resolve by src."""
    first_data, image_bytes = _png("#c01020")
    second_data, _ = _png("#20c030")
    third_data, _ = _png("#3040c0")
    monkeypatch.setattr(
        image_registry, "_DECODED_CACHE_MAX_BYTES", image_bytes * 2
    )
    monkeypatch.setattr(image_registry, "_DECODED_CACHE_MAX_ENTRIES", 8)

    first_src = image_registry.register_image_bytes(first_data)
    shared_first_src = image_registry.register_image_bytes(first_data)
    second_src = image_registry.register_image_bytes(second_data)
    third_src = image_registry.register_image_bytes(third_data)
    assert shared_first_src == first_src

    first = image_registry.resolve_image(first_src)
    second = image_registry.resolve_image(second_src)
    assert image_registry.resolve_image(first_src) is first
    _assert_color(first, "#c01020")
    _assert_color(second, "#20c030")
    assert image_registry._decoded_bytes == image_bytes * 2

    third = image_registry.resolve_image(third_src)
    _assert_color(third, "#3040c0")
    assert list(image_registry._decoded) == [first_src, third_src]
    assert image_registry._decoded_bytes == image_bytes * 2

    # The encoded record survives eviction and can be decoded again for another
    # document owner; the earlier caller's image remains valid independently.
    assert image_registry.image_bytes(second_src) == second_data
    assert image_registry.registered_images()[second_src] == second_data
    _assert_color(second, "#20c030")
    second_again = image_registry.resolve_image(second_src)
    assert second_again is not second
    _assert_color(second_again, "#20c030")
    assert list(image_registry._decoded) == [third_src, second_src]
    assert image_registry._decoded_bytes == image_bytes * 2


def test_oversized_decoded_image_is_not_cached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload, decoded_bytes = _png("#8040a0")
    monkeypatch.setattr(image_registry, "_DECODED_CACHE_MAX_BYTES", decoded_bytes - 1)
    src = image_registry.register_image_bytes(payload)

    first = image_registry.resolve_image(src)
    _assert_color(first, "#8040a0")
    assert src not in image_registry._decoded
    assert image_registry._decoded_bytes == 0
    assert image_registry.image_bytes(src) == payload

    second = image_registry.resolve_image(src)
    assert second is not first
    _assert_color(second, "#8040a0")


def test_reregistering_image_releases_decoded_budget_and_refreshes_pixels() -> None:
    first_data, image_bytes = _png("#8040a0")
    second_data, _ = _png("#d06030")
    src = "shared-source"
    image_registry.register_image(src, first_data)

    first = image_registry.resolve_image(src)
    _assert_color(first, "#8040a0")
    assert image_registry._decoded_bytes == image_bytes

    image_registry.register_image(src, second_data)
    assert src not in image_registry._decoded
    assert image_registry._decoded_bytes == 0
    assert image_registry.image_bytes(src) == second_data

    second = image_registry.resolve_image(src)
    assert second is not first
    _assert_color(first, "#8040a0")
    _assert_color(second, "#d06030")


def test_invalid_image_cache_entries_are_count_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(image_registry, "_DECODED_CACHE_MAX_ENTRIES", 2)
    monkeypatch.setattr(image_registry, "_DECODED_CACHE_MAX_BYTES", 1024)

    sources = ("invalid-one", "invalid-two", "invalid-three")
    for src in sources:
        image_registry.register_image(src, b"not an image")
        assert image_registry.resolve_image(src) is None

    assert list(image_registry._decoded) == list(sources[1:])
    assert image_registry._decoded_bytes == 0
