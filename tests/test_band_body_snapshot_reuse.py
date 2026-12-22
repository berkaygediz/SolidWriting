# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Band-only changes must preserve body layout while reusing frozen blocks."""

from dataclasses import replace

import pytest
from test_layout_incremental import SECTION, base_doc, para, scratch

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import LineNumbering, TocEntry


@pytest.mark.parametrize("band", ["header", "footer"])
def test_band_reuses_unchanged_body_snapshots(band: str) -> None:
    doc = replace(base_doc(), section=replace(SECTION, **{band: (para("before", "band"),)}))
    engine = create_layout_engine()
    before = engine.layout(doc)
    edited = replace(
        doc,
        section=replace(doc.section, **{band: (para("after!", "band", revision=1),)}),
    )
    after = engine.layout(edited)
    assert after == scratch(edited)
    assert len(after.pages) > 1
    # The flow keeps its first page as a live boundary; later pages are adopted.
    assert all(
        old.blocks is new.blocks
        for old, new in zip(before.pages[1:], after.pages[1:], strict=True)
    )


def test_band_and_body_edit_match_fresh_layout() -> None:
    doc = replace(base_doc(), section=replace(SECTION, header=(para("before", "band"),)))
    engine = create_layout_engine()
    engine.layout(doc)
    edited = replace(
        doc,
        section=replace(doc.section, header=(para("after!", "band", revision=1),)),
        blocks=(para("body changed " * 50, "p0", revision=1),) + doc.blocks[1:],
    )
    assert engine.layout(edited) == scratch(edited)


def test_band_fields_match_fresh_layout_after_edit() -> None:
    doc = replace(base_doc(), section=replace(SECTION, footer=(para("{page}/{pages}", "band"),)))
    engine = create_layout_engine()
    engine.layout(doc)
    edited = replace(
        doc,
        section=replace(doc.section, footer=(para("Page {page}/{pages}", "band", revision=1),)),
    )
    assert engine.layout(edited) == scratch(edited)


def _doc_with_toc():
    base = base_doc()
    entry = base.blocks[0]
    entry = replace(entry, style=replace(entry.style, toc_entry=TocEntry(target_id="p39", level=1)))
    return replace(
        base,
        section=replace(SECTION, header=(para("before", "band"),)),
        blocks=(entry,) + base.blocks[1:],
    )


def test_band_snapshot_reuse_preserves_toc_decor() -> None:
    doc = _doc_with_toc()
    engine = create_layout_engine()
    before = engine.layout(doc)
    edited = replace(doc, section=replace(doc.section, header=(para("after!", "band", 1),)))
    after = engine.layout(edited)
    assert after == scratch(edited)
    assert all(
        old.blocks is new.blocks
        for old, new in zip(before.pages[1:], after.pages[1:], strict=True)
    )


def test_band_snapshot_reuse_falls_back_when_toc_changes() -> None:
    doc = _doc_with_toc()
    engine = create_layout_engine()
    engine.layout(doc)
    edited = replace(
        doc,
        section=replace(doc.section, header=(para("after!", "band", 1),)),
        blocks=doc.blocks[:10] + (para("longer body " * 200, "p10", 1),) + doc.blocks[11:],
    )
    assert engine.layout(edited) == scratch(edited)


@pytest.mark.parametrize(
    "extra", [{"line_numbering": LineNumbering(restart="continuous")}, {"valign": "bottom"}]
)
def test_band_reuse_falls_back_for_page_postprocessing(extra: dict) -> None:
    doc = replace(
        base_doc(),
        section=replace(SECTION, header=(para("before", "band"),), **extra),
    )
    engine = create_layout_engine()
    before = engine.layout(doc)
    edited = replace(doc, section=replace(doc.section, header=(para("after!", "band", 1),)))
    after = engine.layout(edited)
    assert after == scratch(edited)
    assert all(
        old.blocks is not new.blocks
        for old, new in zip(before.pages, after.pages, strict=True)
    )
