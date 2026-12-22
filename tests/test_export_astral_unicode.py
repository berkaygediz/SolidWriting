# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""PDF text extraction for astral Unicode code points."""

from __future__ import annotations

import pymupdf
import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

CHAR = CharStyle(
    font_family="StixTwoMath",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0.0,
    space_after_px=8.0,
    indent_first_line_px=0.0,
    indent_left_px=0.0,
)
SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
)


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


def test_astral_unicode_round_trips_through_pdf_text_layer() -> None:
    """An astral character must survive reportlab's subset encoding."""
    text = "A\U0001D400B"
    paragraph = Paragraph(
        id="p0",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )
    document = Document(section=SECTION, blocks=(paragraph,))

    result = run_export(document, "pdf")

    with pymupdf.open(stream=result.bytes, filetype="pdf") as pdf:
        extracted = "".join(page.get_text() for page in pdf)
    assert text in extracted.replace("\n", "")
