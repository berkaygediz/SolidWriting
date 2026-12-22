# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Page-setup values are checked before they are applied.

Grep before adding: tests/test_editor_section_layout.py covers apply_page_setup's
writes/undo (breakType, line numbering, section-break patching) but never its
limits; zero hits for _checked_page_setup / MIN_PAGE_SIDE / "leaves no room"."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import apply_page_setup, page_setup_at
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    CharStyle,
    ColumnEntry,
    ColumnsSpec,
    Document,
    LineNumbering,
    PageBorderEdge,
    PageBorders,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.units import pt_to_px

# --- builders --------------------------

_n = 0


def para(text: str) -> Paragraph:
    global _n
    pid = f"q{_n}"
    _n += 1
    return Paragraph(
        id=pid,
        revision=0,
        runs=(
            Run(
                text=text,
                style=CharStyle(
                    font_family="Georgia, serif",
                    font_size_px=14,
                    bold=False,
                    italic=False,
                    underline=False,
                    strikethrough=False,
                    color="#000",
                ),
            ),
        ),
        style=ParaStyle(
            align="left",
            line_height=1.35,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        ),
    )


def doc_state() -> EditorState:
    a = para("body")
    pos = DocPosition(block_id=a.id, offset=0)
    return EditorState(
        doc=Document(
            section=SectionProps(
                page_width_px=816,
                page_height_px=1056,
                margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
            ),
            blocks=(a,),
        ),
        selection=DocSelection(anchor=pos, focus=pos),
    )


def apply(state: EditorState, **changes: object) -> Document | None:
    """Build the command from a seeded geometry + ``replace`` changes, run it."""
    geo = replace(page_setup_at(state), **changes)  # type: ignore[arg-type]
    trn = apply_page_setup(geo)(state)
    if trn is None:
        return None
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return doc


# --- refused (command hands back nothing) --------------------------


def test_a_non_finite_number_refuses_the_whole_apply() -> None:
    """A non-finite number anywhere in the geometry is a no-op (11 cases)."""
    inf = float("inf")
    cases: dict[str, dict[str, object]] = {
        "page width": {"page_width_px": inf},
        "page height": {"page_height_px": inf},
        "margin": {"margin_px": PageMargins(top=inf, right=96, bottom=96, left=96)},
        "gutter": {"gutter_px": inf},
        "header distance": {"header_distance_px": inf},
        "footer distance": {"footer_distance_px": inf},
        "column gap": {"columns": ColumnsSpec(count=2, gap_px=inf)},
        "column width": {
            "columns": ColumnsSpec(
                count=2,
                gap_px=0.0,
                cols=(ColumnEntry(width_px=inf, space_after_px=0.0),),
            )
        },
        "line-number distance": {"line_numbering": LineNumbering(distance_px=inf)},
        "page-border width": {
            "page_borders": PageBorders(
                top=PageBorderEdge(style="single", width_px=inf, color="#000")
            ),
        },
        "page-border space": {
            "page_borders": PageBorders(
                top=PageBorderEdge(
                    style="single", width_px=1.0, color="#000", space_px=inf
                )
            ),
        },
    }
    for what, changes in cases.items():
        assert apply(doc_state(), **changes) is None, what


def test_margins_that_leave_no_room_for_text_refuse_the_apply() -> None:
    """The room rule: margins + gutter must leave MIN_TEXT_ROOM of the page."""
    cases: dict[str, dict[str, object]] = {
        "margins wider than the page": {
            "margin_px": PageMargins(top=96, right=96, bottom=96, left=5000),
        },
        "margins eating the height": {
            "margin_px": PageMargins(top=1000, right=96, bottom=96, left=96),
        },
        "a gutter eating the width": {"gutter_px": 600},
        "a negative page width": {"page_width_px": -5},
        "a zero page height": {"page_height_px": 0},
    }
    for what, changes in cases.items():
        assert apply(doc_state(), **changes) is None, what


# --- clamped --------------------------


def test_out_of_range_values_are_clamped_into_the_shared_ranges() -> None:
    """Clamps every documented range (page 100x100 px base)."""
    doc = apply(
        doc_state(),
        page_width_px=100.0,
        page_height_px=100.0,
        margin_px=PageMargins(top=-10.0, right=0.0, bottom=0.0, left=0.0),
        header_distance_px=-3.0,
        footer_distance_px=1e6,
        columns=ColumnsSpec(count=1000, gap_px=-4.0),
        line_numbering=LineNumbering(
            count_by=0, start=0, distance_px=1e6, restart="page"
        ),
        page_number_start=4_000_000_000,
        page_borders=PageBorders(
            top=PageBorderEdge(
                style="single", width_px=1e6, color="#000", space_px=-5.0
            ),
            left=PageBorderEdge(
                style="single", width_px=0.0, color="#000", space_px=1e6
            ),
        ),
    )
    assert doc is not None
    sec = doc.section
    assert (sec.page_width_px, sec.page_height_px) == (100.0, 100.0)
    assert sec.margin_px.top == 0.0
    assert sec.header_distance_px == 0.0
    assert sec.footer_distance_px == sec.page_height_px, "a footer distance stays on the page"
    assert sec.columns is not None
    assert sec.columns.count == 12
    assert sec.columns.gap_px == 0.0
    assert sec.line_numbering is not None
    assert (sec.line_numbering.count_by, sec.line_numbering.start) == (1, 1)
    assert sec.line_numbering.distance_px == 2112.0, "1584 pt"
    assert sec.page_number_start == 100_000
    borders = sec.page_borders
    assert borders is not None and borders.top is not None and borders.left is not None
    assert (borders.top.width_px, borders.top.space_px) == (pt_to_px(6.0), 0.0)
    assert (borders.left.width_px, borders.left.space_px) == (
        pt_to_px(0.25),
        pt_to_px(31.0),
    )


def test_a_huge_page_clamps_and_the_column_count_follows_the_widths() -> None:
    """40 custom widths truncate to 12 and the count follows them."""
    widths = tuple(ColumnEntry(width_px=1.0, space_after_px=1e5) for _ in range(40))
    doc = apply(
        doc_state(),
        page_width_px=1e5,
        page_height_px=792.0,
        columns=ColumnsSpec(count=3, gap_px=0.0, cols=widths),
    )
    assert doc is not None
    sec = doc.section
    assert sec.page_width_px == 2112.0, "1584 pt"
    cols = sec.columns
    assert cols is not None and cols.cols is not None
    assert len(cols.cols) == 12
    assert cols.count == 12, "the count follows the widths"
    assert all(c.width_px >= pt_to_px(18.0) for c in cols.cols)
    assert all(0.0 <= c.space_after_px <= pt_to_px(300.0) for c in cols.cols)
    # One width is no custom layout: equal columns.
    doc = apply(
        doc_state(),
        columns=ColumnsSpec(
            count=2, gap_px=0.0, cols=(ColumnEntry(width_px=200.0, space_after_px=0.0),)
        ),
    )
    assert doc is not None and doc.section.columns is not None
    assert doc.section.columns.cols is None


# --- applied as given --------------------------


def test_a_valid_section_applies_verbatim() -> None:
    """A sane geometry (A4, 50 pt left margin, two columns) lands untouched."""
    doc = apply(
        doc_state(),
        page_width_px=pt_to_px(595.0),
        page_height_px=pt_to_px(842.0),
        margin_px=PageMargins(top=96, right=96, bottom=96, left=pt_to_px(50.0)),
        columns=ColumnsSpec(count=2, gap_px=pt_to_px(24.0)),
    )
    assert doc is not None
    sec = doc.section
    assert sec.page_width_px == pt_to_px(595.0)
    assert sec.page_height_px == pt_to_px(842.0)
    assert sec.margin_px.left == pt_to_px(50.0)
    assert sec.columns is not None
    assert sec.columns.count == 2
    assert sec.columns.gap_px == pt_to_px(24.0)


def test_a_tiny_page_takes_zero_margins() -> None:
    """A page smaller than the usual text room is fine marginless; any
    margin or gutter on it is refused."""
    tiny_w, tiny_h = pt_to_px(7.2), pt_to_px(20.0)
    one_pt = pt_to_px(1.0)
    all_sides = PageMargins(top=one_pt, right=one_pt, bottom=one_pt, left=one_pt)
    assert (
        apply(doc_state(), page_width_px=tiny_w, page_height_px=tiny_h, margin_px=all_sides)
        is None
    )
    assert (
        apply(doc_state(), page_width_px=tiny_w, page_height_px=tiny_h, gutter_px=one_pt)
        is None
    )
    doc = apply(
        doc_state(),
        page_width_px=tiny_w,
        page_height_px=tiny_h,
        margin_px=PageMargins(top=0, right=0, bottom=0, left=0),
    )
    assert doc is not None
    assert (doc.section.page_width_px, doc.section.page_height_px) == (tiny_w, tiny_h)
