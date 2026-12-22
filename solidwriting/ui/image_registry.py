# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Session image registry - the shell's ``src`` → bytes map behind the paint seam."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable
from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.ui.qt_canvas import QtPaintImage

__all__ = [
    "MEDIA_SRC_PREFIX",
    "clear_images",
    "image_bytes",
    "media_src",
    "prune_images",
    "register_image",
    "register_image_bytes",
    "registered_images",
    "resolve_image",
    "resolve_image_scaled",
]

#: The ``src`` scheme used for content-addressed images.
MEDIA_SRC_PREFIX: Final = "sw-media:"

#: src → bytes, the session store.
_records: dict[str, bytes] = {}
#: Maximum decoded QImage storage retained by the registry.
_DECODED_CACHE_MAX_BYTES: Final = 128 * 1024 * 1024
#: Bound zero-byte and invalid-image entries as well as decoded images.
_DECODED_CACHE_MAX_ENTRIES: Final = 256
#: Least-recently-used src → (decode, QImage bytes); None means invalid image.
_decoded: OrderedDict[str, tuple[QtPaintImage | None, int]] = OrderedDict()
_decoded_bytes = 0
#: Bounded LRU downscaled cache for thumbnails / print-preview sheets (src, w, h).
_SCALED_CACHE_MAX_BYTES: Final = 64 * 1024 * 1024
_SCALED_CACHE_MAX_ENTRIES: Final = 256
_scaled_decoded: OrderedDict[tuple[str, int, int], tuple[QtPaintImage, int]] = OrderedDict()
_scaled_bytes = 0


def media_src(media_id: str) -> str:
    return f"{MEDIA_SRC_PREFIX}{media_id}"


def register_image(src: str, data: bytes) -> None:
    """Idempotent: re-registering a src replaces its bytes and drops the cached
    decode so the next paint sees the new bytes."""
    _records[src] = data
    _forget_decoded(src)


def register_image_bytes(data: bytes) -> str:
    """Hash ``data``, then build and register its content-addressed source.

    Identical bytes dedupe to one entry.
    """
    src = media_src(media_id_for_bytes(data))
    register_image(src, data)
    return src


def image_bytes(src: str) -> bytes | None:
    return _records.get(src)


def resolve_image(src: str) -> QtPaintImage | None:
    """The paint layer's ``image_resolver``: decode a REGISTERED src only.

    ``None`` for an unregistered src - the same answer the ``image_resolver =
    None`` default gives, so the placeholder path is taken either way.
    """
    if src in _decoded:
        cached_image, _size_bytes = _decoded[src]
        _decoded.move_to_end(src)
        return cached_image
    data = _records.get(src)
    image: QtPaintImage | None = None
    if data is not None:
        qimage = QImage.fromData(data)
        image = None if qimage.isNull() else QtPaintImage(qimage)
    _remember_decoded(src, image)
    return image


def resolve_image_scaled(
    src: str, max_width: int, max_height: int
) -> QtPaintImage | None:
    """Return a cached downscaled ``QtPaintImage`` fitting within ``(max_width, max_height)``."""
    mw = max(1, int(max_width))
    mh = max(1, int(max_height))
    key = (src, mw, mh)
    cached = _scaled_decoded.get(key)
    if cached is not None:
        _scaled_decoded.move_to_end(key)
        return cached[0]
    base = resolve_image(src)
    if base is None:
        return None
    if base.image.width() <= mw and base.image.height() <= mh:
        return base
    scaled_qimg = base.image.scaled(
        mw,
        mh,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    if scaled_qimg.isNull():
        return base
    wrapped = QtPaintImage(scaled_qimg)
    _remember_scaled(key, wrapped)
    return wrapped


def _forget_decoded(src: str) -> None:
    """Remove one cached decode (and its scaled variants) and keep byte totals exact."""
    global _decoded_bytes, _scaled_bytes

    entry = _decoded.pop(src, None)
    if entry is not None:
        _decoded_bytes -= entry[1]
    for key in [k for k in _scaled_decoded if k[0] == src]:
        evicted = _scaled_decoded.pop(key, None)
        if evicted is not None:
            _scaled_bytes -= evicted[1]


def _remember_scaled(key: tuple[str, int, int], image: QtPaintImage) -> None:
    """Cache a downscaled decode with LRU eviction bounded by byte & entry limits."""
    global _scaled_bytes

    size_bytes = image.image.sizeInBytes()
    if _SCALED_CACHE_MAX_ENTRIES <= 0 or size_bytes > _SCALED_CACHE_MAX_BYTES:
        return
    while _scaled_decoded and (
        len(_scaled_decoded) >= _SCALED_CACHE_MAX_ENTRIES
        or _scaled_bytes + size_bytes > _SCALED_CACHE_MAX_BYTES
    ):
        _, (_, evicted_bytes) = _scaled_decoded.popitem(last=False)
        _scaled_bytes -= evicted_bytes
    _scaled_decoded[key] = (image, size_bytes)
    _scaled_bytes += size_bytes


def _remember_decoded(src: str, image: QtPaintImage | None) -> None:
    """Cache a decode when it fits, evicting least-recently-used entries."""
    global _decoded_bytes

    size_bytes = image.image.sizeInBytes() if image is not None else 0
    if (
        _DECODED_CACHE_MAX_ENTRIES <= 0
        or size_bytes > _DECODED_CACHE_MAX_BYTES
    ):
        return

    while _decoded and (
        len(_decoded) >= _DECODED_CACHE_MAX_ENTRIES
        or _decoded_bytes + size_bytes > _DECODED_CACHE_MAX_BYTES
    ):
        _, (_, evicted_bytes) = _decoded.popitem(last=False)
        _decoded_bytes -= evicted_bytes

    _decoded[src] = (image, size_bytes)
    _decoded_bytes += size_bytes


def registered_images() -> dict[str, bytes]:
    """A copy of the store, keyed the way ``run_export(images=…)`` wants."""
    return dict(_records)


def prune_images(keep_srcs: Iterable[str]) -> int:
    """Drop registered media and decodes not referenced by the current document.

    Keeps only the current document's sources so unused image bytes and
    decoded QImages leave the process-wide registry. Returns the number of
    records removed.
    """
    keep = {src for src in keep_srcs if isinstance(src, str)}
    removed = [src for src in _records if src not in keep]
    for src in removed:
        del _records[src]
        _forget_decoded(src)
    for src in [src for src in _decoded if src not in keep]:
        _forget_decoded(src)
    return len(removed)


def clear_images() -> None:
    """Drop every record + cached decode."""
    global _decoded_bytes, _scaled_bytes

    _records.clear()
    _decoded.clear()
    _decoded_bytes = 0
    _scaled_decoded.clear()
    _scaled_bytes = 0
