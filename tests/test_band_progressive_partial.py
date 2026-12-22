# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Progressive band-only edits should not republish an unchanged body."""

from dataclasses import replace

from test_layout_incremental import SECTION, base_doc, para, scratch

import solidwriting.layout.engine as engine_module


def test_band_only_progressive_does_not_refreeze_unchanged_body(monkeypatch) -> None:
    doc = replace(base_doc(), section=replace(SECTION, header=(para("before", "band"),)))
    engine = engine_module.create_layout_engine()
    before = engine.layout(doc)
    edited = replace(doc, section=replace(doc.section, header=(para("after!", "band", 1),)))
    original = engine_module._freeze_page
    calls = []

    def counted(page):
        calls.append(page.index)
        return original(page)

    monkeypatch.setattr(engine_module, "_freeze_page", counted)
    final = None
    partials = []
    for result in engine.layout_progressive(edited, slice_s=0.0001):
        if result is not None:
            final = result
        elif engine.pending_tree is not None:
            partials.append(engine.pending_tree)
    assert final is not None
    assert len(before.pages) > 2
    assert len(calls) < len(before.pages), calls
    assert not partials
    assert final == scratch(edited)


def test_band_and_body_edit_keeps_progressive_publication() -> None:
    doc = replace(base_doc(), section=replace(SECTION, header=(para("before", "band"),)))
    engine = engine_module.create_layout_engine()
    engine.layout(doc)
    edited = replace(
        doc,
        section=replace(doc.section, header=(para("after!", "band", 1),)),
        blocks=(para("changed body " * 50, "p0", 1),) + doc.blocks[1:],
    )
    final = None
    partials = []
    for result in engine.layout_progressive(edited, slice_s=0.0001):
        if result is not None:
            final = result
        elif engine.pending_tree is not None:
            partials.append(engine.pending_tree)
    assert partials
    assert final == scratch(edited)


def test_band_and_removed_last_block_keeps_progressive_publication() -> None:
    doc = replace(base_doc(), section=replace(SECTION, header=(para("before", "band"),)))
    engine = engine_module.create_layout_engine()
    engine.layout(doc)
    edited = replace(
        doc,
        section=replace(doc.section, header=(para("after!", "band", 1),)),
        blocks=doc.blocks[:-1],
    )
    final = None
    partials = []
    for result in engine.layout_progressive(edited, slice_s=0.0001):
        if result is not None:
            final = result
        elif engine.pending_tree is not None:
            partials.append(engine.pending_tree)
    assert partials
    assert final == scratch(edited)
