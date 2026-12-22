# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Content reuse must not leak paragraph identities between line boxes."""

from __future__ import annotations

import pytest
from e2e_helpers import doc_of

from solidwriting.layout.engine import create_layout_engine


@pytest.mark.parametrize("text", ["Identical text", "Astral 😀 and soft\vbreak"])
def test_content_cache_distinct_paragraphs_match_uncached(text: str) -> None:
    doc = doc_of(text, text)
    first, second = doc.blocks
    engine = create_layout_engine()
    first_lines = engine._get_lines(first, 600.0)
    assert engine._lines_by_content
    second_lines = engine._get_lines(second, 600.0)

    assert all(f.block_id == first.id for line in first_lines for f in line.fragments)
    assert all(f.block_id == second.id for line in second_lines for f in line.fragments)
    assert second_lines == create_layout_engine()._get_lines(second, 600.0)


def test_content_cache_rebinds_fragment_ids() -> None:
    doc = doc_of("Identical text", "Identical text")
    tree = create_layout_engine().layout(doc)
    placed = [block for page in tree.pages for block in page.blocks]
    assert len(placed) == 2
    assert all(
        fragment.block_id == block.block_id
        for block in placed
        for line in block.lines
        for fragment in line.fragments
    )


def test_content_cache_reset_invalidates_environment() -> None:
    engine = create_layout_engine()
    engine._get_lines(doc_of("Cached text").blocks[0], 600.0)
    assert engine._lines_by_content
    engine.reset()
    assert not engine._lines_by_content
