# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic outlined-text fixtures for the PaintSurface-to-PDF renderer contract.

These tests drive ``render_custom_block_pdf`` - the custom-block text-drawing
path - rather than the shim methods in isolation, so an integration-level
change that swallows the stroke render mode is caught here.
"""

from __future__ import annotations

from typing import Any

from solidwriting.formats.pdf.canvas_to_pdf import render_custom_block_pdf
from solidwriting.formats.pdf.pdf_document import PdfDocument
from solidwriting.layout.block_registry import CustomBlockBox, CustomBlockSize, CustomBlockType

_BOX = CustomBlockBox(width=100.0, height=100.0)


def _is_pdf_stroke_mode_probe(paint: Any) -> bytes:
    doc = PdfDocument(compress=False)
    doc.add_page(120, 120)
    btype = CustomBlockType(
        type="stroke-text-probe",
        measure=lambda _data, _ctx: CustomBlockSize(height=100.0),
        paint=paint,
    )
    ok = render_custom_block_pdf(
        doc,
        10,
        10,
        _BOX,
        btype,
        {},
        lambda _family, _bold, _italic: "Helvetica",
        lambda _code, _detail: None,
    )
    assert ok is True
    return doc.end()


def test_pdf_stroke_text_through_render_custom_block_emits_stroke_render_mode() -> None:
    def paint(ctx: Any, _box: Any, _data: Any) -> None:
        ctx.font = "20px Helvetica"
        ctx.stroke_style = "#ff0000"
        ctx.stroke_text("Hg", 5, 40)

    pdf = _is_pdf_stroke_mode_probe(paint)
    assert b"1 Tr" in pdf  # the glyph outlines are stroked, not filled
    assert b"1 0 0 RG" in pdf  # the stroke colour reaches the glyph run
    assert b"(Hg) Tj" in pdf
    assert b"0 0 1 rg" not in pdf  # no fill colour is emitted for the glyph run


def test_pdf_fill_text_through_render_custom_block_stays_fill_render_mode() -> None:
    def paint(ctx: Any, _box: Any, _data: Any) -> None:
        ctx.font = "20px Helvetica"
        ctx.fill_style = "#0000ff"
        ctx.fill_text("Hg", 5, 40)

    pdf = _is_pdf_stroke_mode_probe(paint)
    assert b"0 0 1 rg" in pdf
    assert b"(Hg) Tj" in pdf
    assert b"1 Tr" not in pdf  # the fill path never flips to the stroke render mode


def test_pdf_stroke_text_through_render_custom_block_applies_line_width() -> None:
    def paint(ctx: Any, _box: Any, _data: Any) -> None:
        ctx.font = "20px Helvetica"
        ctx.stroke_style = "#ff0000"
        ctx.line_width = 3
        ctx.stroke_text("Hg", 5, 40)

    pdf = _is_pdf_stroke_mode_probe(paint)
    assert b"3 w" in pdf
    assert b"1 Tr" in pdf
    assert b"(Hg) Tj" in pdf
