# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for review rebase."""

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
from solidwriting.model.ops import (
    DeleteRangeOp,
    InsertTextOp,
    MergeParagraphsOp,
    Op,
    SplitParagraphOp,
    apply_op,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import (
    CommentThread,
    ReviewAnchor,
    ReviewLayer,
    StructuralChange,
    Suggestion,
    empty_review,
)
from solidwriting.model.review_rebase import (
    gc_review_layer,
    gc_structural_review_layer,
    map_review_anchors,
    map_review_anchors_all,
    rebase_review,
)

# ---------------------------------------------------------------------------
# Fixtures.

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


def pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def sug(id: str, s: int, e: int, block_id: str = "p") -> Suggestion:
    return Suggestion(
        id=id,
        kind="delete",
        anchor=ReviewAnchor(start=pos(block_id, s), end=pos(block_id, e)),
        author=ALICE,
        created_at=1,
    )


def layer_with(*ss: Suggestion) -> ReviewLayer:
    return replace(empty_review("d"), suggestions=ss)


# ---------------------------------------------------------------------------


def test_insert_before_the_anchor_shifts_it_right() -> None:
    doc = doc_of(para("p", "hello world"))
    res = apply_op(doc, InsertTextOp(at=pos("p", 0), text="XX"))
    layer = map_review_anchors(layer_with(sug("s", 6, 11)), res.map_position)
    assert layer.suggestions[0].anchor == ReviewAnchor(start=pos("p", 8), end=pos("p", 13))


def test_insert_inside_the_anchor_grows_it() -> None:
    doc = doc_of(para("p", "hello world"))
    res = apply_op(doc, InsertTextOp(at=pos("p", 8), text="ZZ"))  # inside [6,11)
    layer = map_review_anchors(layer_with(sug("s", 6, 11)), res.map_position)
    assert layer.suggestions[0].anchor == ReviewAnchor(start=pos("p", 6), end=pos("p", 13))


def test_deleting_the_whole_anchored_range_collapses_it_and_gcs_it() -> None:
    doc = doc_of(para("p", "hello world"))
    res = apply_op(doc, DeleteRangeOp(block_id="p", start=6, end=11))
    layer = rebase_review(layer_with(sug("s", 6, 11)), res.map_position)
    assert len(layer.suggestions) == 0  # dead record dropped


def test_split_paragraph_moves_the_tail_anchor_into_the_new_block() -> None:
    doc = doc_of(para("p", "hello world"))
    res = apply_op(doc, SplitParagraphOp(at=pos("p", 5), new_block_id="p2"))
    layer = map_review_anchors(layer_with(sug("s", 6, 11)), res.map_position)
    assert layer.suggestions[0].anchor == ReviewAnchor(start=pos("p2", 1), end=pos("p2", 6))


def test_an_unrelated_edit_on_another_block_leaves_the_anchor_untouched() -> None:
    doc = doc_of(para("p", "hello"), para("q", "world"))
    res = apply_op(doc, InsertTextOp(at=pos("q", 0), text="ZZ"))
    layer = map_review_anchors(layer_with(sug("s", 0, 5)), res.map_position)
    assert layer.suggestions[0].anchor == ReviewAnchor(start=pos("p", 0), end=pos("p", 5))


# ---------------------------------------------------------------------------


def test_gc_drops_collapsed_suggestions_but_keeps_point_comment_threads() -> None:
    layer = replace(
        empty_review("d"),
        suggestions=(sug("dead", 4, 4), sug("live", 0, 3)),
        threads=(
            CommentThread(
                id="t",
                anchor=ReviewAnchor(start=pos("p", 2), end=pos("p", 2)),
                status="open",
                comments=(),
            ),
        ),
    )
    gc = gc_review_layer(layer)
    assert [s.id for s in gc.suggestions] == ["live"]
    assert len(gc.threads) == 1  # point comment survives


# ---------------------------------------------------------------------------



def test_map_review_anchors_all_folds_a_sequence_of_mappers() -> None:
    doc = doc_of(para("p", "hello world"))
    first = apply_op(doc, InsertTextOp(at=pos("p", 0), text="X"))
    second = apply_op(first.doc, InsertTextOp(at=pos("p", 0), text="Y"))
    layer = map_review_anchors_all(
        layer_with(sug("s", 6, 11)), [first.map_position, second.map_position]
    )
    assert layer.suggestions[0].anchor == ReviewAnchor(start=pos("p", 8), end=pos("p", 13))


def _structural_sug(id: str, block_id: str) -> Suggestion:
    """A structural record hanging on ``block_id`` (degenerate point anchor)."""
    op: Op = SplitParagraphOp(at=pos(block_id, 5), new_block_id="p2")
    return Suggestion(
        id=id,
        kind="structural",
        anchor=ReviewAnchor(start=pos(block_id, 0), end=pos(block_id, 0)),
        author=ALICE,
        created_at=1,
        structural=StructuralChange(
            op=op,
            inverse=MergeParagraphsOp(first_block_id=block_id),
            block_id=block_id,
        ),
    )


def test_gc_structural_review_layer_drops_records_whose_block_is_gone() -> None:
    doc = doc_of(para("p", "keep"))
    layer = replace(
        empty_review("d"),
        suggestions=(
            _structural_sug("alive", "p"),
            _structural_sug("dead", "gone"),
            sug("collapsed-text", 3, 3),  # non-structural: NOT this GC's business
        ),
    )
    gc = gc_structural_review_layer(layer, doc)
    assert [s.id for s in gc.suggestions] == ["alive", "collapsed-text"]


def test_gc_review_layer_never_drops_structural_records_by_collapse() -> None:
    # A structural anchor is a degenerate point by design - collapsing is normal.
    layer = layer_with(_structural_sug("s1", "p"))
    assert gc_review_layer(layer) is layer
