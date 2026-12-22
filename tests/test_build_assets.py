# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression checks for the packaging asset generator."""

from __future__ import annotations

from io import BytesIO

from PIL import Image, PngImagePlugin

from tools import build_assets as assets


def _png_bytes(color: tuple[int, int, int, int], *, comment: str | None = None) -> bytes:
    image = Image.new("RGBA", (4, 4), color)
    buffer = BytesIO()
    if comment is None:
        image.save(buffer, format="PNG")
    else:
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", comment)
        image.save(buffer, format="PNG", pnginfo=info)
    return buffer.getvalue()


def test_build_assets_image_comparison_ignores_metadata_bytes() -> None:
    plain = _png_bytes((16, 58, 95, 255))
    annotated = _png_bytes((16, 58, 95, 255), comment="same pixels, different bytes")
    assert plain != annotated
    assert assets._image_content_matches(plain, annotated)


def test_build_assets_image_comparison_rejects_different_pixels_or_invalid_data() -> None:
    first = _png_bytes((16, 58, 95, 255))
    different = _png_bytes((200, 10, 10, 255))
    assert not assets._image_content_matches(first, different)
    assert not assets._image_content_matches(first, b"not an image")
