# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A content-cache hit retains unchanged fragments while rebinding others."""

from dataclasses import replace

from e2e_helpers import doc_of

from solidwriting.layout.engine import create_layout_engine


def test_rebind_cached_line_preserves_mixed_fragment_identity() -> None:
    paragraph = doc_of("text").blocks[0]
    engine = create_layout_engine()
    line = engine._get_lines(paragraph, 600.0)[0]
    same = line.fragments[0]
    other = replace(same, block_id="other", word_spacing_px=1.25)
    mixed = replace(line, fragments=(same, other), empty_offset=3)
    unchanged = replace(line, fragments=(same,))
    empty = replace(line, fragments=())
    key = (paragraph.revision, 600.0, paragraph.style, paragraph.runs, None)
    engine._lines_cache.clear()
    engine._lines_by_content[key] = (mixed, unchanged, empty)

    rebound = engine._get_lines(paragraph, 600.0)

    assert rebound[0] == replace(mixed, fragments=(same, replace(other, block_id=paragraph.id)))
    assert rebound[0].fragments[0] is same
    assert rebound[1] is unchanged
    assert rebound[2] is empty
