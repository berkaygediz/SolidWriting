# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for layout page groups."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import NamedTuple

from solidwriting.layout.layout_tree import LayoutTree, Page, PlacedBlock
from solidwriting.layout.page_groups import (
    compute_page_groups,
    delete_page_group_ops,
    group_start_indices,
    pin_page_break_before_ops,
    reorder_page_groups_ops,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
)
from solidwriting.model.ops import Op, apply_op

SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

RUN_STYLE: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
BASE_PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, *, page_break: bool = False, section_break: bool = False) -> Paragraph:
    style = BASE_PARA
    if page_break:
        style = replace(style, page_break_before=True)
    if section_break:
        style = replace(style, section_break=SectionBreak(type="nextPage", props=SectionPatch()))
    return Paragraph(
        id=block_id, revision=0, runs=(Run(text=block_id, style=RUN_STYLE),), style=style
    )


def doc_of(*blocks: Paragraph) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def ids(doc: Document) -> tuple[str, ...]:
    return tuple(b.id for b in doc.blocks)


def para_by_id(doc: Document, block_id: str) -> Paragraph:
    return next(b for b in doc.blocks if b.id == block_id)  # type: ignore[return-value]


class Applied(NamedTuple):

    doc: Document
    inverses: tuple[Op, ...]


def apply_all(doc: Document, ops: Sequence[Op]) -> Applied:
    inverses: list[Op] = []
    for op in ops:
        result = apply_op(doc, op)
        doc = result.doc
        inverses.append(result.inverse)
    return Applied(doc=doc, inverses=tuple(inverses))


def undo_all(doc: Document, inverses: Sequence[Op]) -> Document:
    for inverse in reversed(inverses):
        doc = apply_op(doc, inverse).doc
    return doc


def fake_tree(pages: Sequence[Sequence[str]]) -> LayoutTree:
    """
    Minimal LayoutTree - computePageGroups only reads ``page.index`` and each
    page's first placed block id (``page.blocks[0].blockId``).
    """
    margin = PageMargins(top=96, right=96, bottom=96, left=96)
    return LayoutTree(
        pages=tuple(
            Page(
                index=i,
                number=i + 1,
                blocks=tuple(
                    PlacedBlock(block_id=block_id, x=0.0, y=0.0, first_line_index=0, lines=())
                    for block_id in block_ids
                ),
                width_px=816.0,
                height_px=1056.0,
                margin_px=margin,
                content_top_px=96.0,
                content_bottom_px=960.0,
            )
            for i, block_ids in enumerate(pages)
        ),
        page_width_px=816.0,
        page_height_px=1056.0,
        margin_px=margin,
    )


# ---------------------------------------------------------------------------


def test_a_document_with_no_hard_breaks_is_one_group():
    """
    "a document with no hard breaks is one group"
    """
    doc = doc_of(para("A"), para("B"), para("C"))
    assert group_start_indices(doc) == (0,)
    groups = compute_page_groups(doc)
    assert len(groups) == 1
    assert groups[0].block_ids == ("A", "B", "C")


def test_page_break_before_starts_a_new_group():
    """
    "pageBreakBefore starts a new group"
    """
    doc = doc_of(para("A"), para("B", page_break=True), para("C", page_break=True))
    assert group_start_indices(doc) == (0, 1, 2)
    assert [g.block_ids for g in compute_page_groups(doc)] == [("A",), ("B",), ("C",)]


def test_a_section_break_terminates_a_group_break_paragraph_is_the_groups_last_block():
    """
    "a section break terminates a group (break paragraph is the group's LAST block)"
    """
    doc = doc_of(para("A"), para("B", section_break=True), para("C"), para("D", page_break=True))
    assert group_start_indices(doc) == (0, 2, 3)
    assert [g.block_ids for g in compute_page_groups(doc)] == [("A", "B"), ("C",), ("D",)]


# ---------------------------------------------------------------------------


def test_maps_each_group_to_the_page_it_starts():
    """
    "maps each group to the page it starts"
    """
    doc = doc_of(para("A"), para("B", page_break=True), para("C", page_break=True))
    units = compute_page_groups(doc, fake_tree((("A",), ("B",), ("C",))))
    assert [u.block_ids for u in units] == [("A",), ("B",), ("C",)]
    assert [u.page_indices for u in units] == [(0,), (1,), (2,)]


def test_merges_a_group_that_doesnt_begin_a_fresh_page_into_the_unit_before_it():
    """
    "merges a group that doesn't begin a fresh page into the unit before it"
    """
    # B's page break is swallowed (e.g. a hidden separator), so A and B render on
    # the same page - they must be one movable unit.
    doc = doc_of(para("A"), para("B", page_break=True))
    units = compute_page_groups(doc, fake_tree((("A", "B"),)))
    assert len(units) == 1
    assert units[0].block_ids == ("A", "B")
    assert units[0].page_indices == (0,)
    # The merge absorbs the would-be zero-page group, so no unit is left with
    # empty pageIndices (the state repairPagination would otherwise flag).
    assert all(len(u.page_indices) > 0 for u in units)


def test_keeps_a_group_that_spans_multiple_pages_as_one_unit():
    """
    "keeps a group that spans multiple pages as one unit"
    """
    doc = doc_of(para("A"), para("B", page_break=True))
    # A begins page 0 and continues onto page 1; B begins page 2.
    units = compute_page_groups(doc, fake_tree((("A",), ("A",), ("B",))))
    assert [u.page_indices for u in units] == [(0, 1), (2,)]


# ---------------------------------------------------------------------------


def test_moving_a_group_to_the_front_re_sequences_blocks_and_normalizes_seams():
    """
    "moving a group to the front re-sequences blocks and normalizes seams"
    """
    doc = doc_of(
        para("A"),
        para("B", page_break=True),
        para("C", page_break=True),
        para("D", page_break=True),
    )
    ops = reorder_page_groups_ops(doc, "D", "D", "A")  # move [D] before [A]
    after, inverses = apply_all(doc, ops)

    assert ids(after) == ("D", "A", "B", "C")
    # D is now first → its leading break is stripped; A becomes a group start → gains one.
    assert not para_by_id(after, "D").style.page_break_before
    assert para_by_id(after, "A").style.page_break_before is True
    assert para_by_id(after, "B").style.page_break_before is True

    # Undo restores original order AND styles.
    back = undo_all(after, inverses)
    assert ids(back) == ("A", "B", "C", "D")
    assert not para_by_id(back, "A").style.page_break_before
    assert para_by_id(back, "D").style.page_break_before is True


def test_moving_a_group_to_the_end_places_it_last():
    """
    "moving a group to the end places it last"
    """
    doc = doc_of(para("A"), para("B", page_break=True), para("C", page_break=True))
    ops = reorder_page_groups_ops(doc, "A", "A", None)  # move [A] to the end
    after, _ = apply_all(doc, ops)
    assert ids(after) == ("B", "C", "A")
    # B is now first (break stripped); A now needs a break to stay a new page.
    assert not para_by_id(after, "B").style.page_break_before
    assert para_by_id(after, "A").style.page_break_before is True


def test_moving_a_full_section_leaves_its_terminating_section_break_in_place():
    """
    "moving a full section leaves its terminating section break in place (other \
sections don't reflow)"
    """

    # indent - split with a backslash continuation so the docstring VALUE stays
    # one verbatim line (Python strips backslash-newline inside the literal).
    # [A, Bsec] [T, Tc] [X, Xt, Xsec]. The TOC (T,Tc) lives in the section
    # terminated by Xsec. Moving the [X…Xsec] section before the TOC must NOT
    # drag Xsec in front of the TOC - else the TOC changes section and reflows.
    doc = doc_of(
        para("A"),
        para("Bsec", section_break=True),
        para("T", page_break=True),
        para("Tc"),
        para("X", page_break=True),
        para("Xt"),
        para("Xsec", section_break=True),
    )
    ops = reorder_page_groups_ops(doc, "X", "Xsec", "T")  # move [X,Xt,Xsec] before [T,Tc]
    after, _ = apply_all(doc, ops)
    # Content moved, but Xsec stayed after the TOC content - the TOC is still in
    # the section terminated by Xsec (its geometry is untouched).
    assert ids(after) == ("A", "Bsec", "X", "Xt", "T", "Tc", "Xsec")
    assert para_by_id(after, "Xsec").style.section_break is not None
    assert para_by_id(after, "X").style.page_break_before is True


def test_keeps_a_page_distinct_when_it_loses_its_section_break_predecessor():
    """
    "keeps a page distinct when it loses its section-break predecessor"
    """
    # [A, Bsec] [C] [D(pageBreak)]. Move [C] to the front: A is not first
    # and C not follows a section break, so both need a pinned break to
    # stay distinct pages.
    doc = doc_of(para("A"), para("B", section_break=True), para("C"), para("D", page_break=True))
    ops = reorder_page_groups_ops(doc, "C", "C", "A")
    after, _ = apply_all(doc, ops)
    assert ids(after) == ("C", "A", "B", "D")
    assert para_by_id(after, "A").style.page_break_before is True
    assert para_by_id(after, "D").style.page_break_before is True


def test_moves_a_multi_group_unit_as_a_whole():
    """
    "moves a multi-group unit (e.g. an executive summary whose tables spill onto the next \
group) as a whole"
    """
    # same E501 split as test_moving_a_full_section… (verbatim value).
    # [A][B(pageBreak)][C(pageBreak)][D(pageBreak)]. Treat [B,C] as one visual
    # unit and move it to the end - both must travel together.
    doc = doc_of(
        para("A"),
        para("B", page_break=True),
        para("C", page_break=True),
        para("D", page_break=True),
    )
    ops = reorder_page_groups_ops(doc, "B", "C", None)  # move [B,C] to the end
    after, _ = apply_all(doc, ops)
    assert ids(after) == ("A", "D", "B", "C")


def test_an_in_place_self_drop_or_invalid_move_is_a_no_op():
    """
    "an in-place, self-drop, or invalid move is a no-op"
    """
    doc = doc_of(para("A"), para("B", page_break=True))
    assert reorder_page_groups_ops(doc, "A", "A", "A") == ()  # dropped onto itself
    assert reorder_page_groups_ops(doc, "A", "A", "B") == ()  # already in that slot
    assert reorder_page_groups_ops(doc, "nope", "nope", None) == ()


# ---------------------------------------------------------------------------


def test_pins_a_break_on_a_paragraph_that_lacks_one():
    """
    "pins a break on a paragraph that lacks one"
    """
    doc = doc_of(para("A"), para("B"))
    after, _ = apply_all(doc, pin_page_break_before_ops(doc, "B"))
    assert para_by_id(after, "B").style.page_break_before is True


def test_is_a_no_op_when_the_paragraph_already_breaks_or_the_block_is_missing():
    """
    "is a no-op when the paragraph already breaks or the block is missing"
    """
    doc = doc_of(para("A"), para("B", page_break=True))
    assert pin_page_break_before_ops(doc, "B") == ()
    assert pin_page_break_before_ops(doc, "nope") == ()


# ---------------------------------------------------------------------------


def test_removes_the_units_blocks():
    """
    "removes the unit's blocks"
    """
    doc = doc_of(para("A"), para("B", page_break=True), para("C", page_break=True))
    after, _ = apply_all(doc, delete_page_group_ops(doc, "B", "B"))
    assert ids(after) == ("A", "C")


def test_strips_a_trailing_section_break_left_as_the_last_block():
    """
    "strips a trailing section break left as the last block (no empty trailing section)"
    """
    doc = doc_of(para("A"), para("B", section_break=True), para("C"))
    # groups: [A,B] [C]. Delete [C] → B would end the doc carrying a section break.
    ops = delete_page_group_ops(doc, "C", "C")
    after, _ = apply_all(doc, ops)
    assert ids(after) == ("A", "B")
    assert not para_by_id(after, "B").style.section_break


def test_refuses_to_delete_the_whole_document_never_empties_it():
    """
    "refuses to delete the whole document (never empties it)"
    """
    doc = doc_of(para("A"), para("B"))
    assert delete_page_group_ops(doc, "A", "B") == ()
