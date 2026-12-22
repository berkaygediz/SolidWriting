# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for character styles.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

from dataclasses import asdict, replace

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
from solidwriting.model.stylesheet import NamedStyle, Stylesheet, style_by_id, style_type


def spread(style: object) -> dict[str, object]:
    """Spread."""
    return {k: v for k, v in asdict(style).items() if v is not None}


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

SHEET = Stylesheet(
    default_style_id="Normal",
    styles=(
        NamedStyle(
            id="Normal",
            name="Normal",
            type="paragraph",
            char=spread(CHAR),
            para=spread(PARA),
        ),
        NamedStyle(
            id="Emphasis",
            name="Emphasis",
            type="character",
            char={"italic": True, "color": "#ff0000"},
            para={},
        ),
    ),
)

# "fancy" carries the character style: its concrete formatting is baked (italic
# + red) AND it references the style id.
STYLED_RUN = replace(CHAR, italic=True, color="#ff0000", char_style_id="Emphasis")

DOC = Document(
    section=SECTION,
    stylesheet=SHEET,
    blocks=(
        Paragraph(
            id="p1",
            revision=0,
            style=replace(PARA, named_style="Normal"),
            runs=(
                Run(text="plain ", style=replace(CHAR)),
                Run(text="fancy", style=STYLED_RUN),
                Run(text=" text", style=replace(CHAR)),
            ),
        ),
    ),
)


# ---------------------------------------------------------------------------


def test_re_imports_the_character_style_typed_and_the_runs_char_style_id_reference() -> None:
    r"""
    "re-imports the character style (typed) and the run's charStyleId reference"
    """
    bytes_ = write_docx(DOC).bytes
    back = run_import(bytes_).doc

    assert back.stylesheet is not None
    emphasis = style_by_id(back.stylesheet, "Emphasis")
    assert emphasis is not None
    assert style_type(emphasis) == "character"
    assert emphasis.char["italic"] is True
    assert emphasis.char["color"] == "#ff0000"
    assert len(emphasis.para) == 0  # character styles carry no pPr

    p = back.blocks[0]
    fancy = next((r for r in p.runs if r.text == "fancy"), None)
    assert fancy is not None and fancy.style.char_style_id == "Emphasis"
    # No "everything bold/italic" XOR regression: the plain runs stay plain.
    plain = next((r for r in p.runs if "plain" in r.text), None)
    assert plain is not None and plain.style.italic is False
