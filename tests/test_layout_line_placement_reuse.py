# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Placed lines may share an unchanged immutable measured line."""

from e2e_helpers import doc_of

import solidwriting.layout.engine as engine_module


def test_placement_reuses_exact_matching_lines() -> None:
    doc = doc_of("One short line", "Another paragraph")
    engine = engine_module.create_layout_engine()
    tree = engine.layout(doc)
    placed = [block for page in tree.pages for block in page.blocks]

    for block in placed:
        measured = engine._lines_cache[block.block_id][2]
        assert block.lines[0].y == measured[0].y == 0
        assert block.lines[0] is measured[0]
    assert tree == engine_module.create_layout_engine().layout(doc)


def test_placement_rebases_differing_lines(monkeypatch) -> None:
    doc = doc_of("First line\vSecond line\vThird line")
    engine = engine_module.create_layout_engine()
    tree = engine.layout(doc)
    placed = [block for page in tree.pages for block in page.blocks]
    assert sum(len(block.lines) for block in placed) >= 3

    # The non-sharing path remains the baseline when schema safety is unknown.
    monkeypatch.setattr(engine_module, "_FAST_REBIND_FIELDS", False)
    reference = engine_module.create_layout_engine().layout(doc)
    assert tree == reference
