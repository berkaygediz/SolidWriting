# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic rectangle path and gradient-stop regression tests."""

from __future__ import annotations

import logging

import pytest

from solidwriting.formats.pdf.canvas_to_pdf import PdfPaintContext
from solidwriting.formats.pdf.pdf_document import PdfDocument


def _context() -> tuple[PdfDocument, PdfPaintContext]:
    doc = PdfDocument(compress=False)
    doc.add_page(120, 120)
    return doc, PdfPaintContext(doc, lambda family, bold, italic: "Helvetica")


def test_reportlab_rect_then_arc_to_uses_normalized_start() -> None:
    doc, ctx = _context()
    ctx.rect(10, 10, -10, -10)
    ctx.arc_to(10, 0, 10, 10, 4)
    assert ctx._path[0] == ("R", (0, 0, 10, 10))
    assert ctx._path[1][0] == "L"
    assert ctx._path[1][1] == pytest.approx((6, 0))
    assert ctx._path[-1][1][-2:] == pytest.approx((10, 4))
    ctx.stroke()
    assert b"0 0 10 10 re" in doc.end()


def test_reportlab_round_rect_then_arc_to_uses_rounded_start() -> None:
    doc, ctx = _context()
    ctx.round_rect(0, 0, 20, 20, 3)
    ctx.arc_to(13, 0, 13, 10, 4)
    assert ctx._path[1][0] == "L"
    assert ctx._path[1][1] == pytest.approx((9, 0))
    assert ctx._path[-1][1][-2:] == pytest.approx((13, 4))
    ctx.stroke()
    assert b" c" in doc.end()


def test_reportlab_rect_and_round_rect_leave_current_subpath() -> None:
    _, ctx = _context()
    ctx.rect(0, 0, 20, 20)
    ctx.line_to(30, 0)
    assert ctx._path[-1] == ("L", (30, 0))
    ctx.round_rect(0, 0, 20, 20, 3)
    ctx.close_path()
    ctx.arc_to(13, 0, 13, 10, 4)
    assert ctx._path[-3][1] == pytest.approx((9, 0))
    assert ctx._path[-1][1][-2:] == pytest.approx((13, 4))


def test_reportlab_gradient_duplicate_stops_preserve_hard_transition() -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc, ctx = _context()
    gradient = ctx.create_linear_gradient(0, 0, 80, 0)
    for offset, color in ((0, "#ff0000"), (0.5, "#ff0000"),
                          (0.5, "#0000ff"), (1, "#0000ff")):
        gradient.add_color_stop(offset, color)
    ctx.fill_style = gradient
    ctx.fill_rect(0, 0, 80, 50)
    data = doc.end()
    assert b"/Bounds [ .5 ]" in data
    page = pymupdf.open(stream=data, filetype="pdf")[0]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(4 / 3, 4 / 3), alpha=False)
    assert pix.pixel(45, 20)[0] > 240 and pix.pixel(45, 20)[2] < 15
    assert pix.pixel(65, 20)[2] > 240 and pix.pixel(65, 20)[0] < 15


def test_reportlab_radial_gradient_duplicate_stops_preserve_hard_transition() -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc, ctx = _context()
    gradient = ctx.create_radial_gradient(30, 30, 0, 30, 30, 20)
    for offset, color in ((0, "#ff0000"), (0.5, "#ff0000"),
                          (0.5, "#0000ff"), (1, "#0000ff")):
        gradient.add_color_stop(offset, color)
    ctx.fill_style = gradient
    ctx.fill_rect(0, 0, 60, 60)
    data = doc.end()
    assert b"/ShadingType 3" in data
    assert b"/Bounds [ .5 ]" in data
    page = pymupdf.open(stream=data, filetype="pdf")[0]
    pix = page.get_pixmap(alpha=False)
    assert pix.pixel(33, 30)[0] > 240 and pix.pixel(33, 30)[2] < 15
    assert pix.pixel(45, 30)[2] > 240 and pix.pixel(45, 30)[0] < 15


def test_reportlab_gradient_uniform_alpha_composes_with_global_alpha() -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc, ctx = _context()
    ctx.fill_style = "#0000ff"
    ctx.fill_rect(0, 0, 80, 50)
    gradient = ctx.create_linear_gradient(0, 0, 80, 0)
    gradient.add_color_stop(0, "rgba(255,0,0,0.5)")
    gradient.add_color_stop(1, "rgba(255,0,0,0.5)")
    ctx.global_alpha = 0.5
    ctx.fill_style = gradient
    ctx.fill_rect(0, 0, 80, 50)
    page = pymupdf.open(stream=doc.end(), filetype="pdf")[0]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(4 / 3, 4 / 3), alpha=False)
    red, green, blue = pix.pixel(30, 20)
    assert 55 <= red <= 70 and green == 0 and 185 <= blue <= 200


def test_reportlab_gradient_single_stop_alpha_composes_with_global_alpha() -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc, ctx = _context()
    ctx.fill_style = "#0000ff"
    ctx.fill_rect(0, 0, 80, 50)
    gradient = ctx.create_linear_gradient(0, 0, 80, 0)
    gradient.add_color_stop(0.5, "rgba(255,0,0,0.5)")
    ctx.global_alpha = 0.5
    ctx.fill_style = gradient
    ctx.fill_rect(0, 0, 80, 50)
    page = pymupdf.open(stream=doc.end(), filetype="pdf")[0]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(4 / 3, 4 / 3), alpha=False)
    red, green, blue = pix.pixel(30, 20)
    assert 55 <= red <= 70 and green == 0 and 185 <= blue <= 200


def test_reportlab_gradient_varying_alpha_emits_warning(caplog: pytest.LogCaptureFixture) -> None:
    doc, ctx = _context()
    gradient = ctx.create_linear_gradient(0, 0, 80, 0)
    gradient.add_color_stop(0, "rgba(255,0,0,0)")
    gradient.add_color_stop(1, "rgba(255,0,0,1)")
    ctx.fill_style = gradient
    with caplog.at_level(logging.WARNING):
        ctx.fill_rect(0, 0, 80, 50)
    assert "varying stop opacity" in caplog.text
    assert b"/ShadingType 2" in doc.end()
