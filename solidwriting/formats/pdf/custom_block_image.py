# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bridge Qt paint images to PDF image operations."""

from __future__ import annotations

from typing import Any


def draw_custom_block_image(doc: Any, img: Any, args: tuple[float, ...], alpha: float) -> bool:
    """Draw a Qt paint image in canvas coordinates, returning false if unsupported."""
    if img is None:
        return True
    image = getattr(img, "image", None)
    if image is None:
        return False

    # Keep the PDF backend importable without importing Qt until a bitmap is used.
    from importlib import import_module

    qtcore: Any = import_module("PySide6.QtCore")
    qtgui: Any = import_module("PySide6.QtGui")
    QBuffer = qtcore.QBuffer
    QByteArray = qtcore.QByteArray
    QIODevice = qtcore.QIODevice
    QImage = qtgui.QImage

    if not isinstance(image, QImage):
        return False
    if image.isNull():
        return True
    width, height = float(image.width()), float(image.height())
    if len(args) == 0:
        dx, dy, dw, dh = 0.0, 0.0, width, height
    elif len(args) == 2:
        dx, dy = args
        dw, dh = width, height
    elif len(args) == 4:
        dx, dy, dw, dh = args
    elif len(args) == 8:
        sx, sy, sw, sh, dx, dy, dw, dh = args
        if sw <= 0 or sh <= 0 or dw <= 0 or dh <= 0:
            return False
        # Intersect the source with the bitmap; the destination shrinks in
        # proportion when the requested source extends beyond the image.
        left, top = max(0.0, sx), max(0.0, sy)
        right, bottom = min(width, sx + sw), min(height, sy + sh)
        if right <= left or bottom <= top:
            return True
        clip_x = dx + (left - sx) * dw / sw
        clip_y = dy + (top - sy) * dh / sh
        clip_w, clip_h = (right - left) * dw / sw, (bottom - top) * dh / sh
        full_x, full_y = dx - sx * dw / sw, dy - sy * dh / sh
        full_w, full_h = width * dw / sw, height * dh / sh
    else:
        return False

    if len(args) != 8 and (dw <= 0 or dh <= 0):
        return False
    data = QByteArray()
    buffer = QBuffer(data)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        return False
    try:
        # PySide requires a string here despite the bytes-only type stub.
        if not image.save(buffer, "PNG"):  # type: ignore[call-overload]
            return False
    finally:
        buffer.close()

    doc.save()
    try:
        doc.fill_opacity(alpha)
        if len(args) == 8:
            doc.rect(clip_x, clip_y, clip_w, clip_h).clip()
            doc.image(data.data(), full_x, full_y, full_w, full_h)
        else:
            doc.image(data.data(), dx, dy, dw, dh)
    finally:
        doc.restore()
    return True
