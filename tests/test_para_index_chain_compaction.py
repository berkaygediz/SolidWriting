# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Same-id paragraph replacements must not retain an unbounded index chain."""

from dataclasses import replace

from e2e_helpers import doc_of

from solidwriting.model import text
from solidwriting.model.document import Document


def test_same_id_replacement_chain_compacts_after_bounded_depth() -> None:
    doc = doc_of("before", "target", "after")
    target_id = doc.blocks[1].id
    assert text.block_by_id(doc, target_id) is doc.blocks[1]
    original = doc
    middle: Document | None = None
    current = doc
    compact_depth = text._PARA_INDEX_CHAIN_COMPACT_DEPTH

    for step in range(compact_depth):
        paragraph = text.block_by_id(current, target_id)
        assert paragraph is not None
        updated = replace(
            paragraph,
            revision=paragraph.revision + 1,
            runs=(replace(paragraph.runs[0], text=f"target version {step + 1}"),),
        )
        current = text.replace_paragraph_at(
            current, text.TopLocation(bi=1), updated
        )
        if step == compact_depth // 2 - 1:
            middle = current

    index = text._para_index_cache.get(current)
    assert index is not None
    assert index.paragraphs == current.blocks
    assert index.parent is None
    assert index.chain_depth == 0
    assert text.paragraphs_of(current) == tuple(text.iter_paragraphs(current))
    assert text.block_index_of(current, target_id) == 1
    assert text.block_by_id(current, target_id) is current.blocks[1]

    # Compaction belongs to the new snapshot; older snapshots keep their own
    # paragraph answers and are not rewritten underneath undo/history users.
    assert text.block_by_id(original, target_id) is original.blocks[1]
    assert middle is not None
    assert text.block_by_id(middle, target_id) is middle.blocks[1]
