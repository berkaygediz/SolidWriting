# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic PDF shading fixtures for the ReportLab drawing adapter."""

from __future__ import annotations

import pytest

from solidwriting.formats.pdf.canvas_to_pdf import PdfPaintContext
from solidwriting.formats.pdf.pdf_document import PdfDocument


def _context() -> tuple[PdfDocument, PdfPaintContext]:
    doc = PdfDocument(compress=False)
    doc.add_page(120, 120)
    return doc, PdfPaintContext(doc, lambda family, bold, italic: "Helvetica")


def test_reportlab_drawing_linear_gradient_clips_and_preserves_stops() -> None:
    doc, ctx = _context()
    gradient = ctx.create_linear_gradient(10, 10, 90, 10)
    gradient.add_color_stop(0, "#ff0000")
    gradient.add_color_stop(0.5, "#00ff00")
    gradient.add_color_stop(1, "#0000ff")
    ctx.fill_style = gradient
    ctx.fill_rect(10, 10, 80, 40)
    pdf = doc.end()
    assert b"/ShadingType 2" in pdf
    assert b"/Bounds [ .5 ]" in pdf
    assert b"10 10 80 40 re" in pdf
    assert b"W*" in pdf or b"W\n" in pdf
    assert b" sh" in pdf


def test_reportlab_drawing_radial_gradient_preserves_two_circles() -> None:
    doc, ctx = _context()
    gradient = ctx.create_radial_gradient(30, 40, 5, 60, 70, 35)
    gradient.add_color_stop(0, "#ffffff")
    gradient.add_color_stop(1, "#000000")
    ctx.fill_style = gradient
    ctx.fill_rect(0, 0, 100, 100)
    pdf = doc.end()
    assert b"/ShadingType 3" in pdf
    assert b"/Coords [ 30 40 5 60 70 35 ]" in pdf


def test_reportlab_drawing_single_stop_gradient_remains_solid() -> None:
    doc, ctx = _context()
    gradient = ctx.create_linear_gradient(0, 0, 100, 0)
    gradient.add_color_stop(0.5, "#ff0000")
    ctx.fill_style = gradient
    ctx.fill_rect(0, 0, 100, 100)
    pdf = doc.end()
    assert b"/ShadingType" not in pdf
    assert b"1 0 0 rg" in pdf


def test_reportlab_drawing_linear_gradient_pixels_and_clip() -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc, ctx = _context()
    gradient = ctx.create_linear_gradient(10, 0, 70, 0)
    gradient.add_color_stop(0, "#ff0000")
    gradient.add_color_stop(1, "#0000ff")
    ctx.fill_style = gradient
    ctx.fill_rect(10, 10, 60, 30)
    pdf = pymupdf.open(stream=doc.end(), filetype="pdf")
    pix = pdf[0].get_pixmap(alpha=False)
    left = pix.pixel(15, 20)
    right = pix.pixel(60, 20)
    outside = pix.pixel(80, 20)
    assert left[0] > left[2]
    assert right[2] > right[0]
    assert outside == (255, 255, 255)
