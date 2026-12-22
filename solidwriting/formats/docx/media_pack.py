# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Collect embedded image bytes into ``word/media`` package parts."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

__all__ = ["MediaManager"]


@dataclass(frozen=True, slots=True)
class _MediaEntry:

    path: str  # e.g. "media/image1.png"
    bytes: bytes
    ext: str


def _sniff(data: bytes) -> tuple[str, str]:
    """
    Identify supported raster formats by signature, falling back to PNG.
    """
    if (
        len(data) >= 4
        and data[0] == 0x89
        and data[1] == 0x50
        and data[2] == 0x4E
        and data[3] == 0x47
    ):
        return "png", "image/png"
    if len(data) >= 2 and data[0] == 0xFF and data[1] == 0xD8:
        return "jpeg", "image/jpeg"
    if len(data) >= 3 and data[0] == 0x47 and data[1] == 0x49 and data[2] == 0x46:
        return "gif", "image/gif"
    if data.startswith(b"BM"):
        return "bmp", "image/bmp"
    if data.startswith((b"II\x2a\x00", b"MM\x00\x2a")):
        return "tiff", "image/tiff"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    # SVG: a legal OOXML media part type (Word 2016+). Signatures are an <svg>
    # root or an <?xml prolog containing it, both after any leading whitespace.
    probe = data[:1024].lstrip()
    if probe.startswith(b"<svg") or (probe.startswith(b"<?xml") and b"<svg" in probe):
        return "svg", "image/svg+xml"
    return "png", "image/png"  # best-effort default


class MediaManager:

    def __init__(self, images: Mapping[str, bytes]) -> None:
        self._images = images
        self._by_src: dict[tuple[str, bool], _MediaEntry] = {}
        self._exts: dict[str, str] = {}  # ext -> contentType
        self._n = 0

    def resolve(self, src: str, *, svg: bool = False) -> str | None:
        key = (src, svg)
        hit = self._by_src.get(key)
        if hit is not None:
            return hit.path
        data = self._images.get(src)
        if data is None:
            return None  
        ext, content_type = ("svg", "image/svg+xml") if svg else _sniff(data)
        self._n += 1
        path = f"media/image{self._n}.{ext}"
        self._by_src[key] = _MediaEntry(path=path, bytes=data, ext=ext)
        self._exts[ext] = content_type
        return path

    def parts(self) -> list[tuple[str, bytes]]:
        """Return media parts as ``(path, bytes)`` pairs."""
        return [(e.path, e.bytes) for e in self._by_src.values()]

    def extensions(self) -> list[tuple[str, str]]:
        """Return ``(extension, content type)`` pairs for ``[Content_Types].xml``."""
        return list(self._exts.items())
