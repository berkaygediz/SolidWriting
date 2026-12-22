# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline pictures use the same drawing paths as image blocks."""

from dataclasses import dataclass, replace

import pymupdf
import pytest
from docx_fixture import PNG_1PX
from test_engine import doc_of, para

from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import InlineImage, Run
from solidwriting.ui.record_ctx import RecordingPaintSurface
from solidwriting.ui.renderer import PaintInputs, paint_block


@dataclass
class _Image:
    complete: bool = True
    natural_width: float = 1
    natural_height: float = 1


def _document():
    paragraph = para("Before")
    style = paragraph.runs[0].style
    image = InlineImage(src="inline", width_px=40, height_px=20)
    paragraph = replace(
        paragraph,
        runs=(
            Run("Before", style),
            Run("\ufffc", replace(style, inline_image=image)),
            Run("After", style),
        ),
    )
    return doc_of(paragraph)


def test_inline_picture_paints_on_baseline() -> None:
    block = create_layout_engine().layout(_document()).pages[0].blocks[0]
    line = block.lines[0]
    frag = next(f for f in line.fragments if f.style.inline_image is not None)
    canvas = RecordingPaintSurface()
    paint_block(canvas, block, 0, PaintInputs(image_resolver=lambda _: _Image()))
    image_ops = [op for op in canvas.ops if op[:2] == ["call", "draw_image"]]
    assert len(image_ops) == 1
    assert image_ops[0][3:] == pytest.approx(
        [block.x + frag.x, block.y + line.y + line.ascent - 20, 40, 20]
    )
    assert not any(op[:2] == ["call", "fill_text"] and "\ufffc" in op[2] for op in canvas.ops)


def test_inline_picture_pdf_baseline_and_content() -> None:
    result = run_pdf_export(_document(), images={"inline": PNG_1PX})
    pdf = pymupdf.open(stream=result.bytes, filetype="pdf")
    page = pdf[0]
    images = page.get_image_info()
    assert len(images) == 1
    x0, y0, x1, y1 = images[0]["bbox"]
    assert x1 - x0 == pytest.approx(30, abs=0.02)
    assert y1 - y0 == pytest.approx(15, abs=0.02)
    spans = [
        span
        for block in page.get_text("dict")["blocks"]
        if block["type"] == 0
        for line in block["lines"]
        for span in line["spans"]
    ]
    before = next(span for span in spans if "Before" in span["text"])
    assert any("After" in span["text"] for span in spans)
    assert y1 == pytest.approx(before["origin"][1], abs=0.02)


def test_inline_picture_pdf_missing_resource() -> None:
    result = run_pdf_export(_document())
    assert any(w.code == "image-not-found" for w in result.warnings)
