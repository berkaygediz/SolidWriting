# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Index inheritance must preserve first-occurrence and structural semantics."""

from dataclasses import replace

import pytest
from e2e_helpers import doc_of

from solidwriting.model import text
from solidwriting.model.document import ImageBlock, TableBlock, TableRow
from solidwriting.model.sample_doc import cell


@pytest.mark.parametrize("nested", [False, True])
def test_para_index_duplicate_replacement(nested: bool) -> None:
    first, second = doc_of("first", "second").blocks
    second = replace(second, id=first.id)
    if nested:
        inner = TableBlock(
            id="inner", revision=0, rows=(TableRow(cells=(replace(cell("x"), blocks=(first,)),)),)
        )
        outer = TableBlock(
            id="outer", revision=0, rows=(TableRow(cells=(replace(cell("x"), blocks=(inner,)),)),)
        )
        doc = replace(doc_of("body"), blocks=(outer, second))
    else:
        doc = replace(doc_of("body"), blocks=(first, second))
    assert text.paragraphs_of(doc) == (first, second)

    edited = replace(second, runs=doc_of("changed").blocks[0].runs)
    updated = text.replace_paragraph_at(doc, text.TopLocation(bi=1), edited)

    assert text.paragraphs_of(updated) == tuple(text.iter_paragraphs(updated)) == (first, edited)
    assert text.block_by_id(updated, first.id) == first


def test_para_index_shared_object_duplicate() -> None:
    paragraph = doc_of("same").blocks[0]
    doc = replace(doc_of("body"), blocks=(paragraph, paragraph))
    assert text.paragraphs_of(doc) == (paragraph, paragraph)
    edited = replace(paragraph, runs=doc_of("changed").blocks[0].runs)

    updated = text.replace_paragraph_at(doc, text.TopLocation(bi=1), edited)

    assert text.paragraphs_of(updated) == tuple(text.iter_paragraphs(updated)) == (
        paragraph,
        edited,
    )
    assert text.block_by_id(updated, paragraph.id) == paragraph


def test_para_index_unique_replacement_keeps_inheritance() -> None:
    paragraph = doc_of("same").blocks[0]
    doc = replace(doc_of("body"), blocks=(paragraph,))
    assert text.paragraphs_of(doc) == (paragraph,)
    parent_index = text._para_index_cache.get(doc)
    edited = replace(paragraph, runs=doc_of("changed").blocks[0].runs)

    updated = text.replace_paragraph_at(doc, text.TopLocation(bi=0), edited)

    child_index = text._para_index_cache.get(updated)
    assert child_index is not None and child_index.parent is parent_index
    assert text.paragraphs_of(updated) == (edited,)


def test_location_inheritance_nonparagraph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(text, "_loc_index_store", None)
    paragraph = doc_of("text").blocks[0]
    image = ImageBlock(
        id=paragraph.id, revision=0, src="", width_px=10, height_px=10, align="left"
    )
    doc = replace(doc_of("body"), blocks=(image,))
    assert text.locate_paragraph(doc, paragraph.id) is None

    updated = text.replace_paragraph_at(doc, text.TopLocation(bi=0), paragraph)

    assert text.locate_paragraph(updated, paragraph.id) == text.TopLocation(bi=0)
