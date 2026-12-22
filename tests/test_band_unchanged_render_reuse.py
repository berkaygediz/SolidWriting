# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Unchanged bands can reuse their previous per-page field rendering."""

from dataclasses import replace

import pytest
from test_layout_incremental import SECTION, base_doc, para

import solidwriting.layout.engine as engine_module


@pytest.mark.parametrize("raw", [False, True])
@pytest.mark.parametrize("editing", ["header", "footer"])
def test_unchanged_band_uses_frozen_render(monkeypatch, raw: bool, editing: str) -> None:
    unchanged = "footer" if editing == "header" else "header"
    doc = replace(
        base_doc(),
        section=replace(
            SECTION,
            **{
                editing: (para("before", editing),),
                unchanged: (para("Page {page}/{pages}", unchanged),),
            },
        ),
    )
    engine = engine_module.create_layout_engine()
    before = engine.layout(doc)
    edited = replace(
        doc, section=replace(doc.section, **{editing: (para("after!", editing, 1),)})
    )
    options = engine_module.LayoutOptions(raw_band=editing) if raw else None
    expected = engine_module.create_layout_engine().layout(edited, options=options)
    original = engine_module._patch_band_template
    calls = []

    def counted(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(engine_module, "_patch_band_template", counted)
    after = engine.layout(edited, options=options)
    assert len(before.pages) > 2
    assert after == expected
    if raw:
        # Raw-band layout intentionally bypasses the flow-artifact cache.
        assert len(calls) == len(before.pages)
    else:
        assert len(calls) < len(before.pages)


def test_unchanged_volatile_band_recomputed(monkeypatch) -> None:
    doc = replace(
        base_doc(),
        section=replace(
            SECTION,
            header=(para("before", "header"),),
            footer=(para("{time}", "footer"),),
        ),
    )
    engine = engine_module.create_layout_engine()
    before = engine.layout(doc)
    edited = replace(doc, section=replace(doc.section, header=(para("after!", "header", 1),)))
    original = engine_module._layout_band
    calls = []

    def counted(blocks, *args, **kwargs):
        if blocks is doc.section.footer:
            calls.append(1)
        return original(blocks, *args, **kwargs)

    monkeypatch.setattr(engine_module, "_layout_band", counted)
    engine.layout(edited)
    assert len(calls) >= len(before.pages)


def test_band_reuse_handles_raw_mode_transitions() -> None:
    doc = replace(
        base_doc(),
        section=replace(
            SECTION,
            header=(para("Header {page}", "header"),),
            footer=(para("Footer {page}/{pages}", "footer"),),
        ),
    )
    engine = engine_module.create_layout_engine()
    engine.layout(doc)
    for revision, raw in enumerate(("header", "footer", "header"), 1):
        doc = replace(
            doc,
            section=replace(
                doc.section, header=(para(f"Header {revision} {{page}}", "header", revision),)
            ),
        )
        options = engine_module.LayoutOptions(raw_band=raw)
        expected = engine_module.create_layout_engine().layout(doc, options=options)
        assert engine.layout(doc, options=options) == expected


def test_band_reuse_recalculates_changed_story() -> None:
    doc = replace(
        base_doc(),
        section=replace(
            SECTION, header=(para("before", "header"),), footer=(para("old", "footer"),)
        ),
    )
    engine = engine_module.create_layout_engine()
    engine.layout(doc)
    doc = replace(
        doc,
        section=replace(
            doc.section,
            header=(para("after!", "header", 1),),
            footer=(para("new {page}", "footer", 1),),
        ),
    )
    assert engine.layout(doc) == engine_module.create_layout_engine().layout(doc)


def test_band_reuse_handles_numbering_changes() -> None:
    doc = replace(
        base_doc(),
        section=replace(
            SECTION, header=(para("before", "header"),), footer=(para("{page}", "footer"),)
        ),
    )
    engine = engine_module.create_layout_engine()
    engine.layout(doc)
    doc = replace(
        doc,
        section=replace(doc.section, header=(para("after!", "header", 1),), page_number_start=10),
    )
    assert engine.layout(doc) == engine_module.create_layout_engine().layout(doc)
