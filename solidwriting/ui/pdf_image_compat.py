# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Prepare editor image bytes for the PDF backend."""

from __future__ import annotations

from collections.abc import Mapping
from math import ceil, isfinite, sqrt

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from solidwriting.model.document import Block, Document, ImageBlock, Paragraph, ShapeBlock
from solidwriting.model.query import BlockContext, walk

_PDF_RASTER_SCALE = 3.0
_MAX_RASTER_SIDE = 4096
_MAX_RASTER_PIXELS = 16_777_216


def pdf_compatible_images(
    doc: Document, images: Mapping[str, bytes]
) -> dict[str, bytes]:
    """Rasterize referenced SVGs for the editor's raster-only PDF image path.

    The returned mapping is a copy; the registered/source bytes remain untouched
    for on-screen painting and DOCX/ODT export. SVGs are rasterized at up to 3×
    their largest displayed size (bounded to 4096 px per side and 16 MP).
    """
    sources = _referenced_image_sizes(doc)
    prepared = dict(images)
    for src, (width, height) in sources.items():
        data = images.get(src)
        if data is None:
            continue
        png = _svg_to_png(data, width, height)
        if png is not None:
            prepared[src] = png
    return prepared


def _referenced_image_sizes(doc: Document) -> dict[str, tuple[float, float]]:
    sizes: dict[str, tuple[float, float]] = {}

    def remember(src: str | None, width: float, height: float) -> None:
        if (
            not src
            or not isfinite(width)
            or not isfinite(height)
            or width <= 0
            or height <= 0
        ):
            return
        previous = sizes.get(src)
        if previous is None:
            sizes[src] = (width, height)
        else:
            sizes[src] = (max(previous[0], width), max(previous[1], height))

    def paragraph_images(paragraph: Paragraph) -> None:
        for run in paragraph.runs:
            image = run.style.inline_image
            if image is not None:
                remember(image.src, image.width_px, image.height_px)

    def shape_images(shape: ShapeBlock) -> None:
        if shape.fill_image_src is not None:
            remember(shape.fill_image_src, shape.width_px, shape.height_px)
        if shape.text is not None:
            for paragraph in shape.text.blocks:
                paragraph_images(paragraph)
        if shape.group is not None:
            for child in shape.group.children:
                shape_images(child.shape)

    def visit(block: Block, _context: BlockContext) -> None:
        if isinstance(block, ImageBlock):
            width = block.width_px
            height = block.height_px
            if block.crop is not None:
                width /= max(0.0001, 1 - block.crop.left - block.crop.right)
                height /= max(0.0001, 1 - block.crop.top - block.crop.bottom)
            remember(block.src, width, height)
        elif isinstance(block, Paragraph):
            paragraph_images(block)
        elif isinstance(block, ShapeBlock):
            shape_images(block)

    walk(doc, visit)
    return sizes


def _svg_to_png(data: bytes, display_width: float, display_height: float) -> bytes | None:
    """Return a bounded, transparent PNG for a valid SVG; otherwise ``None``."""
    try:
        renderer = QSvgRenderer(QByteArray(data))
        if not renderer.isValid():
            return None

        intrinsic = renderer.defaultSize()
        width = float(intrinsic.width())
        height = float(intrinsic.height())
        if width <= 0 or height <= 0:
            view_box = renderer.viewBoxF()
            width = float(view_box.width())
            height = float(view_box.height())
        if (
            width <= 0
            or height <= 0
            or not isfinite(width)
            or not isfinite(height)
        ):
            return None

        scale = _PDF_RASTER_SCALE * max(display_width / width, display_height / height)
        scale = min(
            scale,
            _MAX_RASTER_SIDE / max(width, height),
            sqrt(_MAX_RASTER_PIXELS / (width * height)),
        )
        raster_width = max(1, ceil(width * scale))
        raster_height = max(1, ceil(height * scale))
        image = QImage(
            raster_width,
            raster_height,
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        if not painter.isActive():
            return None
        try:
            renderer.render(painter, QRectF(0, 0, raster_width, raster_height))
        finally:
            painter.end()

        buffer = QBuffer()
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
            return None
        try:
            if not image.save(buffer, "PNG"):  # type: ignore[call-overload]
                return None
            return bytes(buffer.data().data())
        finally:
            buffer.close()
    except Exception:  # noqa: BLE001 - invalid SVGs retain the existing warning path
        return None
