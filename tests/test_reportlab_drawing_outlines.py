# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic arc and outlined-text fixtures for the ReportLab adapter."""

from __future__ import annotations

import math

import pytest

from solidwriting.formats.pdf.canvas_to_pdf import PdfPaintContext
from solidwriting.formats.pdf.pdf_document import PdfDocument


def _context() -> tuple[PdfDocument, PdfPaintContext]:
    doc = PdfDocument(compress=False)
    doc.add_page(120, 120)
    return doc, PdfPaintContext(doc, lambda family, bold, italic: "Helvetica")


def test_reportlab_arc_to_quarter_circle_has_tangent_endpoints() -> None:
    doc, ctx = _context()
    ctx.move_to(0, 0)
    ctx.arc_to(10, 0, 10, 10, 4)
    path = ctx._path
    assert path[1][0] == "L"
    assert path[1][1] == pytest.approx((6, 0))
    assert all(segment[0] == "C" for segment in path[2:])
    assert path[-1][1][-2:] == pytest.approx((10, 4))
    ctx.stroke()
    assert b" c" in doc.end()


def test_reportlab_arc_to_empty_and_degenerate_paths() -> None:
    _, ctx = _context()
    ctx.arc_to(10, 20, 30, 40, 5)
    assert ctx._path == [("M", (10, 20))]
    ctx.arc_to(20, 20, 30, 20, 0)
    assert ctx._path[-1] == ("L", (20, 20))
    ctx.arc_to(30, 20, 40, 20, 5)
    assert ctx._path[-1] == ("L", (30, 20))
    before = list(ctx._path)
    ctx.arc_to(40, 20, 40, 30, -1)
    ctx.arc_to(40, 20, 40, 30, math.inf)
    assert ctx._path == before


def test_reportlab_arc_to_after_close_uses_subpath_start() -> None:
    _, ctx = _context()
    ctx.move_to(0, 0)
    ctx.line_to(0, 10)
    ctx.close_path()
    ctx.arc_to(10, 0, 10, 10, 4)
    assert ctx._path[3][1] == pytest.approx((6, 0))
    assert ctx._path[-1][1][-2:] == pytest.approx((10, 4))


def test_reportlab_arc_to_reverse_turn_and_quadratic_endpoint() -> None:
    _, ctx = _context()
    ctx.move_to(-5, 5)
    ctx.quadratic_curve_to(-2, 0, 0, 0)
    ctx.arc_to(10, 0, 10, -10, 4)
    assert ctx._path[2][1] == pytest.approx((6, 0))
    assert ctx._path[-1][1][-2:] == pytest.approx((10, -4))
    assert all(segment[0] == "C" for segment in ctx._path[3:])


def test_reportlab_stroke_text_emits_stroke_mode_and_style() -> None:
    doc, ctx = _context()
    ctx.font = "40px Helvetica"
    ctx.stroke_style = "#ff0000"
    ctx.line_width = 2
    ctx.text_align = "center"
    ctx.stroke_text("O", 50, 60)
    pdf = doc.end()
    assert b"1 Tr" in pdf
    assert b"1 0 0 RG" in pdf
    assert b"2 w" in pdf
    assert b"(O) Tj" in pdf


def test_reportlab_stroke_text_raster_has_unfilled_interior() -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc, ctx = _context()
    ctx.font = "60px Helvetica"
    ctx.line_width = 1
    ctx.stroke_text("H", 10, 70)
    ctx.fill_text("H", 60, 70)
    page = pymupdf.open(stream=doc.end(), filetype="pdf")[0]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(4 / 3, 4 / 3), alpha=False)
    outline = sum(pix.pixel(x, y)[0] < 128 for y in range(25, 72) for x in range(10, 55))
    filled = sum(pix.pixel(x, y)[0] < 128 for y in range(25, 72) for x in range(60, 105))
    assert 0 < outline < filled
