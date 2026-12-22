# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the export measure host.

No Qt, no I/O beyond the bundled TTF reads and the in-memory PDF bytes."""

from __future__ import annotations

import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.pdf.font_resolver import resolve_font
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.formats.pdf.pdf_document import PdfDocument
from solidwriting.layout.clones import char_style_to_font
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import CharStyle
from solidwriting.model.sample_doc import sample_doc


def _host_width(text: str, font: str) -> float:
    """Host width."""
    ctx = PdfMeasureContext()
    ctx.font = font
    return ctx.measure_text(text).width




@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


def test_lays_out_the_sample_document_headless() -> None:
    """Lay out the sample document without a widget stack."""
    tree = create_layout_engine().layout(sample_doc())
    assert len(tree.pages) > 0
    # Every page carries placed, positioned content.
    placed = [block for page in tree.pages for block in page.blocks]
    assert len(placed) > 0
    assert any(line.fragments for block in placed for line in block.lines)


def test_agrees_with_pdf_width_of_string_for_the_same_font_and_size() -> None:
    """
    "agrees with the PDF width for the same font and size"
    """
    pdf = PdfDocument()
    cases = (
        ("Calibri", False, False, 16, "The quick brown fox"),
        ("Times New Roman", True, False, 24, "Heading Sample"),
        ("Arial", False, True, 11, "italic body text 12345"),
    )
    for family, bold, italic, size, text in cases:
        resolved = resolve_font(family, bold, italic)
        pdf.register_font(resolved.file, resolved.bytes)
        pdf_width = pdf.font(resolved.file).font_size(size).width_of_string(text)

        font = char_style_to_font(
            CharStyle(
                font_family=f"{family}, serif",
                font_size_px=size,
                bold=bold,
                italic=italic,
                underline=False,
                strikethrough=False,
                color="#000000",
            )
        )
        host_width = _host_width(text, font)

        # Same hmtx advances on both sides → within sub-pixel rounding.
        assert abs(host_width - pdf_width) < 0.5
