# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for review bake."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.model.change import UserInfo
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
from solidwriting.model.review_bake import bake_review
from solidwriting.model.review_model import (
    ReviewAnchor,
    Suggestion,
    SuggestionKind,
    empty_review,
)
from solidwriting.model.text import text_of_runs

# ---------------------------------------------------------------------------
# Fixtures (same shape as / ).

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
ALICE = UserInfo(id="u", first_name="A", last_name="A")


def section() -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


def para(id: str, text: str) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(*ps: Paragraph) -> Document:
    return Document(section=section(), blocks=ps)


def _pos(offset: int) -> DocPosition:
    return DocPosition(block_id="p", offset=offset)


def text_sug(id: str, kind: SuggestionKind, s: int, e: int) -> Suggestion:
    """A text record over [s, e) in block "p"."""
    return Suggestion(
        id=id,
        kind=kind,
        anchor=ReviewAnchor(start=_pos(s), end=_pos(e)),
        author=ALICE,
        created_at=1,
    )


def body_text(doc: Document) -> str:
    block = doc.blocks[0]
    assert isinstance(block, Paragraph)
    return text_of_runs(block.runs)


# ---------------------------------------------------------------------------


def test_bake_reject_is_the_default_and_yields_the_original_baseline() -> None:
    # insert ["hello"], delete ["world"] (still present in the live doc).
    doc = doc_of(para("p", "hello world"))
    review = replace(
        empty_review("d"),
        suggestions=(text_sug("ins", "insert", 0, 5), text_sug("del", "delete", 6, 11)),
    )
    baked = bake_review(doc, review)
    assert body_text(baked) == " world"  # insertions removed, deletions kept


def test_bake_accept_yields_the_final_text() -> None:
    doc = doc_of(para("p", "hello world"))
    review = replace(
        empty_review("d"),
        suggestions=(text_sug("ins", "insert", 0, 5), text_sug("del", "delete", 6, 11)),
    )
    baked = bake_review(doc, review, mode="accept")
    assert body_text(baked) == "hello "  # insertions kept, deletions removed


def test_bake_with_no_suggestions_returns_the_doc_untouched() -> None:
    doc = doc_of(para("p", "hello"))
    assert bake_review(doc, empty_review("d")) is doc
    assert bake_review(doc, empty_review("d"), mode="accept") is doc

