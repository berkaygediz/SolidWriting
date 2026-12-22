# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for pagination stability.

NOTE: complex real-world documents (many tables, mixed fonts) can still drift by
a few pages on round-trip - a separate, deeper layout issue (table
column-width quantization, measurement) tracked independently. It does NOT affect
the recalc endpoint, which patches the original bytes in place and never
re-exports."

No Qt, no I/O."""

from __future__ import annotations

import pytest

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Times New Roman",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=8,
    indent_first_line_px=0,
    indent_left_px=0,
)


def page_count(doc: Document) -> int:
    return len(create_layout_engine().layout(doc).pages)


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()




def test_preserves_page_count_across_export_re_import() -> None:
    """
    "preserves page count across export → re-import"
    """
    sentence = (
        "The quick brown fox jumps over the lazy dog and keeps on running across "
        "the wide open field. "
    )
    blocks = tuple(
        Paragraph(
            id=f"p{i}",
            revision=0,
            runs=(Run(text=sentence * 2 + f"({i})", style=CHAR),),
            style=PARA,
        )
        for i in range(200)
    )
    doc = Document(section=SECTION, blocks=blocks)

    before = page_count(doc)
    assert before > 3  # genuinely multi-page

    result = run_export(doc, "docx")
    reimported = run_import(result.bytes).doc
    assert page_count(reimported) == before
