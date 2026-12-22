# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""End-to-end PDF rendering tests for custom bitmap blocks."""

from collections.abc import Iterator
from typing import Any

import pymupdf
import pytest
from PySide6.QtGui import QColor, QImage

from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.block_registry import (
    CustomBlockBox,
    CustomBlockSize,
    CustomBlockType,
    _clear_block_types,
    register_block_type,
)
from solidwriting.model.document import CustomBlock, Document, ImageBlock, PageMargins, SectionProps
from solidwriting.ui.qt_canvas import QtPaintImage

_SECTION = SectionProps(
    page_width_px=200,
    page_height_px=200,
    margin_px=PageMargins(top=20, right=20, bottom=20, left=20),
)


@pytest.fixture
def clean_custom_bitmap_registry() -> Iterator[None]:
    yield
    _clear_block_types()


def test_pdf_custom_qt_bitmap_forms_and_crop(clean_custom_bitmap_registry: None) -> None:
    image = QImage(2, 1, QImage.Format.Format_ARGB32)
    image.setPixelColor(0, 0, QColor("red"))
    image.setPixelColor(1, 0, QColor("blue"))
    bitmap = QtPaintImage(image)

    def paint(ctx: Any, box: CustomBlockBox, data: Any) -> None:
        ctx.draw_image(bitmap, 0, 0, 40, 20)
        ctx.draw_image(bitmap, 1, 0, 1, 1, 50, 0, 20, 20)
        ctx.global_alpha = 0.5
        ctx.draw_image(bitmap, 80, 0, 40, 20)

    register_block_type(
        CustomBlockType(
            type="bitmap-bridge-test",
            measure=lambda data, ctx: CustomBlockSize(height=30),
            paint=paint,
        )
    )
    block = CustomBlock(id="bitmap", revision=0, custom_type="bitmap-bridge-test", data=None)
    result = run_pdf_export(Document(section=_SECTION, blocks=(block,)))
    assert not any(w.code.startswith("custom-block-") for w in result.warnings)
    with pymupdf.open(stream=result.bytes, filetype="pdf") as pdf:
        page = pdf[0]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(4 / 3, 4 / 3), alpha=False)
        red = pix.pixel(30, 42)
        blue = pix.pixel(55, 42)
        assert red[0] > 200 and red[2] < 40
        assert blue[2] > 200 and blue[0] < 40
        blue_crop = pix.pixel(75, 42)
        assert blue_crop[2] > 200 and blue_crop[0] < 40
        translucent_red = pix.pixel(105, 42)
        assert translucent_red[0] > 200 and 90 < translucent_red[1] < 180


def test_pdf_custom_qt_bitmap_natural_size_and_transparency(
    clean_custom_bitmap_registry: None,
) -> None:
    image = QImage(8, 8, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 255, 0, 128))
    bitmap = QtPaintImage(image)

    def paint(ctx: Any, box: CustomBlockBox, data: Any) -> None:
        ctx.draw_image(bitmap)
        ctx.draw_image(bitmap, 20, 0)

    register_block_type(
        CustomBlockType(
            type="bitmap-natural-test",
            measure=lambda data, ctx: CustomBlockSize(height=20),
            paint=paint,
        )
    )
    block = CustomBlock(id="bitmap", revision=0, custom_type="bitmap-natural-test", data=None)
    result = run_pdf_export(Document(section=_SECTION, blocks=(block,)))
    assert not result.warnings
    with pymupdf.open(stream=result.bytes, filetype="pdf") as pdf:
        pix = pdf[0].get_pixmap(matrix=pymupdf.Matrix(4 / 3, 4 / 3), alpha=False)
        for x in (24, 44):
            pixel = pix.pixel(x, 36)
            assert 100 < pixel[0] < 160 and pixel[1] > 240 and 100 < pixel[2] < 160
        assert pix.pixel(32, 36) == (255, 255, 255)


def test_pdf_missing_image_placeholder_is_visible() -> None:
    image = ImageBlock(
        id="missing", revision=0, src="missing", width_px=40, height_px=40, align="left"
    )
    result = run_pdf_export(Document(section=_SECTION, blocks=(image,)))
    assert any(w.code == "image-not-found" for w in result.warnings)
    with pymupdf.open(stream=result.bytes, filetype="pdf") as pdf:
        page = pdf[0]
        drawings = page.get_drawings()
        placeholder = next(
            d
            for d in drawings
            if d["fill"] is not None and all(channel < 0.99 for channel in d["fill"])
        )
        rect = placeholder["rect"]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(4 / 3, 4 / 3), alpha=False)
        pixel = pix.pixel(int((rect.x0 + rect.x1) * 2 / 3), int((rect.y0 + rect.y1) * 2 / 3))
        assert all(
            abs(actual - expected) <= 1
            for actual, expected in zip(pixel, (241, 243, 244), strict=True)
        )
