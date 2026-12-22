# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Structural section hints must not skip an unchanged suffix."""

from dataclasses import replace

from test_editor_section_cache import _cached, _doc, _hint, _para

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Document
from solidwriting.model.sections import resolve_sections
from solidwriting.ui.main_window import EditorApp


def _middle_section_edit() -> tuple[Document, Document]:
    doc = _doc(*(_para(f"p{i}") for i in range(100)))
    blocks = list(doc.blocks)
    blocks[10] = _para("p10", "nextPage")
    return doc, replace(doc, blocks=tuple(blocks))


def test_section_identity_prefix_stops_at_first_change() -> None:
    doc, edited = _middle_section_edit()
    assert EditorApp._identity_prefix(doc.blocks, edited.blocks) == 10


def test_structural_same_length_middle_section_break() -> None:
    doc, edited = _middle_section_edit()
    assert len(resolve_sections(edited)) == 2
    assert _hint(edited, set(), _cached(doc)) is None


def test_structural_middle_edit_sections_match_scratch() -> None:
    doc, edited = _middle_section_edit()
    engine = create_layout_engine()
    engine.layout(doc)
    hint = _hint(edited, set(), _cached(doc))
    trees = [
        tree
        for tree in engine.layout_progressive(edited, slice_s=0, sections=hint)
        if tree is not None
    ]
    assert trees[-1] == create_layout_engine().layout(edited)
