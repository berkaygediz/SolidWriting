# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for registered blocks in a real PDF.

No Qt. I/O: reads the bundled TTF faces and renders PDF bytes in memory."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from solidwriting.formats.export_types import ExportWarning
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.block_registry import (
    CustomBlockBox,
    CustomBlockSize,
    CustomBlockType,
    _clear_block_types,
    register_block_type,
)
from solidwriting.model.document import CustomBlock, Document, PageMargins, SectionProps

_SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
)


def custom_doc(data: object = None) -> Document:
    block = CustomBlock(
        id="c1",
        revision=0,
        custom_type="chart",
        data={"title": "Q"} if data is None else data,
    )
    return Document(section=_SECTION, blocks=(block,))


def is_pdf(data: bytes) -> bool:
    return data[:4] == b"%PDF"


def _has_code(warnings: tuple[ExportWarning, ...], code: str) -> bool:
    return any(w.code == code for w in warnings)


@pytest.fixture(autouse=True)
def _block_types() -> Iterator[None]:
    yield
    _clear_block_types()


# Custom block PDF export (vector shim)


def test_renders_a_registered_block_valid_pdf_and_larger_than_the_placeholder() -> None:
    """
    "renders a REGISTERED block - valid PDF, no 'not-rendered' warning, larger than the placeholder"
    """
    painted = False

    def paint(ctx: Any, box: CustomBlockBox, data: Any) -> None:
        nonlocal painted
        painted = True
        ctx.fill_style = "#eef2ff"
        ctx.fill_rect(0, 0, box.width, box.height)
        ctx.stroke_style = "#c7d2fe"
        ctx.stroke_rect(0.5, 0.5, box.width - 1, box.height - 1)
        ctx.font = "bold 14px Arial"
        ctx.fill_style = "#1e3a8a"
        ctx.fill_text("Quarterly", 12, 22)
        ctx.begin_path()
        ctx.arc(40, 60, 12, 0, 6.283185307179586)
        ctx.fill_style = "#2563eb"
        ctx.fill()
        ctx.fill_rect(80, 40, 30, 60)  # a "bar"

    register_block_type(
        CustomBlockType(
            type="chart",
            measure=lambda data, ctx: CustomBlockSize(height=120.0),
            paint=paint,
        )
    )
    rendered = run_pdf_export(custom_doc())
    assert painted is True  # paint() actually ran during export
    assert is_pdf(rendered.bytes)
    assert _has_code(rendered.warnings, "custom-block-not-rendered") is False

    # Compare against the same doc with the type NOT registered (placeholder only).
    _clear_block_types()
    placeholder = run_pdf_export(custom_doc())
    assert _has_code(placeholder.warnings, "custom-block-not-rendered") is True
    # The rendered block adds vector content, so its PDF is larger.
    assert len(rendered.bytes) > len(placeholder.bytes)


def test_reserves_and_warns_for_an_unregistered_custom_type() -> None:
    """
    "reserves + warns for an UNREGISTERED custom type"
    """
    result = run_pdf_export(custom_doc())
    assert is_pdf(result.bytes)
    assert _has_code(result.warnings, "custom-block-not-rendered") is True


def test_a_pdf_raster_block_reserves_and_warns_until_the_raster_path_ships() -> None:
    """
    "a pdf:'raster' block reserves + warns until the raster path ships"
    """
    register_block_type(
        CustomBlockType(
            type="chart",
            measure=lambda data, ctx: CustomBlockSize(height=100.0),
            paint=lambda ctx, box, data: None,
            pdf="raster",
        )
    )
    result = run_pdf_export(custom_doc())
    assert _has_code(result.warnings, "custom-block-not-rendered") is True


def test_a_throwing_paint_does_not_break_the_export_valid_pdf_still_produced() -> None:
    """
    "a throwing paint() doesn't break the export (valid PDF still produced)"
    """

    def paint(ctx: Any, box: CustomBlockBox, data: Any) -> None:
        raise RuntimeError("bad paint")

    register_block_type(
        CustomBlockType(
            type="chart",
            measure=lambda data, ctx: CustomBlockSize(height=100.0),
            paint=paint,
        )
    )
    result = run_pdf_export(custom_doc())
    assert is_pdf(result.bytes)
    assert _has_code(result.warnings, "custom-block-paint-failed") is True
