# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic CSS hex gradient stop alpha regression."""

from __future__ import annotations

import pytest

from solidwriting.formats.pdf.canvas_to_pdf import PdfPaintContext
from solidwriting.formats.pdf.pdf_document import PdfDocument


def test_reportlab_gradient_eight_digit_hex_alpha_uses_css_order() -> None:
    pymupdf = pytest.importorskip("pymupdf")
    doc = PdfDocument(compress=False)
    doc.add_page(120, 120)
    ctx = PdfPaintContext(doc, lambda family, bold, italic: "Helvetica")
    ctx.fill_style = "#0000ff"
    ctx.fill_rect(0, 0, 80, 50)
    gradient = ctx.create_linear_gradient(0, 0, 80, 0)
    gradient.add_color_stop(0, "#ff000080")
    gradient.add_color_stop(1, "#ff000080")
    ctx.fill_style = gradient
    ctx.fill_rect(0, 0, 80, 50)
    page = pymupdf.open(stream=doc.end(), filetype="pdf")[0]
    red, green, blue = page.get_pixmap(alpha=False).pixel(30, 20)
    assert 120 <= red <= 135 and green == 0 and 120 <= blue <= 135
