# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for headless TOC recalc core.

Measurement: ``install_measure_host()`` via the module-scoped ``beforeAll``
fixture.

No Qt, no I/O."""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.recalc.recalc_toc import compute_toc_edits_with_layout, recalc_toc
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.text import text_of_runs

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


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


def toc_entry(id: str, label: str, anchor: str, stale_num: str) -> Paragraph:
    return Paragraph(
        id=id,
        revision=0,
        runs=(
            Run(text=label, style=replace(CHAR, link=f"#{anchor}")),
            Run(text=f"\t{stale_num}", style=CHAR),
        ),
        style=PARA,
    )


def heading(id: str, text: str) -> Paragraph:
    return Paragraph(
        id=id,
        revision=0,
        runs=(Run(text=text, style=replace(CHAR, bold=True)),),
        style=replace(PARA, named_style="heading1"),
    )


def bookmark_to(block_id: str, len_: int) -> BookmarkRange:
    return BookmarkRange(
        start=DocPosition(block_id=block_id, offset=0),
        end=DocPosition(block_id=block_id, offset=len_),
    )


# ---------------------------------------------------------------------------


def test_rewrites_a_stale_toc_page_number_to_the_targets_real_page() -> None:
    """
    "rewrites a stale TOC page number to the target's real page"
    """
    doc = Document(
        section=SECTION,
        blocks=(
            toc_entry("toc1", "Chapter One", "_Toc1", "9"),
            heading("h1", "Chapter One"),
        ),
        bookmarks={"_Toc1": bookmark_to("h1", len("Chapter One"))},
    )
    edits = compute_toc_edits_with_layout(doc)
    assert len(edits) == 1
    assert edits[0].block_id == "toc1"
    assert edits[0].text == "1"  # heading lands on page 1

    out = recalc_toc(doc)
    assert out.changed == 1
    entry = next(b for b in out.doc.blocks if isinstance(b, Paragraph) and b.id == "toc1")
    assert text_of_runs(entry.runs) == "Chapter One\t1"


def test_is_a_no_op_when_the_number_is_already_current() -> None:
    """
    "is a no-op when the number is already current"
    """
    doc = Document(
        section=SECTION,
        blocks=(
            toc_entry("toc1", "Chapter One", "_Toc1", "1"),
            heading("h1", "Chapter One"),
        ),
        bookmarks={"_Toc1": bookmark_to("h1", len("Chapter One"))},
    )
    assert len(compute_toc_edits_with_layout(doc)) == 0
    assert recalc_toc(doc).changed == 0


def test_skips_entries_with_no_in_document_anchor() -> None:
    """
    "skips entries with no in-document anchor"
    """
    plain = Paragraph(
        id="toc1",
        revision=0,
        runs=(Run(text="Chapter One\t9", style=CHAR),),  # no link
        style=PARA,
    )
    doc = Document(
        section=SECTION,
        blocks=(plain, heading("h1", "Chapter One")),
        bookmarks={"_Toc1": bookmark_to("h1", len("Chapter One"))},
    )
    assert len(compute_toc_edits_with_layout(doc)) == 0


def test_skips_entries_without_a_trailing_tab_number() -> None:
    r"""
    "skips entries without a trailing tab+number"
    """
    no_num = Paragraph(
        id="toc1",
        revision=0,
        runs=(Run(text="Chapter One", style=replace(CHAR, link="#_Toc1")),),
        style=PARA,
    )
    doc = Document(
        section=SECTION,
        blocks=(no_num, heading("h1", "Chapter One")),
        bookmarks={"_Toc1": bookmark_to("h1", len("Chapter One"))},
    )
    assert len(compute_toc_edits_with_layout(doc)) == 0


def test_skips_dangling_entries_whose_bookmark_target_is_gone() -> None:
    """
    "skips dangling entries whose bookmark target is gone"
    """
    doc = Document(
        section=SECTION,
        blocks=(toc_entry("toc1", "Chapter One", "_Toc1", "9"),),  # heading deleted
        bookmarks={},  # anchor unresolvable
    )
    assert len(compute_toc_edits_with_layout(doc)) == 0
