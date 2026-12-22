# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Incremental-flow correctness: engine reuse must equal a scratch layout.

Scenarios: repeat pass (all-same adoption), a mid-document edit
(prefix restore + suffix jump), an early edit that changes pagination
(full re-flow after restore), list paragraphs (the numbering-key
skip must not change markers), and margin-band edits (the band-blind
section gate must re-render fresh header/footer content on adopted
pages - edit, add, and removal)."""

from __future__ import annotations

from dataclasses import replace

import solidwriting.layout.engine as engine_module
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.lists import default_list_definition

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=4,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def para(
    text: str,
    block_id: str,
    revision: int = 0,
    *,
    list_level: int | None = None,
) -> Paragraph:
    style = (
        replace(PARA, list=ParaListRef(list_id="numbers", level=list_level))
        if list_level is not None
        else PARA
    )
    return Paragraph(
        id=block_id,
        revision=revision,
        runs=(Run(text=text, style=CHAR),),
        style=style,
    )


def doc_of(*blocks: Block) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def base_doc() -> Document:
    """~3 pages of paragraphs; a few list items exercise the markers path."""
    blocks: list[Block] = []
    for i in range(45):
        if i % 10 == 3:
            blocks.append(para(f"item {i} " + "lorem " * 12, f"p{i}", list_level=0))
        else:
            blocks.append(para(f"paragraph {i} " + "x" * 100, f"p{i}"))
    return doc_of(*blocks)


def scratch(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def test_repeat_pass_adopts_the_prior_pass_unchanged():
    """A second layout of the identical document matches a scratch layout."""
    d = base_doc()
    engine = create_layout_engine()
    first = engine.layout(d)
    again = engine.layout(d)
    assert again == first
    assert again == scratch(d)


def test_mid_document_edit_matches_a_scratch_layout():
    """Editing one paragraph mid-doc: prefix restore + suffix jump stays exact."""
    d = base_doc()
    engine = create_layout_engine()
    engine.layout(d)  # seed the artifacts
    edited = replace(
        d,
        blocks=d.blocks[:20]
        + (para("edited middle " + "y" * 120, "p20", revision=1),)
        + d.blocks[21:],
    )
    incremental = engine.layout(edited)
    assert incremental == scratch(edited)


def test_appending_blocks_after_layout_matches_a_fresh_scratch_layout():
    """A structural append preserves the old flow without changing output."""
    d = base_doc()
    engine = create_layout_engine()
    first = engine.layout(d)
    appended = tuple(
        para(f"appended paragraph {i} " + "tail " * 24, f"tail{i}")
        for i in range(45)
    )
    edited = replace(d, blocks=d.blocks + appended)

    incremental = engine.layout(edited)

    assert len(incremental.pages) > len(first.pages)
    assert incremental == scratch(edited)


def test_early_edit_that_shifts_pagination_matches_a_scratch_layout():
    """Growing an early paragraph changes every page break after it."""
    d = base_doc()
    engine = create_layout_engine()
    engine.layout(d)
    edited = replace(d, blocks=(para("much longer " + "z" * 900, "p0", revision=1),) + d.blocks[1:])
    incremental = engine.layout(edited)
    assert incremental == scratch(edited)


def test_list_numbering_reuse_matches_a_scratch_layout():
    """The numbering-key skip must publish the same markers as a full walk."""
    d = replace(base_doc(), lists={"numbers": default_list_definition("decimal")})
    engine = create_layout_engine()
    first = engine.layout(d)
    assert first == scratch(d)
    again = engine.layout(d)  # numbering-key skip path
    assert again == first
    edited = replace(
        d,
        blocks=d.blocks[:5]
        + (para("one more item", "p5", revision=1, list_level=0),)
        + d.blocks[6:],
    )
    incremental = engine.layout(edited)  # revision bump -> full numbering re-walk
    assert incremental == scratch(edited)


def test_band_edit_matches_a_scratch_layout():
    """A header keystroke rebuilds SectionProps (band-blind gate stays live).

    The reuse path re-bases the prior checkpoints onto the CURRENT props and
    the finalize pass re-renders every page's band - adopted pages must carry
    FRESH band content, byte-identical to a scratch layout.
    """
    d = replace(base_doc(), section=replace(SECTION, header=(para("band title", "b0"),)))
    engine = create_layout_engine()
    first = engine.layout(d)
    assert first == scratch(d)
    edited = replace(
        d,
        section=replace(
            d.section,
            header=(para("band title edited " + "w" * 40, "b0", revision=1),),
        ),
    )
    incremental = engine.layout(edited)
    assert incremental == scratch(edited)


def test_band_add_matches_a_scratch_layout():
    """Gaining a band changes the content box (or not) - either path equals scratch."""
    d = base_doc()
    engine = create_layout_engine()
    engine.layout(d)
    edited = replace(
        d, section=replace(SECTION, header=(para("new header", "b0"),))
    )
    assert engine.layout(edited) == scratch(edited)


def test_band_removal_matches_a_scratch_layout():
    """Deleting every band block: adopted pages must DROP the stale render.

    The section gate is band-blind, so removal alone does not invalidate the
    flow reuse - without the else-clear in the finalize band loop the adopted
    pages would keep the prior pass's header/footer.
    """
    d = replace(base_doc(), section=replace(SECTION, header=(para("band title", "b0"),)))
    engine = create_layout_engine()
    engine.layout(d)
    edited = replace(d, section=replace(SECTION, header=()))
    incremental = engine.layout(edited)
    assert incremental == scratch(edited)
    assert all(pg.header is None for pg in incremental.pages)


def test_a_huge_document_drops_the_id_line_cache(monkeypatch):
    """The id line cache is overhead once the tree owns the lines.

    At 64k pages the cache held 655k entries / 128MB after a completed pass.
    Above the threshold the pass must leave it empty; the next edit still
    re-breaks its own paragraph and matches a scratch layout.
    """
    d = base_doc()
    engine = create_layout_engine()
    monkeypatch.setattr(engine_module, "_LINES_CACHE_DROP_BLOCKS", 1)
    engine.layout(d)
    assert engine._lines_cache == {}
    edited = replace(
        d,
        blocks=(para("changed after the drop", "p0", revision=1),) + d.blocks[1:],
    )
    assert engine.layout(edited) == scratch(edited)


def test_a_cold_progressive_pass_skips_touched_tracking_until_caches_exist():
    """A cold pass has no entries to prune, so it must not accumulate touched ids.

    A later pass with populated caches still tracks and prunes stale entries.
    """
    d = base_doc()
    engine = create_layout_engine()
    cold = engine.layout_progressive(d, slice_s=1e-9)
    assert next(cold) is None
    assert engine._touched is None
    cold_tree = None
    for item in cold:
        if item is not None:
            cold_tree = item
    assert cold_tree == scratch(d)

    warm = engine.layout_progressive(d, slice_s=1e-9)
    assert next(warm) is None
    assert isinstance(engine._touched, set)
    warm.close()
    assert engine._touched is None
