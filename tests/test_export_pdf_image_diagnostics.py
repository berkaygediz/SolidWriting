# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic regression tests for PDF image diagnostics."""

from collections.abc import Iterator
from typing import Any

import pytest

from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.block_registry import (
    CustomBlockBox,
    CustomBlockSize,
    CustomBlockType,
    _clear_block_types,
    register_block_type,
)
from solidwriting.model.document import CustomBlock, Document, ImageBlock, PageMargins, SectionProps

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


@pytest.fixture
def block_registry_cleanup() -> Iterator[None]:
    yield
    _clear_block_types()


def test_pdf_missing_image_warns_and_renders_placeholder() -> None:
    image = ImageBlock(
        id="missing", revision=0, src="missing-image", width_px=40, height_px=40, align="left"
    )
    result = run_pdf_export(Document(section=_SECTION, blocks=(image,)))
    warning = next(w for w in result.warnings if w.code == "image-not-found")
    assert warning.detail == "missing-image"
    assert result.bytes.startswith(b"%PDF")
    assert b"/Subtype /Image" not in result.bytes


def test_pdf_custom_block_bitmap_warns_when_not_rendered(
    block_registry_cleanup: None,
) -> None:
    painted_after_image = False

    def paint(ctx: Any, box: CustomBlockBox, data: Any) -> None:
        nonlocal painted_after_image
        ctx.draw_image(object(), 0, 0, 10, 10)
        ctx.fill_rect(0, 0, 10, 10)
        painted_after_image = True

    register_block_type(
        CustomBlockType(
            type="bitmap-test",
            measure=lambda data, ctx: CustomBlockSize(height=20),
            paint=paint,
        )
    )
    block = CustomBlock(id="custom", revision=0, custom_type="bitmap-test", data=None)
    result = run_pdf_export(Document(section=_SECTION, blocks=(block,)))
    warning = next(w for w in result.warnings if w.code == "custom-block-image-not-rendered")
    assert warning.detail == "bitmap-test"
    assert painted_after_image
    assert result.bytes.startswith(b"%PDF")
