# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.search_engine`` - the find & replace engine.

Harness: session ``qapp`` (conftest.py), NO event loop, no clipboard."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import insert_text
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_block
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.search_engine import EditorSearch, is_word_char

# --- suite-standard fixtures (816x1056 page, Georgia 16px) -------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=_SECTION, blocks=paragraphs)


def texts(editor: Any) -> list[str]:
    """Every body block's text, in document order."""
    doc = editor.runtime.doc
    return [text_of_block(doc, block.id) for block in doc.blocks]


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None)
        if document is None:
            document = doc_of(para("p0", "hello world"))
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    from solidwriting.ui.surface_manager import has_open_surface

    assert not has_open_surface(), "a test leaked an open managed surface"


def open_query(editor: Any, query: str) -> Any:
    """Open query."""
    editor.open_find()
    editor.find_bar.find_input.setText(query)
    return editor.find_bar


# ---------------------------------------------------------------------------
# run_search
# ---------------------------------------------------------------------------


def test_finds_every_match_in_document_order(build: Callable[..., Any]) -> None:
    """one pass over the body paragraphs, left to right."""
    editor = build(doc=doc_of(para("p0", "alpha beta alpha"), para("p1", "alpha")))
    backend = editor._search

    result = backend.search("alpha", match_case=False, whole_word=False)

    assert (result.index, result.total) == (1, 3)
    assert [(m.block_id, m.start, m.end) for m in backend.matches] == [
        ("p0", 0, 5),
        ("p0", 11, 16),
        ("p1", 0, 5),
    ]


def test_match_case_filters_case_insensitive_hits(build: Callable[..., Any]) -> None:
    """``needle = matchCase ? q: q.lower`` over a lowered haystack."""
    editor = build(doc=doc_of(para("p0", "Alpha alpha ALPHA")))

    insensitive = editor._search.search("alpha", match_case=False, whole_word=False)
    sensitive = editor._search.search("alpha", match_case=True, whole_word=False)

    assert insensitive.total == 3
    assert sensitive.total == 1
    assert editor._search.matches[0].start == 6  # only the lowercase "alpha"


def test_whole_word_rejects_a_hit_inside_a_larger_word(
    build: Callable[..., Any],
) -> None:
    """the flanking characters must not be word characters."""
    editor = build(doc=doc_of(para("p0", "cat catalog cat.")))

    partial = editor._search.search("cat", match_case=False, whole_word=False)
    assert partial.total == 3

    whole = editor._search.search("cat", match_case=False, whole_word=True)
    assert whole.total == 2
    assert [m.start for m in editor._search.matches] == [0, 12]


def test_a_query_with_no_match_reports_the_empty_counter(
    build: Callable[..., Any],
) -> None:
    """``index = 0, total = 0`` when nothing matched."""
    editor = build(doc=doc_of(para("p0", "hello world")))
    result = editor._search.search("nope", match_case=False, whole_word=False)
    assert (result.index, result.total) == (0, 0)
    assert editor._search.match_index == -1


def test_matches_in_a_margin_band_are_skipped(build: Callable[..., Any]) -> None:
    """Matches in a margin band are skipped."""
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        header=(para("h0", "alpha in the header"),),
        footer=(para("f0", "alpha in the footer"),),
    )
    document = Document(section=section, blocks=(para("p0", "alpha in the body"),))
    editor = build(doc=document)

    result = editor._search.search("alpha", match_case=False, whole_word=False)

    assert result.total == 1
    assert [m.block_id for m in editor._search.matches] == ["p0"]


def test_offsets_are_published_in_utf16_units(build: Callable[..., Any]) -> None:
    text = "\U0001f600 alpha"  # 2 UTF-16 units + a space before the needle
    editor = build(doc=doc_of(para("p0", text)))

    editor._search.search("alpha", match_case=False, whole_word=False)

    match = editor._search.matches[0]
    assert u16_len(text) == 8
    assert (match.start, match.end) == (3, 8)


def test_is_word_char_matches_the_expected_unicode_classes() -> None:
    r"""``/[\p{L}\p{N}]/u``; ``None`` stands for ``absent``."""
    assert is_word_char("a") is True
    assert is_word_char("Z") is True
    assert is_word_char("7") is True
    assert is_word_char("é") is True  # \\p{L}
    assert is_word_char("中") is True  # \\p{L}
    assert is_word_char(" ") is False
    assert is_word_char("-") is False
    assert is_word_char(".") is False
    assert is_word_char(None) is False  # past either end of the string


# ---------------------------------------------------------------------------
# gotoMatch / searchNav
# ---------------------------------------------------------------------------


def test_search_lands_on_the_first_match(build: Callable[..., Any]) -> None:
    """a fresh search jumps to match 0 (counter reads 1/N)."""
    editor = build(doc=doc_of(para("p0", "alpha beta alpha")))
    result = editor._search.search("alpha", match_case=False, whole_word=False)
    assert (result.index, result.total) == (1, 2)
    selection = editor.runtime.selection
    assert selection is not None
    assert selection.focus.block_id == "p0"
    assert (selection.anchor.offset, selection.focus.offset) == (0, 5)


def test_search_nav_wraps_around_the_match_list(build: Callable[..., Any]) -> None:
    """2485 + - ``((i % n) + n) % n`` wraps at both ends."""
    editor = build(doc=doc_of(para("p0", "alpha alpha")))
    editor._search.search("alpha", match_case=False, whole_word=False)

    assert editor._search.search_nav(1).index == 2  # 0 -> 1
    assert editor._search.search_nav(1).index == 1  # 1 -> 0 (wrapped forward)
    assert editor._search.search_nav(-1).index == 2  # 0 -> 1 (wrapped back)


# ---------------------------------------------------------------------------
# The mutation re-runs the search
# ---------------------------------------------------------------------------


def test_rerun_recomputes_matches_without_moving_the_match_index(
    build: Callable[..., Any],
) -> None:
    """Rerun recomputes matches without moving the match index."""
    editor = build(doc=doc_of(para("p0", "one two three")))
    open_query(editor, "three")
    assert editor.runtime.search_query == "three"
    assert editor._search.match_index == 0
    assert editor._search.match_index == 0
    assert len(editor._search.matches) == 1

    # A mutation in front of the match: the seam re-runs the search live.
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )
    editor.runtime.dispatch(insert_text("three "))

    assert len(editor._search.matches) == 2  # the new "three " too
    assert editor._search.match_index == 0  # ...but the index did NOT move
    assert texts(editor) == ["three one two three"]


# ---------------------------------------------------------------------------
# replace
# ---------------------------------------------------------------------------


def test_replace_current_edits_only_the_selected_match(
    build: Callable[..., Any],
) -> None:
    """Replace current edits only the selected match."""
    editor = build(doc=doc_of(para("p0", "alpha beta alpha")))
    open_query(editor, "alpha")
    assert editor._search.search_nav(1).index == 2  # move to the 2nd "alpha"

    result = editor._search.search_replace_current("X")

    assert texts(editor) == ["alpha beta X"]
    assert result.total == 1  # only the first "alpha" is left
    assert result.index == 1


def test_replace_all_replaces_back_to_front_in_one_transaction(
    build: Callable[..., Any],
) -> None:
    """Replace all replaces back to front in one transaction."""
    editor = build(doc=doc_of(para("p0", "alpha beta alpha"), para("p1", "alpha")))
    open_query(editor, "alpha")

    replaced = editor._search.search_replace_all("X")

    assert replaced == 3
    assert texts(editor) == ["X beta X", "X"]
    assert editor._search.search("alpha", match_case=False, whole_word=False).total == 0

    editor.runtime.undo()
    assert texts(editor) == ["alpha beta alpha", "alpha"]


def test_replace_all_on_an_empty_result_set_is_a_no_op(
    build: Callable[..., Any],
) -> None:
    """``if (!matches.length) return 0``."""
    editor = build(doc=doc_of(para("p0", "hello world")))
    editor._search.search("nope", match_case=False, whole_word=False)
    assert editor._search.search_replace_all("X") == 0
    assert texts(editor) == ["hello world"]


def test_search_clear_drops_the_query_and_the_highlights(
    build: Callable[..., Any],
) -> None:
    """query, matches, index and the paint rects all go."""
    editor = build(doc=doc_of(para("p0", "alpha beta alpha")))
    open_query(editor, "alpha")
    assert editor._search.matches
    assert editor._search.search_rects()

    editor.close_find()

    assert editor.runtime.search_query is None  
    assert editor._search.query is None
    assert editor._search.matches == ()
    assert editor._search.match_index == -1
    assert editor._search.search_rects() == ()


def test_search_rects_follow_the_current_matches(build: Callable[..., Any]) -> None:
    """``paint_search`` turns every match into its layout rect."""
    editor = build(doc=doc_of(para("p0", "alpha beta alpha"), para("p1", "alpha")))
    editor._search.search("alpha", match_case=False, whole_word=False)
    assert len(editor._search.search_rects()) == len(editor._search.matches) == 3

    editor._search.search("beta", match_case=False, whole_word=False)
    assert len(editor._search.search_rects()) == len(editor._search.matches) == 1


def test_the_default_backend_is_the_editor_search_engine(
    build: Callable[..., Any],
) -> None:
    """The default backend is the editor search engine."""
    editor = build()
    assert isinstance(editor._search, EditorSearch)


def test_the_regex_toggle_matches_a_pattern_the_literal_walk_cannot(
    build: Callable[..., Any],
) -> None:
    """project extension - the ``.*`` toggle runs the query through ``re``.

The literal walk finds nothing for ``c.t``; with regex on the same query
    matches cat/cot/cut, and ``whole_word`` still rejects a hit inside a
    larger word."""
    editor = build(doc=doc_of(para("p0", "cat cot cut catalog")))
    bar = open_query(editor, "c.t")
    assert editor._search.matches == ()  # literal: no dot-any-char
    bar.regex_btn.click()
    assert len(editor._search.matches) == 4  # cat, cot, cut + catalog's "cat"
    bar.whole_word_btn.click()
    assert len(editor._search.matches) == 3  # the in-word hit is rejected


def test_an_invalid_regex_reports_no_matches_instead_of_raising(
    build: Callable[..., Any],
) -> None:
    """An unclosed character class behaves like no matches (OOXML's stance)."""
    editor = build(doc=doc_of(para("p0", "cat cot cut")))
    bar = open_query(editor, "[c")
    bar.regex_btn.click()
    assert editor._search.matches == ()
    assert editor.find_bar.counter.text() == "No matches"


def test_regex_respects_match_case(
    build: Callable[..., Any],
) -> None:
    """Default regex is case-insensitive; the ``Aa`` toggle tightens it."""
    editor = build(doc=doc_of(para("p0", "Cat cat CUT")))
    bar = open_query(editor, "c.t")
    bar.regex_btn.click()
    assert len(editor._search.matches) == 3  # Cat, cat, CUT
    bar.match_case_btn.click()
    assert len(editor._search.matches) == 1  # only the lowercase "cat"
