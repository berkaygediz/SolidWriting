# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for linkAtPosition lookups."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import link_at_position
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition

# --- builders ---------------------------

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.35,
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


def run(text: str, link: str | None = None) -> Run:
    style = CHAR if link is None else replace(CHAR, link=link)
    return Run(text=text, style=style)


PARA_ = Paragraph(
    kind="paragraph",
    id="p1",
    revision=0,
    runs=(run("see "), run("here", "https://x.dev"), run(" now")),
    style=PARA,
)
DOC: Document = Document(section=SECTION, blocks=(PARA_,))


def at(offset: int) -> str | None:
    return link_at_position(DOC, DocPosition(block_id="p1", offset=offset))




def test_returns_the_url_when_the_caret_is_inside_the_linked_run() -> None:
    """returns the URL when the caret is inside the linked run"""
    assert at(5) == "https://x.dev"
    assert at(6) == "https://x.dev"


def test_returns_none_when_the_caret_is_in_an_unlinked_run() -> None:
    """Returns None when the caret is in an unlinked run."""
    assert at(0) is None
    assert at(2) is None
    assert at(10) is None


def test_treats_the_leading_edge_of_the_link_as_linked_entering_it() -> None:
    """treats the leading edge of the link as linked (entering it)"""
    assert at(4) == "https://x.dev"


def test_treats_the_trailing_edge_of_the_link_as_linked_still_touching_it() -> None:
    """treats the trailing edge of the link as linked (still touching it)"""
    assert at(8) == "https://x.dev"


def test_returns_none_at_the_very_end_of_the_paragraph_and_for_an_unknown_block() -> None:
    """Returns None at the very end of the paragraph and for an unknown block."""
    assert at(12) is None
    assert link_at_position(DOC, DocPosition(block_id="nope", offset=0)) is None
