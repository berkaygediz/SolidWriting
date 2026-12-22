# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for live TOC field export.

No Qt, no I/O."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import replace

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TocEntry,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(id: str, text: str, style: ParaStyle | None = None) -> Paragraph:
    return Paragraph(
        id=id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=style if style is not None else PARA,
    )


# ---------------------------------------------------------------------------


def test_wraps_toc_entry_paragraphs_in_a_toc_field_with_pageref_and_synthesized_bookmark() -> None:
    r"""
    "wraps tocEntry paragraphs in a TOC field with PAGEREF + synthesized bookmark"
    """
    doc = Document(
        section=SECTION,
        blocks=(
            para(
                "t1",
                "Intro",
                replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
            ),
            para("h1", "Intro", replace(PARA, named_style="heading1")),
        ),
    )
    result = run_export(doc, "docx")
    with zipfile.ZipFile(io.BytesIO(result.bytes)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")

    # A live TOC complex field (not w:fldSimple, not plain text).
    assert 'w:fldCharType="begin"' in xml
    assert re.search(r"<w:instrText[^>]*>\s*TOC\b", xml) is not None
    # Each entry's number is a live PAGEREF pointing at a (synthesized) heading bookmark.
    assert re.search(r"PAGEREF\s+_Toc9\d+", xml) is not None
    assert re.search(r'<w:bookmarkStart[^>]*w:name="_Toc9\d+"', xml) is not None
    # The cached page number (heading lands on page 1) is present.
    assert "<w:t>1</w:t>" in xml

    # Re-imports cleanly: the entry resolves to its heading bookmark.
    b = run_import(result.bytes).doc
    entry = next(
        (
            bl
            for bl in b.blocks
            if bl.kind == "paragraph"
            and any(
                r.style.link is not None and r.style.link.startswith("#_Toc") for r in bl.runs
            )
        ),
        None,
    )
    assert entry is not None
