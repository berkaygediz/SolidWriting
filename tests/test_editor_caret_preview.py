# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The optimistic caret preview: one edited line before the reflow lands.

A deferred pass keeps the old tree on screen, so resolving the new selection
against it makes a typed character clamp to the old line end and an Enter
caret fall back to the pre-split block. ``EditorApp._preview_caret`` re-breaks
only the edited plain paragraph from the model; these tests pin that path
without waiting for a real progressive pass."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import CHAR, doc_of  # noqa: F401 - fixture re-export
from e2e_helpers import build as build

from solidwriting.layout.clones import char_style_to_font
from solidwriting.layout.metrics import measure_text_width
from solidwriting.model.document import Paragraph, Run
from solidwriting.model.position import DocPosition, DocSelection


def test_preview_breaks_the_new_text_before_the_tree_updates(build: Any) -> None:
    """A typed character moves the bar by exactly the inserted advance."""
    editor = build(doc=doc_of("hello world"))
    old = editor._caret_of(DocPosition(block_id="p0", offset=5))
    assert old is not None

    block = editor.runtime.doc.blocks[0]
    grown = replace(block, revision=1, runs=(Run(text="hello brave world", style=CHAR),))
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(grown,))
    editor._layout_complete = False
    editor._caret_preview_pending = True

    rect = editor._preview_caret(DocPosition(block_id="p0", offset=11))
    assert rect is not None
    assert rect.page_index == 0
    assert rect.y == old.y
    inserted = measure_text_width(" brave", char_style_to_font(CHAR))
    assert rect.x == pytest.approx(old.x + inserted, abs=0.5)
    # The scroll chase runs before the selection-visuals seam: it must use the
    # same preview rect, or an edit near the viewport edge scrolls to the old
    # caret.
    assert editor._seam_caret_rect(DocPosition(block_id="p0", offset=11)) == rect


def test_preview_places_the_enter_tail_one_line_below_the_split(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new tail block is absent from the tree, so use the split line."""
    import solidwriting.model.text as text_module

    editor = build(doc=doc_of("abc"))
    old = editor._caret_of(DocPosition(block_id="p0", offset=3))
    assert old is not None
    editor._last_caret_rect = old

    block = editor.runtime.doc.blocks[0]
    head = replace(block, revision=1)
    tail = Paragraph(id="p1", revision=0, runs=(), style=block.style)
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(head, tail))
    editor.runtime.last_edit_new_paragraphs = {head.id: head, tail.id: tail}
    editor.runtime.last_edit_split = (head.id, tail.id)
    editor._layout_complete = False
    editor._caret_preview_pending = True
    editor._caret_split = (head.id, tail.id)
    editor._dirty_hints_structural = True
    builds: list[str] = []
    real_build = text_module._build_para_index
    monkeypatch.setattr(
        text_module,
        "_build_para_index",
        lambda doc: builds.append(doc.blocks[0].id) or real_build(doc),
    )

    rect = editor._preview_caret(DocPosition(block_id="p1", offset=0))
    assert rect is not None
    assert rect.page_index == old.page_index
    placed = editor.tree.pages[0].blocks[0]
    assert rect.x == pytest.approx(placed.x)  # the tail starts at the margin
    assert rect.y == pytest.approx(old.y + old.height)
    # The split's new id cannot inherit the old paragraph index; resolving it
    # from the edit's own paragraph map must not build that 900k-entry index
    # inside the Enter key.
    assert builds == []


def test_preview_is_inert_when_no_pass_is_pending(build: Any) -> None:
    """A settled editor resolves carets from the tree, never from the model."""
    editor = build(doc=doc_of("hello world"))
    assert editor._preview_caret(DocPosition(block_id="p0", offset=5)) is None


def test_a_pending_click_elsewhere_does_not_reuse_the_old_caret_bar(build: Any) -> None:
    """The kept bar belongs to the edited block, not to an arbitrary new caret."""
    editor = build(doc=doc_of("abc"))
    old = editor._caret_of(DocPosition(block_id="p0", offset=3))
    assert old is not None
    editor._last_caret_rect = old
    editor._caret_page_hint = ("p0", old.page_index)
    editor._caret_preview_pending = True
    editor._layout_complete = False
    editor.runtime.selection = DocSelection(
        anchor=DocPosition(block_id="missing", offset=0),
        focus=DocPosition(block_id="missing", offset=0),
    )

    editor._seam_refresh_selection_visuals(editor.runtime.state())
    assert editor.view.layer._caret is None


def test_partial_caret_sync_keeps_the_bar_without_a_tree_scan(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A partial tree without the split tail must not scan all pages.

    ``_sync_caret_to_tree`` runs after every partial publish. The tail's page
    is still open at that point, so a whole-tree fallback would dominate the
    progressive tail; the bounded lookup leaves the previous bar in place.
    """
    import solidwriting.layout.geometry as geometry_module

    editor = build(doc=doc_of("hello"))
    old = editor._caret_of(DocPosition(block_id="p0", offset=5))
    assert old is not None
    editor.view.layer.set_caret(old)
    editor._caret_page_hint = ("p0", old.page_index)
    editor._caret_split = ("p0", "p1")
    editor.runtime.selection = DocSelection(
        anchor=DocPosition(block_id="p1", offset=0),
        focus=DocPosition(block_id="p1", offset=0),
    )
    seen: list[object] = []

    def fail(*args: object, **kwargs: object) -> object:
        seen.append(args)
        raise AssertionError("the partial caret sync must not scan every page")

    monkeypatch.setattr(geometry_module, "_scan_body_pages", fail)
    editor._sync_caret_to_tree()
    assert seen == []
    assert editor.view.layer._caret == old


def test_preview_paints_the_new_text_into_the_layer(build: Any) -> None:
    """The letters reach the paint layer with the bar, not one pass later."""
    editor = build(doc=doc_of("hello world"))
    old_len = editor.tree.pages[0].blocks[0].text_len
    assert old_len == len("hello world")
    old = editor._caret_of(DocPosition(block_id="p0", offset=5))
    assert old is not None

    block = editor.runtime.doc.blocks[0]
    grown = replace(block, revision=1, runs=(Run(text="hello brave world", style=CHAR),))
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(grown,))
    editor._layout_complete = False
    editor._caret_preview_pending = True

    rect = editor._preview_caret(DocPosition(block_id="p0", offset=11))
    assert rect is not None
    layer = editor.view.layer
    assert layer._tree is editor._text_preview_tree
    assert layer._tree is not editor.tree
    preview = layer._tree.pages[0].blocks[0]
    assert preview.block_id == "p0"
    assert preview.text_len == len("hello brave world")
    painted = "".join(frag.text for line in preview.lines for frag in line.fragments)
    assert "brave" in painted
    # The honest tree still describes the pre-edit text: selection, hit-testing
    # and the next pass must not see the preview as installed.
    assert editor.tree.pages[0].blocks[0].text_len == old_len


def test_preview_opens_a_new_line_and_shifts_the_block_below(build: Any) -> None:
    """Line growth must move the following block before the real pass lands.

    Typing past a line boundary would keep the old page height, so the caret
    and the new continuation sat on top of the paragraph below until the
    deferred layout finished. The preview now grows the edited block and
    shifts every following plain block by the same delta.
    """
    editor = build(doc=doc_of("hello world", "SECOND"))
    old_first, old_second = editor.tree.pages[0].blocks
    assert old_first.block_id == "p0"
    assert old_second.block_id == "p1"
    old = editor._caret_of(DocPosition(block_id="p0", offset=5))
    assert old is not None

    block = editor.runtime.doc.blocks[0]
    second = editor.runtime.doc.blocks[1]
    grown_text = "hello world " + "lorem ipsum " * 40
    grown = replace(block, revision=1, runs=(Run(text=grown_text, style=CHAR),))
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(grown, second))
    editor.runtime.last_edit_new_paragraphs = {grown.id: grown}
    editor._layout_complete = False
    editor._caret_preview_pending = True

    rect = editor._preview_caret(
        DocPosition(block_id="p0", offset=len(grown_text))
    )
    assert rect is not None
    layer = editor.view.layer
    assert layer._tree is editor._text_preview_tree
    assert layer._tree is not editor.tree
    preview_blocks = layer._tree.pages[0].blocks
    assert [b.block_id for b in preview_blocks] == ["p0", "p1"]
    preview_first, preview_second = preview_blocks
    assert len(preview_first.lines) > len(old_first.lines)
    assert preview_first.text_len == len(grown_text)
    delta = (preview_first.lines[-1].y + preview_first.lines[-1].height) - (
        old_first.lines[-1].y + old_first.lines[-1].height
    )
    assert delta > 0
    assert preview_second.y == pytest.approx(old_second.y + delta, abs=0.01)
    # The honest tree stays the pre-edit snapshot for selection and hit-testing.
    honest = editor.tree.pages[0].blocks
    assert honest[0].text_len == len("hello world")
    assert honest[1].y == old_second.y


def test_preview_does_not_grow_a_block_past_the_page_bottom(build: Any) -> None:
    """A growth that would repaginate is left to the real layout pass."""
    editor = build(doc=doc_of("hello world", "SECOND"))
    old = editor._caret_of(DocPosition(block_id="p0", offset=5))
    assert old is not None

    block = editor.runtime.doc.blocks[0]
    second = editor.runtime.doc.blocks[1]
    huge_text = "lorem ipsum " * 500
    grown = replace(block, revision=1, runs=(Run(text=huge_text, style=CHAR),))
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(grown, second))
    editor.runtime.last_edit_new_paragraphs = {grown.id: grown}
    editor._layout_complete = False
    editor._caret_preview_pending = True

    rect = editor._preview_caret(DocPosition(block_id="p0", offset=0))
    assert rect is not None
    assert editor._text_preview_tree is None
    assert editor._text_preview_key is None


def test_preview_does_not_shift_a_following_block_past_the_page_bottom(
    build: Any,
) -> None:
    """A growth that would push the next block off the page stays undeferred."""
    editor = build(doc=doc_of("hello world", "SECOND " * 600))
    old_first, old_second = editor.tree.pages[0].blocks
    assert old_first.block_id == "p0"
    assert old_second.block_id == "p1"
    old = editor._caret_of(DocPosition(block_id="p0", offset=5))
    assert old is not None

    block = editor.runtime.doc.blocks[0]
    second = editor.runtime.doc.blocks[1]
    grown_text = "hello world " + "lorem ipsum " * 40
    grown = replace(block, revision=1, runs=(Run(text=grown_text, style=CHAR),))
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(grown, second))
    editor.runtime.last_edit_new_paragraphs = {grown.id: grown}
    editor._layout_complete = False
    editor._caret_preview_pending = True

    rect = editor._preview_caret(
        DocPosition(block_id="p0", offset=len(grown_text))
    )
    assert rect is not None
    assert editor._text_preview_tree is None
    assert editor._text_preview_key is None


def test_preview_paints_the_enter_tail_text_into_the_layer(build: Any) -> None:
    """A split paints its suffix immediately, not one deferred pass later."""
    editor = build(doc=doc_of("hello world"))
    old = editor._caret_of(DocPosition(block_id="p0", offset=5))
    assert old is not None
    editor._last_caret_rect = old

    block = editor.runtime.doc.blocks[0]
    head = replace(block, revision=1, runs=(Run(text="hello", style=CHAR),))
    tail = Paragraph(
        id="p1",
        revision=0,
        runs=(Run(text=" world", style=CHAR),),
        style=block.style,
    )
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(head, tail))
    editor.runtime.last_edit_new_paragraphs = {head.id: head, tail.id: tail}
    editor.runtime.last_edit_split = (head.id, tail.id)
    editor._layout_complete = False
    editor._caret_preview_pending = True
    editor._caret_split = (head.id, tail.id)
    editor._dirty_hints_structural = True

    rect = editor._preview_caret(DocPosition(block_id="p1", offset=0))
    assert rect is not None
    assert rect.y == pytest.approx(old.y + old.height)
    layer = editor.view.layer
    assert layer._tree is editor._text_preview_tree
    assert layer._tree is not editor.tree
    preview_blocks = layer._tree.pages[0].blocks
    assert [b.block_id for b in preview_blocks] == ["p0", "p1"]
    preview_head, preview_tail = preview_blocks
    assert preview_head.text_len == len("hello")
    assert preview_tail.text_len == len(" world")
    assert preview_tail.y == pytest.approx(old.y + old.height)
    painted = "".join(
        frag.text for line in preview_tail.lines for frag in line.fragments
    )
    assert "world" in painted
    # The honest tree keeps the single pre-split block.
    honest = editor.tree.pages[0].blocks
    assert [b.block_id for b in honest] == ["p0"]
    assert honest[0].text_len == len("hello world")


def test_preview_places_tail_after_the_empty_head_line(build: Any) -> None:
    """Enter at offset zero uses the new empty line's actual height."""
    editor = build(doc=doc_of("hello world"))
    old = editor._caret_of(DocPosition(block_id="p0", offset=0))
    assert old is not None
    editor._last_caret_rect = old

    original = editor.runtime.doc.blocks[0]
    head = replace(original, revision=1, runs=())
    tail = Paragraph(
        id="p1",
        revision=0,
        runs=original.runs,
        style=original.style,
    )
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(head, tail))
    editor.runtime.last_edit_new_paragraphs = {head.id: head, tail.id: tail}
    editor.runtime.last_edit_split = (head.id, tail.id)
    editor._layout_complete = False
    editor._caret_preview_pending = True
    editor._caret_split = (head.id, tail.id)
    editor._dirty_hints_structural = True

    rect = editor._preview_caret(DocPosition(block_id="p1", offset=0))
    assert rect is not None
    page = editor.tree.pages[old.page_index]
    head_pb = page.blocks[0]
    width = page.width_px - page.margin_px.left - page.margin_px.right
    empty_line = editor.engine.preview_lines(head, width)[0]
    expected_tail_y = head_pb.y + empty_line.y + empty_line.height
    assert rect.y == pytest.approx(expected_tail_y)

    actual = editor.engine.layout(editor.runtime.doc)
    actual_blocks = actual.pages[old.page_index].blocks
    assert [placed.block_id for placed in actual_blocks] == ["p0", "p1"]
    assert actual_blocks[0].lines == (empty_line,)
    assert actual_blocks[1].y == pytest.approx(expected_tail_y)

    preview = editor._text_preview_tree
    assert preview is not None
    preview_blocks = preview.pages[old.page_index].blocks
    assert [placed.block_id for placed in preview_blocks] == ["p0", "p1"]
    assert preview_blocks[0].lines == (empty_line,)
    assert preview_blocks[1].y == pytest.approx(expected_tail_y)
    painted = "".join(
        frag.text
        for line in preview_blocks[1].lines
        for frag in line.fragments
    )
    assert painted == "hello world"


def test_a_second_split_previews_even_when_the_page_hint_is_stale(build: Any) -> None:
    """Repeated Enter must use the recorded head id, not the old caret block.

    After a split installs, ``_caret_page_hint`` can still name the paragraph
    that was split first. The next Enter's head is the previous tail, which is
    present in the honest tree; the split pair already names it, so the stale
    hint's block id must not veto the preview. The hint's page is still correct.
    """
    editor = build(doc=doc_of("hello", " world"))
    old = editor._caret_of(DocPosition(block_id="p1", offset=3))
    assert old is not None
    editor._last_caret_rect = old

    blocks = editor.runtime.doc.blocks
    first, second = blocks
    head = replace(second, revision=1, runs=(Run(text=" wo", style=CHAR),))
    tail = Paragraph(
        id="p2",
        revision=0,
        runs=(Run(text="rld", style=CHAR),),
        style=second.style,
    )
    editor.runtime.doc = replace(editor.runtime.doc, blocks=(first, head, tail))
    editor.runtime.last_edit_new_paragraphs = {head.id: head, tail.id: tail}
    editor.runtime.last_edit_split = (head.id, tail.id)
    editor._layout_complete = False
    editor._caret_preview_pending = True
    editor._caret_split = (head.id, tail.id)
    # The hint still names the paragraph from BEFORE the first split.
    editor._caret_page_hint = ("p0", old.page_index)
    editor._dirty_hints_structural = True

    rect = editor._preview_caret(DocPosition(block_id="p2", offset=0))
    assert rect is not None
    assert rect.y == pytest.approx(old.y + old.height)
    layer = editor.view.layer
    assert layer._tree is editor._text_preview_tree
    assert layer._tree is not editor.tree
    preview_blocks = layer._tree.pages[0].blocks
    assert [b.block_id for b in preview_blocks] == ["p0", "p1", "p2"]
    preview_head, preview_tail = preview_blocks[1], preview_blocks[2]
    assert preview_head.text_len == len(" wo")
    assert preview_tail.text_len == len("rld")
    assert preview_tail.y == pytest.approx(old.y + old.height)
    painted = "".join(
        frag.text for line in preview_tail.lines for frag in line.fragments
    )
    assert "rld" in painted
    # The honest tree still has the first split's installed paragraphs.
    honest = editor.tree.pages[0].blocks
    assert [b.block_id for b in honest] == ["p0", "p1"]
    assert honest[1].text_len == len(" world")
