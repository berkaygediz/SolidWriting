# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for inline bookmarks."""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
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
from solidwriting.model.sample_doc import sample_doc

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
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def covered_text(doc: Document, name: str) -> str:
    bk = (doc.bookmarks or {}).get(name)
    if bk is None:
        return "<<missing>>"
    p = next(
        (
            b
            for b in doc.blocks
            if isinstance(b, Paragraph) and b.id == bk.start.block_id
        ),
        None,
    )
    if p is None:
        return "<<no-home>>"
    return "".join(r.text for r in p.runs)[bk.start.offset : bk.end.offset]


def roundtrip(doc: Document) -> Document:
    return run_import(run_export(doc, "docx").bytes).doc


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


# ---------------------------------------------------------------------------


def test_keeps_the_showcase_sample_bookmark_on_exactly_its_text_across_saves() -> None:
    r"""
    "keeps the showcase 'sample' bookmark on exactly its text across saves"
    """
    doc0 = sample_doc()
    assert covered_text(doc0, "sample") == "bookmarked text"

    doc1 = roundtrip(doc0)
    assert covered_text(doc1, "sample") == "bookmarked text"  # no footnote off-by-one

    doc2 = roundtrip(doc1)
    assert covered_text(doc2, "sample") == "bookmarked text"  # no mid-run boundary drift

    doc3 = roundtrip(doc2)
    assert covered_text(doc3, "sample") == "bookmarked text"  # stable fixed point


def test_splits_a_run_to_place_a_mid_run_bookmark_boundary_no_coalesce_drift() -> None:
    r"""
    "splits a run to place a mid-run bookmark boundary (no coalesce drift)"
    """
    # A minimal reproduction independent of the showcase: two adjacent runs with
    # the SAME style, a bookmark covering only the first. On import the runs
    # coalesce; the next export must still land the bookmark end mid-(merged)-run.
    para = Paragraph(
        id="p0",
        revision=0,
        style=replace(PARA),
        runs=(
            Run(text="keep this", style=replace(CHAR)),
            Run(text=" and drop that", style=replace(CHAR)),
        ),
    )
    doc = Document(
        section=SECTION,
        blocks=(para,),
        bookmarks={"mark": BookmarkRange(start=DocPosition("p0", 0), end=DocPosition("p0", 9))},
    )
    assert covered_text(doc, "mark") == "keep this"

    r1 = roundtrip(doc)
    # Runs coalesced into one on import ("keep this and drop that").
    p1 = r1.blocks[0]
    assert len(p1.runs) == 1
    assert covered_text(r1, "mark") == "keep this"

    r2 = roundtrip(r1)
    assert covered_text(r2, "mark") == "keep this"  # did not grow to the run end


def test_keeps_a_bookmark_boundary_on_the_correct_side_of_an_adjacent_footnote_reference() -> (
    None
):
    r"""
    "keeps a bookmark boundary on the correct side of an adjacent footnote reference"
    """
    # A footnote reference is 0-width in the import IR but paints its number ("1")
    # in the model. A bookmark that STARTS immediately after the reference must
    # begin after that number; one that ENDS immediately before it must stop
    # before it. Offsets alone can't tell the two apart (both share the ref's
    # offset) - XML order does. Here: "note<fnRef>[start]body[end]", so the
    # bookmark must cover exactly "body", not "1body".
    # Model: "note" + footnote ref "1" + "body". Bookmark covers "body" (the ref's
    # number sits at offset 4, so "body" is offsets 5..9).
    doc = Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                style=replace(PARA),
                runs=(
                    Run(text="note", style=replace(CHAR)),
                    Run(
                        text="1",
                        style=replace(CHAR, footnote_ref="fn1", vertical_align="super"),
                    ),
                    Run(text="body", style=replace(CHAR)),
                ),
            ),
        ),
        footnotes={
            "fn1": (
                Paragraph(
                    id="fnp",
                    revision=0,
                    style=replace(PARA),
                    runs=(Run(text="the note", style=replace(CHAR)),),
                ),
            )
        },
        bookmarks={"mark": BookmarkRange(start=DocPosition("p0", 5), end=DocPosition("p0", 9))},
    )
    assert covered_text(doc, "mark") == "body"

    r1 = roundtrip(doc)
    assert covered_text(r1, "mark") == "body"  # start not dragged before the "1"

    r2 = roundtrip(r1)
    assert covered_text(r2, "mark") == "body"
