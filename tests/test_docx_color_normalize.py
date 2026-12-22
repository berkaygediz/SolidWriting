# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for 6-hex colour values.

No Qt, no I/O."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

from solidwriting.formats.docx.mappings import hex_color
from solidwriting.formats.docx.write_docx import write_docx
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
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#fff",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def exported_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")

# ---------------------------------------------------------------------------


def test_expands_3_digit_shorthand_to_6_digits() -> None:
    r"""
    "expands 3-digit shorthand to 6 digits"
    """
    assert hex_color("#fff") == "ffffff"
    assert hex_color("#0af") == "00aaff"
    assert hex_color("abc") == "aabbcc"


def test_passes_6_digit_and_auto_through_unchanged_lowercased() -> None:
    r"""
    "passes 6-digit and auto through unchanged (lowercased)"
    """
    assert hex_color("#1A2B3C") == "1a2b3c"
    assert hex_color("auto") == "auto"


# ---------------------------------------------------------------------------


def test_a_fff_run_color_exports_as_w_val_ffffff_never_fff() -> None:
    r"""
    "a #fff run color exports as w:val="ffffff", never "fff""
    """
    doc = Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p1",
                revision=0,
                runs=(Run(text="white", style=CHAR),),
                style=replace(PARA, shading="#fff"),
            ),
        ),
    )
    xml = exported_xml(doc)
    assert '<w:color w:val="ffffff"/>' in xml
    assert 'w:val="fff"' not in xml
    assert 'w:fill="fff"' not in xml
