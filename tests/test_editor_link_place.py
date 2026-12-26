# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Insert > Link > Place in This Document, engine layer.

The command adds ``link.targets`` (a PURE command listing the top of the
document, its headings and its bookmarks) and extends ``insert.link`` to accept
a place target (``top`` / ``bookmark`` / ``heading``) instead of a URL. A
heading gets a hidden ``_Toc`` bookmark, reused when one is already there, as
in OOXML; the text to display follows the choice until it is typed over."""

from __future__ import annotations

from solidwriting.editor.commands import (
    insert_link_to_place_cmd,
    link_targets,
)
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
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_runs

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
HEADING_1 = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
    named_style="Heading 1",
)
HEADING_2 = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
    named_style="Heading 2",
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def para(pid: str, text: str, style: ParaStyle = PARA) -> Paragraph:
    return Paragraph(
        id=pid, revision=0, runs=(Run(text=text, style=CHAR),), style=style
    )


def doc_of(*blocks: Paragraph, bookmarks: dict[str, BookmarkRange] | None = None) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks), bookmarks=bookmarks)


def caret(pid: str, offset: int = 0) -> DocSelection:
    pos = DocPosition(block_id=pid, offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def selection(anchor: str, a_off: int, focus: str, f_off: int) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=anchor, offset=a_off),
        focus=DocPosition(block_id=focus, offset=f_off),
    )


# ---------------------------------------------------------------------------
# link.targets


def test_lists_the_document_headings_in_order_with_their_levels() -> None:
    doc = doc_of(
        para("p0", "before"),
        para("h1", "Chapter One", HEADING_1),
        para("h2", "Section A", HEADING_2),
        para("p1", "after"),
    )
    targets = link_targets(doc)
    assert targets.headings == (
        ("h1", 1, "Chapter One"),
        ("h2", 2, "Section A"),
    )


def test_lists_visible_bookmarks_and_skips_the_hidden_toc_ones() -> None:
    """Names starting with ``_`` are the synthesized ``_Toc`` anchors; the
    reference filters them out of the list (``link.targets``)."""
    doc = doc_of(
        para("p0", "text"),
        bookmarks={
            "intro": BookmarkRange(
                start=DocPosition(block_id="p0", offset=0),
                end=DocPosition(block_id="p0", offset=5),
            ),
            "_Toc000000001": BookmarkRange(
                start=DocPosition(block_id="p0", offset=0),
                end=DocPosition(block_id="p0", offset=5),
            ),
        },
    )
    assert link_targets(doc).bookmarks == ("intro",)


def test_a_document_without_headings_or_bookmarks_lists_neither() -> None:
    targets = link_targets(doc_of(para("p0", "plain")))
    assert targets.headings == ()
    assert targets.bookmarks == ()


# ---------------------------------------------------------------------------
# insert.link with a place target


def test_top_inserts_the_default_label_linked_to_the_top_anchor() -> None:
    """``{"top": true}`` -> ``#_top`` with the label "Top of the Document"
    inserted at the collapsed caret."""
    doc = doc_of(para("p0", ""))
    state = EditorState(doc=doc, selection=caret("p0", 0))
    txn = insert_link_to_place_cmd(top=True)(state)
    assert txn is not None
    assert [op.type for op in txn.ops] == ["insertRuns"]
    inserted = txn.ops[0]
    assert inserted.runs[0].text == "Top of the Document"
    assert inserted.runs[0].style.link == "#_top"
    # The caret lands after the inserted label.
    assert txn.selection_after is not None
    assert txn.selection_after.focus.offset == len("Top of the Document")


def test_a_bookmark_target_links_to_its_anchor_and_uses_the_name_as_text() -> None:
    rng = BookmarkRange(
        start=DocPosition(block_id="p0", offset=0),
        end=DocPosition(block_id="p0", offset=5),
    )
    doc = doc_of(para("p0", "hello"), bookmarks={"greeting": rng})
    state = EditorState(doc=doc, selection=caret("p0", 5))
    txn = insert_link_to_place_cmd(bookmark="greeting")(state)
    assert txn is not None
    inserted = txn.ops[0]
    assert inserted.runs[0].text == "greeting"
    assert inserted.runs[0].style.link == "#greeting"


def test_an_unknown_bookmark_is_refused_and_the_document_untouched() -> None:
    doc = doc_of(para("p0", "hello"))
    state = EditorState(doc=doc, selection=caret("p0", 0))
    assert insert_link_to_place_cmd(bookmark="ghost")(state) is None


def test_a_heading_target_synthesizes_a_toc_bookmark_and_links_to_it() -> None:
    """A heading without a bookmark gets one - the next ``_Toc#########`` -
    and the link points at it."""
    doc = doc_of(
        para("p0", "body"),
        para("h1", "Chapter One", HEADING_1),
    )
    state = EditorState(doc=doc, selection=caret("p0", 4))
    txn = insert_link_to_place_cmd(heading="h1")(state)
    assert txn is not None
    assert [op.type for op in txn.ops] == ["setBookmark", "insertRuns"]
    bm = txn.ops[0]
    assert bm.name == "_Toc000000001"
    assert bm.range is not None
    assert bm.range.start.block_id == "h1"
    assert bm.range.end.offset == len("Chapter One")
    inserted = txn.ops[1]
    assert inserted.runs[0].text == "Chapter One"
    assert inserted.runs[0].style.link == "#_Toc000000001"


def test_a_heading_that_already_has_a_toc_bookmark_reuses_it() -> None:
    """As in OOXML: an existing ``_Toc`` bookmark on the heading is reused, so
    no second one is synthesized."""
    rng = BookmarkRange(
        start=DocPosition(block_id="h1", offset=0),
        end=DocPosition(block_id="h1", offset=3),
    )
    doc = doc_of(
        para("p0", "body"),
        para("h1", "Chapter One", HEADING_1),
        bookmarks={"_Toc000000042": rng},
    )
    state = EditorState(doc=doc, selection=caret("p0", 4))
    txn = insert_link_to_place_cmd(heading="h1")(state)
    assert txn is not None
    assert [op.type for op in txn.ops] == ["insertRuns"]
    assert txn.ops[0].runs[0].style.link == "#_Toc000000042"


def test_a_nonexistent_heading_is_refused() -> None:
    doc = doc_of(para("p0", "body"))
    state = EditorState(doc=doc, selection=caret("p0", 0))
    assert insert_link_to_place_cmd(heading="ghost")(state) is None


def test_an_explicit_text_overrides_the_default_label() -> None:
    doc = doc_of(para("p0", ""))
    state = EditorState(doc=doc, selection=caret("p0", 0))
    txn = insert_link_to_place_cmd(top=True, text="go to start")(state)
    assert txn is not None
    assert txn.ops[0].runs[0].text == "go to start"


def test_a_noncollapsed_selection_styles_the_runs_without_inserting_text() -> None:
    """With a selection the link is applied to it (the ``set_link_cmd`` path)
    and no text is inserted - the label only matters for a collapsed caret."""
    doc = doc_of(para("p0", "see this now"))
    state = EditorState(doc=doc, selection=selection("p0", 4, "p0", 8))
    txn = insert_link_to_place_cmd(top=True)(state)
    assert txn is not None
    assert [op.type for op in txn.ops] == ["setRuns"]
    runs = txn.ops[0].runs
    linked = [r for r in runs if r.style.link == "#_top"]
    assert [text_of_runs(linked)] == ["this"]


def test_no_place_argument_is_refused() -> None:
    doc = doc_of(para("p0", "text"))
    state = EditorState(doc=doc, selection=caret("p0", 0))
    assert insert_link_to_place_cmd()(state) is None
