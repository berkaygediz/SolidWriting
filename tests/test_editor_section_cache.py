# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The editor's section cache: proof that a pass may skip the O(blocks) scan.

``resolve_sections`` walks every block (measured 435ms of the 904,851-block document, 0.66s
inside the pass prologue) and the walk lands BEFORE the first partial publish, so at 64k pages
it is paid again on every keystroke even though a keystroke cannot move a section boundary.
The editor keeps the list its last pass resolved, next to the exact ``blocks`` tuple and
``SectionProps`` object it describes, and offers it as a hint only when the edit provably left
the boundaries alone.
"""

from __future__ import annotations

from dataclasses import replace
from types import MethodType, SimpleNamespace
from typing import Any

from solidwriting.model.defaults import DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    PageMargins,
    Paragraph,
    SectionBreak,
    SectionPatch,
    SectionProps,
)
from solidwriting.model.sections import ResolvedSection, resolve_sections
from solidwriting.ui.main_window import EditorApp

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_Cache = tuple[tuple[Any, ...], SectionProps, tuple[ResolvedSection, ...]]


def _para(block_id: str, break_type: str | None = None) -> Paragraph:
    style = DEFAULT_PARA_STYLE
    if break_type is not None:
        style = replace(
            style,
            section_break=SectionBreak(
                type=break_type,  # type: ignore[arg-type]
                props=SectionPatch(page_number_start=1),
            ),
        )
    return Paragraph(id=block_id, revision=0, runs=(), style=style)


def _doc(*blocks: Paragraph) -> Document:
    return Document(section=SECTION, blocks=blocks)


def _cached(doc: Document) -> _Cache:
    return (doc.blocks, doc.section, resolve_sections(doc))


def _hint(doc: Document, indices: set[int], cached: _Cache | None) -> Any:
    holder = SimpleNamespace(_sections_cache=cached)
    holder._SECTION_HINT_TAIL_MAX = EditorApp._SECTION_HINT_TAIL_MAX
    holder._identity_prefix = EditorApp._identity_prefix
    holder._shifted_sections = MethodType(EditorApp._shifted_sections, holder)
    return EditorApp._sections_hint(holder, doc, indices)  # type: ignore[arg-type]


def test_a_paragraph_that_kept_its_break_reuses_the_list() -> None:
    """The typing case: one top-level paragraph replaced, no break involved."""
    doc = _doc(_para("a"), _para("b"), _para("c"))
    cached = _cached(doc)
    edited = replace(
        doc,
        blocks=(doc.blocks[0], replace(doc.blocks[1], revision=1), doc.blocks[2]),
    )

    assert _hint(edited, {1}, cached) is cached[2]


def test_the_same_document_object_reuses_without_any_index() -> None:
    """A pass re-run on an unchanged document needs no journal at all."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)

    assert _hint(doc, set(), cached) is cached[2]


def test_a_break_that_appeared_forces_the_scan() -> None:
    """Typing that turns a paragraph INTO a section break splits the document."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)
    edited = replace(doc, blocks=(doc.blocks[0], _para("b", "nextPage")))

    assert _hint(edited, {1}, cached) is None


def test_a_break_that_disappeared_forces_the_scan() -> None:
    """Removing the break merges two sections back into one."""
    doc = _doc(_para("a"), _para("b", "nextPage"))
    cached = _cached(doc)
    edited = replace(doc, blocks=(doc.blocks[0], _para("b")))

    assert _hint(edited, {1}, cached) is None


def test_a_changed_break_type_forces_the_scan() -> None:
    """The break's own w:type feeds the resolved list, so equality must hold."""
    doc = _doc(_para("a"), _para("b", "nextPage"))
    cached = _cached(doc)
    edited = replace(doc, blocks=(doc.blocks[0], _para("b", "evenPage")))

    assert _hint(edited, {1}, cached) is None


def test_appending_a_block_extends_the_body_section() -> None:
    """A block appended past every cached break only moves the body's end."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)

    hinted = _hint(replace(doc, blocks=(*doc.blocks, _para("c"))), {2}, cached)

    assert hinted is not None
    assert hinted[-1].end_block == 2


def test_a_block_appended_with_a_break_forces_the_scan() -> None:
    """A new section break in the appended tail changes the list outright."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)

    grown = replace(doc, blocks=(*doc.blocks, _para("c", "nextPage")))

    assert _hint(grown, {2}, cached) is None


def test_a_new_section_props_object_forces_the_scan() -> None:
    """Page setup edits replace ``doc.section``; the list embeds its props."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)

    assert (
        _hint(replace(doc, section=replace(SECTION, page_width_px=840)), set(), cached)
        is None
    )


def test_a_structural_batch_without_indices_is_proven_by_the_tail() -> None:
    """A split keeps the list when the rewritten tail adds no break."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)
    edited = replace(
        doc,
        blocks=(doc.blocks[0], replace(doc.blocks[1], revision=1), _para("tail")),
    )

    hinted = _hint(edited, set(), cached)

    assert hinted is not None
    assert hinted[-1].end_block == 2


def test_a_structural_pass_still_offers_the_shifted_hint() -> None:
    """The pass gate must consult the hint even when index math is untrusted.

    ``last_edit_structural`` sets ``_dirty_hints_structural``, so the pass used
    to skip ``_sections_hint`` entirely for an Enter split - the shifted proof
    existed but was never reached, and every structural edit paid the O(blocks)
    scan. The gate must pass no indices instead of no hint.
    """
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)
    edited = replace(
        doc,
        blocks=(doc.blocks[0], replace(doc.blocks[1], revision=1), _para("tail")),
    )
    calls: list[tuple[Document, Any]] = []
    holder = SimpleNamespace(
        runtime=SimpleNamespace(doc=edited),
        _pending_dirty_indices={1},
        _sections_cache=cached,
        _sections_hint=lambda doc_, indices: calls.append((doc_, indices)) or "hint",
    )
    holder._SECTION_HINT_TAIL_MAX = EditorApp._SECTION_HINT_TAIL_MAX
    holder._identity_prefix = EditorApp._identity_prefix
    holder._shifted_sections = MethodType(EditorApp._shifted_sections, holder)

    assert EditorApp._pass_sections_hint(holder, hinted=False) == "hint"
    # A structural batch's indices are not trustworthy: the shifted proof
    # must run on its own, so the hint receives none.
    assert calls == [(edited, ())]

    calls.clear()
    assert EditorApp._pass_sections_hint(holder, hinted=True) == "hint"
    assert calls == [(edited, {1})]


def test_a_split_moves_the_break_that_sits_after_it() -> None:
    """The break block is untouched; only the positions around it shift."""
    doc = _doc(_para("a"), _para("b"), _para("c", "nextPage"))
    cached = _cached(doc)
    split = (
        doc.blocks[0],
        replace(doc.blocks[1], revision=1),
        _para("half"),
        doc.blocks[2],
    )

    hinted = _hint(replace(doc, blocks=split), set(), cached)

    assert hinted is not None
    assert hinted[0].end_block == 2 + 1
    assert hinted[1].start_block == 4


def test_a_split_of_the_break_paragraph_itself_forces_the_scan() -> None:
    """The boundary may stay on the first half; only the scan can tell."""
    doc = _doc(_para("a"), _para("b", "nextPage"))
    cached = _cached(doc)
    split = (
        doc.blocks[0],
        _para("head", "nextPage"),
        _para("tail"),
    )

    assert _hint(replace(doc, blocks=split), set(), cached) is None


def test_a_batch_that_rewrote_too_much_of_the_tail_forces_the_scan(
    monkeypatch: Any,
) -> None:
    """The shifted proof is bounded; a whole-document batch pays the scan."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)
    monkeypatch.setattr(EditorApp, "_SECTION_HINT_TAIL_MAX", 1)
    edited = replace(doc, blocks=(_para("x"), _para("y")))

    assert _hint(edited, set(), cached) is None


def test_an_index_outside_the_document_forces_the_scan() -> None:
    """A hint built for another shape must never index past the new blocks."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)
    same_shape = replace(doc, blocks=(*doc.blocks,))

    assert _hint(same_shape, {7}, cached) is None


def test_a_block_that_stopped_being_a_paragraph_forces_the_scan() -> None:
    """The scan only reads ``section_break`` off paragraphs; a swap changes that."""
    doc = _doc(_para("a"), _para("b"))
    cached = _cached(doc)
    edited = replace(doc, blocks=(doc.blocks[0], object()))

    assert _hint(edited, {1}, cached) is None


def test_no_cache_at_all_forces_the_scan() -> None:
    """The first pass of a mount has nothing to reuse."""
    doc = _doc(_para("a"))

    assert _hint(doc, set(), None) is None
