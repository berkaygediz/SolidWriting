# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Page-field definition changes must invalidate cached page results."""

from dataclasses import replace

import pytest
from test_engine import CHAR, PARA, doc_of, table

from solidwriting.formats.export_pages import resolve_page_refs
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    BookmarkRange,
    FieldDef,
    FieldSpecNumPages,
    FieldSpecPage,
    FieldSpecPageRef,
    Paragraph,
    Run,
    TableCell,
)
from solidwriting.model.position import DocPosition


@pytest.mark.parametrize("inside_table", [False, True])
@pytest.mark.parametrize("field_kind", ["PAGE", "NUMPAGES"])
@pytest.mark.parametrize("initially_active", [False, True])
def test_page_field_cache_tracks_definition_changes(
    inside_table: bool, field_kind: str, initially_active: bool
) -> None:
    para = Paragraph(
        id="field-para",
        revision=0,
        runs=(Run(text="{page}" if field_kind == "PAGE" else "{pages}",
                  style=replace(CHAR, field_id="field")),),
        style=PARA,
    )
    block = table(((TableCell(id="field-cell", blocks=(para,)),),), (1,)) if inside_table else para
    spec = FieldSpecPage() if field_kind == "PAGE" else FieldSpecNumPages()
    active = {"field": FieldDef(kind="builtin", id="field", instruction=field_kind,
                                name=field_kind, spec=spec)}
    original = replace(doc_of(block), fields=active if initially_active else {})
    changed = replace(original, fields={} if initially_active else active)
    engine = create_layout_engine()
    engine.layout(original)
    incremental = engine.layout(changed)
    assert incremental == create_layout_engine().layout(changed)
    restored = engine.layout(original)
    assert restored == create_layout_engine().layout(original)


def test_unchanged_page_field_membership_preserves_cache() -> None:
    para = Paragraph(
        id="field-cache-para", revision=0,
        runs=(Run(text="{page}", style=replace(CHAR, field_id="field")),),
        style=PARA,
    )
    definition = FieldDef(kind="builtin", id="field", instruction="PAGE", name="PAGE",
                          spec=FieldSpecPage())
    doc = replace(doc_of(para), fields={"field": definition})
    engine = create_layout_engine()
    engine.layout(doc)
    cached = engine._lines_cache[para.id][2]
    changed = replace(doc, fields={"field": replace(definition, dirty=True)})
    assert engine.layout(changed) == create_layout_engine().layout(changed)
    assert engine._lines_cache[para.id][2] is cached


def test_refreshing_a_page_reference_moves_the_revision_so_a_reused_engine_remeasures() -> None:
    """A rewritten PAGEREF result must not come back from the line cache.

    The export path lays the document out, rewrites stale page references and lays
    it out again. Reusing one engine for the second pass is only sound when the
    rewritten blocks carry a new revision: the line cache is keyed by
    ``(id, revision)``, and a rewrite that kept the old revision would return the
    lines measured for the stale number.
    """
    target = Paragraph(
        id="page-ref-target",
        revision=0,
        runs=(Run(text="Target heading", style=CHAR),),
        style=PARA,
    )
    ref = Paragraph(
        id="page-ref-field",
        revision=0,
        runs=(
            Run(text="see page ", style=CHAR),
            Run(text="999", style=replace(CHAR, field_id="page-ref")),
        ),
        style=PARA,
    )
    field = FieldDef(
        kind="builtin",
        id="page-ref",
        instruction="PAGEREF mark \\h",
        name="PAGEREF",
        spec=FieldSpecPageRef(bookmark="mark"),
    )
    doc = replace(
        doc_of(ref, target),
        fields={"page-ref": field},
        bookmarks={
            "mark": BookmarkRange(
                start=DocPosition(block_id="page-ref-target", offset=0),
                end=DocPosition(block_id="page-ref-target", offset=0),
            )
        },
    )

    engine = create_layout_engine()
    first = engine.layout(doc)
    refreshed = resolve_page_refs(doc, first)
    assert refreshed is not None

    rewritten = next(b for b in refreshed.blocks if b.id == "page-ref-field")
    assert rewritten.revision == ref.revision + 1

    reused = engine.layout(refreshed)
    assert reused == create_layout_engine().layout(refreshed)
    placed = next(b for page in reused.pages for b in page.blocks if b.block_id == ref.id)
    text = "".join(f.text for line in placed.lines for f in line.fragments)
    assert text.replace(" ", "") == "seepage1"
