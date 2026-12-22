# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for advanceVisibleStop vs. real geometry.

``advanceVisibleStop`` is the pure per-paragraph stepper the controller's caret
movement is built on; we drive it against a real layout tree (via ``caret_rect``)
so the collapse behaviour under test is the genuine engine geometry."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import NamedTuple

import pytest

from solidwriting.input.selection_controller import CaretXY, advance_visible_stop
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import caret_rect
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    FieldDef,
    FieldSpecPage,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition

# --- builders ----------------------------

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def para(runs: tuple[Run, ...]) -> Paragraph:
    """Para."""
    return Paragraph(id="p0", revision=0, runs=runs, style=PARA)


def text(runs: tuple[Run, ...]) -> str:
    return "".join(r.text for r in runs)


class Probe(NamedTuple):

    txt: str
    caret_xy: Callable[[int], CaretXY | None]
    x: Callable[[int], float]


def probe(runs: tuple[Run, ...], **extra: object) -> Probe:
    """
    and a (text, caretXY) probe over its real layout."""
    doc = Document(section=SECTION, blocks=(para(runs),), **extra)  # type: ignore[arg-type]
    tree = create_layout_engine().layout(doc)

    def caret_xy(offset: int) -> CaretXY | None:
        r = caret_rect(tree, DocPosition(block_id="p0", offset=offset))
        return None if r is None else CaretXY(page=r.page_index, x=r.x, y=r.y)

    def x(offset: int) -> float:
        r = caret_xy(offset)
        assert r is not None
        return r.x

    return Probe(txt=text(runs), caret_xy=caret_xy, x=x)


def page_runs() -> tuple[Run, ...]:
    return (
        Run(text="ab", style=CHAR),
        Run(text="{page}", style=replace(CHAR, field_id="f1")),  # model offsets 2..8
        Run(text="cd", style=CHAR),
    )


PAGE_FIELDS: dict[str, FieldDef] = {
    "f1": FieldDef(
        kind="builtin", id="f1", instruction=" PAGE ", name="PAGE", spec=FieldSpecPage()
    ),
}


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """
    Re-pin the measure seam to the deterministic shim for every test here and
    restore whatever context was installed (Python shares one process across
    test modules).
    """
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_arrow_right_crosses_a_page_field_with_no_dead_presses():
    """
    "ArrowRight crosses a {page} field with no dead presses"
    """
    txt, caret_xy, x = probe(page_runs(), fields=PAGE_FIELDS)
    off = 2  # caret immediately before the field - UTF-16: model offset
    prev_x = x(off)
    for _ in range(3):
        nxt = advance_visible_stop(txt, off, 1, False, caret_xy)
        assert nxt is not None
        off = nxt
        assert x(off) > prev_x  # every press visibly advances the caret
        prev_x = x(off)
    assert off >= 8  # UTF-16: walked past the field's model range


def test_arrow_left_crosses_a_page_field_with_no_dead_presses():
    """
    "ArrowLeft crosses a {page} field with no dead presses"
    """
    txt, caret_xy, x = probe(page_runs(), fields=PAGE_FIELDS)
    off = 10  # caret at the end ("...cd") - UTF-16: model offset
    prev_x = x(off)
    for _ in range(3):
        nxt = advance_visible_stop(txt, off, -1, False, caret_xy)
        assert nxt is not None
        off = nxt
        assert x(off) < prev_x
        prev_x = x(off)
    assert off <= 2  # UTF-16: reached the field's start or before


def test_one_arrow_left_jumps_over_a_hidden_run_preceding_a_bookmarked_run():
    """
    "one ArrowLeft jumps over a hidden run preceding a bookmarked run"
    """
    # Mirrors the sample document: "abc" + hidden "HIDDEN" + "xyz" (the bookmarked text).
    runs = (
        Run(text="abc", style=CHAR),
        Run(text="HIDDEN", style=replace(CHAR, hidden=True)),  # model 3..9, zero-width
        Run(text="xyz", style=CHAR),
    )
    txt, caret_xy, x = probe(
        runs,
        bookmarks={

            "sample": BookmarkRange(
                start=DocPosition(block_id="p0", offset=9),
                end=DocPosition(block_id="p0", offset=12),
            )
        },
    )
    start = 9  # UTF-16: immediately before the bookmark (right after the hidden run)
    nxt = advance_visible_stop(txt, start, -1, False, caret_xy)
    assert nxt is not None
    assert x(nxt) < x(start)  # a single press moves
    assert nxt <= 3  # UTF-16: skipped the whole hidden run at once


def test_runs_off_the_block_edge_returns_none_when_the_whole_suffix_is_collapsed():
    """
    Runs off the block edge (returns None) when the whole suffix is collapsed.
    """
    runs = (
        Run(text="ab", style=CHAR),
        Run(text="TAIL", style=replace(CHAR, hidden=True)),  # trailing zero-width run
    )
    p = probe(runs)
    # From just before the hidden tail, the only stops to the right are collapsed -
    # the stepper signals "cross to the next block" by returning None.
    # UTF-16: start offset 2 is a model unit (right after "ab").
    assert advance_visible_stop(p.txt, 2, 1, False, p.caret_xy) is None


def test_leaves_ordinary_text_navigation_unchanged_one_offset_per_press():
    """
    "leaves ordinary text navigation unchanged (one offset per press)"
    """
    p = probe((Run(text="hello", style=CHAR),))
    # UTF-16: 0/1/5/4 are model units; plain text has one visible stop per unit.
    assert advance_visible_stop(p.txt, 0, 1, False, p.caret_xy) == 1
    assert advance_visible_stop(p.txt, 1, 1, False, p.caret_xy) == 2
    assert advance_visible_stop(p.txt, 5, -1, False, p.caret_xy) == 4
