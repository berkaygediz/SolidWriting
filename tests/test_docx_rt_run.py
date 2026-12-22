# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for run round-trips.

No Qt, no I/O beyond in-memory zip write + re-import."""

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
from solidwriting.model.stylesheet import NamedStyle, Stylesheet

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
            char={k: v for k, v in asdict(CHAR).items() if v is not None},
            para={k: v for k, v in asdict(PARA).items() if v is not None},
        ),
    ),
)

TRACKED = replace(CHAR, letter_spacing_px=2)
CJK_RUN = replace(
    CHAR,
    font_family_complex_script="Amiri, serif",
    font_family_east_asia="SimSun, serif",
)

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
                Run(text="tracked", style=TRACKED),
                Run(text=" \u65e5\u672c\u8a9e", style=CJK_RUN),
            ),
        ),
    ),
)


def reimport() -> Paragraph:
    back = run_import(write_docx(DOC).bytes).doc.blocks[0]
    assert isinstance(back, Paragraph)
    return back


def run_containing(p: Paragraph, needle: str) -> Run:
    r = next((r for r in p.runs if needle in r.text), None)
    assert r is not None
    return r


# ---------------------------------------------------------------------------


def test_re_imports_run_character_tracking_w_spacing() -> None:
    r"""
    "re-imports run character tracking (w:spacing)"
    """
    runs = reimport().runs
    tracked = next((r for r in runs if r.text == "tracked"), None)
    assert tracked is not None and tracked.style.letter_spacing_px == 2
    # A plain run gains no spurious tracking.
    plain = next((r for r in runs if "plain" in r.text), None)
    assert plain is None or plain.style.letter_spacing_px is None


def test_re_imports_the_complex_script_and_east_asian_font_slots() -> None:
    r"""
    "re-imports the complex-script and East-Asian font slots"
    """
    cjk = run_containing(reimport(), "\u65e5\u672c\u8a9e")
    assert cjk.style.font_family_complex_script == "Amiri, serif"
    assert cjk.style.font_family_east_asia == "SimSun, serif"
    # The Latin face is untouched by the CS/EA slots.
    assert cjk.style.font_family == "Georgia, serif"


def test_does_not_invent_cs_ea_slots_for_a_plain_run_w_cs_w_ascii() -> None:
    r"""
    "does not invent CS/EA slots for a plain run (w:cs == w:ascii)"
    """
    plain = run_containing(reimport(), "plain")
    assert plain.style.font_family_complex_script is None
    assert plain.style.font_family_east_asia is None
