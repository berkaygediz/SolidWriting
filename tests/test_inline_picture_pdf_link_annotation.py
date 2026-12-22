# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""PDF links cover the image rather than its text line."""

from dataclasses import replace

import pymupdf
import pytest
from docx_fixture import PNG_1PX
from test_engine import doc_of, para

from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.model.document import InlineImage, Run


def test_inline_picture_pdf_link_annotation() -> None:
    paragraph = para("Before")
    style = paragraph.runs[0].style
    image = InlineImage(src="inline", width_px=40, height_px=20)
    paragraph = replace(
        paragraph,
        runs=(
            Run("Before", style),
            Run("\ufffc", replace(style, inline_image=image, link="https://example.com/image")),
            Run("After", style),
        ),
    )
    result = run_pdf_export(doc_of(paragraph), images={"inline": PNG_1PX})
    pdf = pymupdf.open(stream=result.bytes, filetype="pdf")
    page = pdf[0]
    links = page.get_links()
    images = page.get_image_info()
    assert len(links) == len(images) == 1
    assert links[0]["uri"] == "https://example.com/image"
    assert tuple(links[0]["from"]) == pytest.approx(images[0]["bbox"], abs=0.02)
