# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for w:caps / w:smallCaps.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.formats.docx.pipeline import run_import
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
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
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

DOC = Document(
    section=SECTION,
    blocks=(
        Paragraph(
            id="p1",
            revision=0,
            style=replace(PARA),
            runs=(
                Run(text="all caps", style=replace(CHAR, caps=True)),
                Run(text=" and ", style=replace(CHAR)),
                Run(text="small caps", style=replace(CHAR, small_caps=True)),
                Run(text=" and plain", style=replace(CHAR)),
            ),
        ),
    ),
)


# ---------------------------------------------------------------------------


def test_re_imports_w_caps_and_w_small_caps_on_the_right_runs_and_leaves_plain_runs_plain() -> (
    None
):
    r"""
    "re-imports w:caps and w:smallCaps on the right runs (and leaves plain runs plain)"
    """
    bytes_ = write_docx(DOC).bytes
    back = run_import(bytes_).doc
    p = back.blocks[0]

    caps = next((r for r in p.runs if r.text == "all caps"), None)
    small = next((r for r in p.runs if r.text == "small caps"), None)
    plain = next((r for r in p.runs if r.text == " and plain"), None)

    assert caps is not None and caps.style.caps is True
    assert caps.style.small_caps is not True
    assert small is not None and small.style.small_caps is True
    assert small.style.caps is not True
    # No toggle bleed onto the surrounding plain text.
    assert plain is not None and plain.style.caps is not True
    assert plain.style.small_caps is not True
