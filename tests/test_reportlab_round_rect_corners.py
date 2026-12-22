# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic per-corner rounded rectangle PDF regressions."""

from __future__ import annotations

import pytest

from solidwriting.formats.pdf.canvas_to_pdf import PdfPaintContext
from solidwriting.formats.pdf.pdf_document import PdfDocument


def _context() -> tuple[PdfDocument, PdfPaintContext]:
    doc = PdfDocument(compress=False)
    doc.add_page(120, 120)
    return doc, PdfPaintContext(doc, lambda family, bold, italic: "Helvetica")


def test_reportlab_round_rect_four_corner_geometry() -> None:
    _, ctx = _context()
    ctx.round_rect(0, 0, 100, 60, [10, 20, 5, 0])
    assert ctx._path[0][1] == pytest.approx((0, 0, 100, 60, 10, 10, 20, 20, 5, 5, 0, 0))
    ctx.arc_to(20, 0, 20, 10, 3)
    assert ctx._path[1][1] == pytest.approx((17, 0))
    assert ctx._path[-1][1][-2:] == pytest.approx((20, 3))


def test_reportlab_round_rect_shorthand_and_radius_shrink() -> None:
    _, ctx = _context()
    ctx.round_rect(0, 0, 20, 10, [12, 8])
    assert ctx._path[0][1] == pytest.approx((0, 0, 20, 10, 6, 6, 4, 4, 6, 6, 4, 4))
    ctx.begin_path()
    ctx.round_rect(0, 0, 100, 100, [1, 2, 3])
    assert ctx._path[0][1][4:] == (1, 1, 2, 2, 3, 3, 2, 2)


def test_reportlab_round_rect_elliptical_corners_and_arc_start() -> None:
    doc, ctx = _context()
    ctx.round_rect(0, 0, 50, 40, [(8, 4), (2, 6), (0, 0), (3, 5)])
    assert ctx._path[0][1][4:] == (8, 4, 2, 6, 0, 0, 3, 5)
    ctx.arc_to(18, 0, 18, 10, 3)
    assert ctx._path[1][1] == pytest.approx((15, 0))
    ctx.stroke()
    assert b" c" in doc.end()


def test_reportlab_round_rect_per_corner_matches_qt_pixels() -> None:
    pymupdf = pytest.importorskip("pymupdf")
    from PySide6.QtGui import QColor, QImage

    from solidwriting.ui.qt_canvas import QPainterPaintSurface

    image = QImage(90, 90, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    qt = QPainterPaintSurface(image)
    qt.round_rect(10, 10, 60, 60, [20, 0, 15, 0])
    qt.fill()
    qt.end()
    doc, ctx = _context()
    ctx.round_rect(10, 10, 60, 60, [20, 0, 15, 0])
    ctx.fill()
    page = pymupdf.open(stream=doc.end(), filetype="pdf")[0]
    pix = page.get_pixmap(alpha=False)
    samples = ((11, 11), (68, 11), (68, 68), (11, 68),
               (20, 20), (60, 20), (60, 60), (20, 60), (40, 40))
    qt_ink = [image.pixelColor(x, y).red() < 128 for x, y in samples]
    pdf_ink = [pix.pixel(x, y)[0] < 128 for x, y in samples]
    assert qt_ink == [False, True, False, True, True, True, True, True, True]
    assert pdf_ink == qt_ink
