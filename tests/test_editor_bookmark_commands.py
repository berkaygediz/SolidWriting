# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the bookmark trio."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import add_bookmark_cmd, remove_bookmark_cmd, rename_bookmark_cmd
from solidwriting.editor.state import EditorState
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
from solidwriting.model.ops import InsertTextOp, SetBookmarkOp, apply_op
from solidwriting.model.position import DocPosition, DocSelection

# --- builders -----------------------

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

_n = 0


def p(text: str) -> Paragraph:
    global _n
    pid = f"p{_n}"
    _n += 1
    return Paragraph(id=pid, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(*ps: Paragraph) -> Document:
    return Document(section=SECTION, blocks=tuple(ps))


def caret(block_id: str, offset: int) -> DocSelection:
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def sel_range(block_id: str, start: int, end: int) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=block_id, offset=start),
        focus=DocPosition(block_id=block_id, offset=end),
    )


def apply(state: EditorState, cmd: object) -> Document:
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "no transaction"
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return doc




def test_adds_a_bookmark_covering_the_selection() -> None:
    """adds a bookmark covering the selection"""
    a = p("hello world")
    state = EditorState(doc=doc_of(a), selection=sel_range(a.id, 0, 5))
    doc = apply(state, add_bookmark_cmd("bm"))
    assert doc.bookmarks is not None
    assert doc.bookmarks["bm"] == BookmarkRange(
        start=DocPosition(block_id=a.id, offset=0),
        end=DocPosition(block_id=a.id, offset=5),
    )


def test_renames_a_bookmark_preserving_its_range_and_removes_it() -> None:
    """renames a bookmark, preserving its range, and removes it"""
    a = p("hello")
    doc = replace(
        doc_of(a),
        bookmarks={
            "old": BookmarkRange(
                start=DocPosition(block_id=a.id, offset=1),
                end=DocPosition(block_id=a.id, offset=4),
            )
        },
    )
    renamed = apply(EditorState(doc=doc, selection=None), rename_bookmark_cmd("old", "fresh"))
    assert renamed.bookmarks is not None
    assert "old" not in renamed.bookmarks
    assert renamed.bookmarks["fresh"] == BookmarkRange(
        start=DocPosition(block_id=a.id, offset=1),
        end=DocPosition(block_id=a.id, offset=4),
    )
    removed = apply(EditorState(doc=renamed, selection=None), remove_bookmark_cmd("fresh"))
    assert removed.bookmarks is not None
    assert "fresh" not in removed.bookmarks


def test_a_set_bookmark_op_carries_its_exact_inverse_undo() -> None:
    """a setBookmark op carries its exact inverse (undo)"""
    a = p("x")
    base = doc_of(a)
    rng = BookmarkRange(
        start=DocPosition(block_id=a.id, offset=0),
        end=DocPosition(block_id=a.id, offset=1),
    )
    res = apply_op(base, SetBookmarkOp(name="b", range=rng))
    assert res.doc.bookmarks is not None
    assert res.doc.bookmarks["b"] == rng
    undone = apply_op(res.doc, res.inverse).doc
    assert undone.bookmarks is None or "b" not in undone.bookmarks


def test_rebases_a_bookmark_offset_past_text_inserted_before_it_via_map_position() -> None:
    """Rebase a bookmark offset past text inserted before it."""
    a = p("hello")
    start = DocPosition(block_id=a.id, offset=3)
    res = apply_op(
        doc_of(a), InsertTextOp(at=DocPosition(block_id=a.id, offset=0), text="ABC")
    )
    # UTF-16: 3 + len("ABC") - a 3-code-unit insert before the bookmark.
    assert res.map_position(start) == DocPosition(block_id=a.id, offset=6)
