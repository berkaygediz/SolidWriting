# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for builder merge roundtrip."""

from __future__ import annotations

from collections.abc import Sequence

from solidwriting.formats.builder import CreateOptions, DocumentBuilder, PageSizeName
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import Block, Document
from solidwriting.model.merge import MergeOptions, merge_all, merge_documents
from solidwriting.model.sections import resolve_sections


def _part(heading: str, body: str, page_size: PageSizeName = "Letter") -> Document:
    """
    Same idSeed for every part → identical id spaces → maximal collisions for
    merge. ``page_size`` lets a part carry distinct page GEOMETRY so the section
    seam between parts is MATERIAL: the importer intentionally flows a
    same-page-size ("footer only") break, and materializes one that changes page
    size/columns/numbering, so a distinct page size keeps the section boundary
    observable through re-import.
    """
    return (
        DocumentBuilder.create(CreateOptions(id_seed="rt", page_size=page_size))
        .paragraph(heading)
        .with_style("Heading1")
        .paragraph(body)
        .footnote(f"{heading} footnote")
        .paragraph("See ")
        .bookmark("intro", "the intro")
        .build()
    )


def _text_of_doc(blocks: Sequence[Block]) -> str:
    return "\n".join("".join(r.text for r in b.runs) for b in blocks if b.kind == "paragraph")




def test_merges_two_colliding_parts_and_survives_export_re_import() -> None:
    """
    "merges two colliding parts and survives export → re-import"
    """
    install_measure_host()
    a = _part("Part A", "Alpha body.", "Letter")
    b = _part("Part B", "Beta body.", "A4")

    result = merge_documents(a, b, MergeOptions(section_break="nextPage"))
    merged, warnings = result.doc, result.warnings

    # Pre-export invariants: both parts present, ids disjoint, collisions handled.
    ids = [x.id for x in merged.blocks]
    assert len(set(ids)) == len(ids)
    assert len(merged.footnotes or {}) == 2
    assert len(merged.bookmarks or {}) == 2  # intro + intro__2
    assert any(w.code == "bookmark-renamed" for w in warnings)
    # The seam split the document into two sections.
    assert len(resolve_sections(merged)) == 2

    # Round-trip through the real exporter + importer.
    back = run_import(run_export(merged, "docx").bytes).doc

    text = _text_of_doc(back.blocks)
    assert "Part A" in text
    assert "Part B" in text
    assert "Alpha body." in text
    assert "Beta body." in text
    # Both footnotes and both bookmarks survive the round-trip.
    assert len(back.footnotes or {}) >= 2
    assert len(back.bookmarks or {}) >= 2
    # The section break persists (≥2 sections after re-import).
    assert len(resolve_sections(back)) >= 2


def test_merge_all_folds_three_parts_into_one_document_that_round_trips() -> None:
    """
    "mergeAll folds three parts into one document that round-trips"
    """
    install_measure_host()
    docs = [_part("Part A", "A."), _part("Part B", "B."), _part("Part C", "C.")]
    merged = merge_all(docs, MergeOptions(section_break="nextPage")).doc

    assert len(resolve_sections(merged)) == 3

    back = run_import(run_export(merged, "docx").bytes).doc
    text = _text_of_doc(back.blocks)
    for h in ("Part A", "Part B", "Part C"):
        assert h in text
    assert len(back.footnotes or {}) >= 3
