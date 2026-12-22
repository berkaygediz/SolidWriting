# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Single-paragraph selection queries do not flatten the document index."""

from dataclasses import replace

import pytest
from e2e_helpers import doc_of

from solidwriting.editor import commands
from solidwriting.model import text
from solidwriting.model.position import DocPosition, DocSelection


def _selection(block_id: str, start: int, end: int) -> DocSelection:
    return DocSelection(DocPosition(block_id, start), DocPosition(block_id, end))


@pytest.mark.parametrize("start,end", [(0, 0), (0, 2), (2, 0)])
def test_same_block_covered_avoids_materialization(
    monkeypatch: pytest.MonkeyPatch, start: int, end: int
) -> None:
    doc = doc_of("first", "second")
    first = doc.blocks[0]
    assert text.paragraphs_of(doc)
    edited = replace(first, revision=first.revision + 1)
    updated = text.replace_paragraph_at(doc, text.TopLocation(bi=0), edited)
    index = text._para_index_cache.get(updated)
    assert index is not None and index.paragraphs is None

    def reject_materialization(*args: object) -> None:
        raise AssertionError("single-paragraph lookup flattened the index")

    monkeypatch.setattr(text, "_materialize_para_index", reject_materialization)
    assert commands.covered_paragraphs(updated, _selection(first.id, start, end)) == (edited,)
    assert text._para_index_cache.get(updated) is index


def test_same_block_covered_missing_and_duplicate() -> None:
    first, second = doc_of("first", "second").blocks
    duplicate = replace(second, id=first.id)
    doc = replace(doc_of("unused"), blocks=(first, duplicate))
    assert commands.covered_paragraphs(doc, _selection(first.id, 1, 0)) == (first,)
    assert commands.covered_paragraphs(doc, _selection("missing", 0, 1)) == ()
    assert commands.covered_paragraphs(doc, None) == ()


def test_same_block_covered_selection_preserves_range_fallback() -> None:
    doc = doc_of("first", "second", "third")
    first, second, third = doc.blocks
    selection = DocSelection(DocPosition(third.id, 0), DocPosition(first.id, 0))
    assert commands.covered_paragraphs(doc, selection) == (first, second, third)
