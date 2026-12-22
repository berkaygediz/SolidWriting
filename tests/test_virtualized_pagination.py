# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Stage 4 3-tier virtualized and convergence pagination."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageAnchor,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    TableBlock,
    TableCell,
    TableRow,
    TocEntry,
)
from solidwriting.model.ops import (
    ImagePropsPatch,
    SetImagePropsOp,
    SetShapePropsOp,
    ShapePropsPatch,
    apply_op,
)

CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=14.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#111111",
)
STYLE = ParaStyle(
    align="left",
    line_height=1.4,
    space_before_px=0.0,
    space_after_px=4.0,
    indent_first_line_px=0.0,
    indent_left_px=0.0,
)
SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=840.0,
    margin_px=PageMargins(top=48.0, right=48.0, bottom=48.0, left=48.0),
)


def _para(block_id: str, text: str = "body", **style: object) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=replace(STYLE, **style),
    )


def _anchor_image(block_id: str, *, behind: bool = False) -> ImageBlock:
    return ImageBlock(
        id=block_id,
        revision=0,
        src="synthetic",
        width_px=64.0,
        height_px=48.0,
        align="left",
        anchor=ImageAnchor(
            behind=behind,
            offset_x_px=24.0,
            offset_y_px=24.0,
            rel_from_h="page",
            rel_from_v="page",
        ),
    )


def _shape(block_id: str) -> ShapeBlock:
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=60.0,
        height_px=40.0,
        align="left",
    )


def test_wave4_image_and_shape_ops_emit_in_place_dirty_hints() -> None:
    """``setImageProps`` and ``setShapeProps`` emit ``in_place`` + ``dirty_block_indices``."""
    img_body = _anchor_image("img_body")
    shp_body = _shape("shp_body")
    img_cell = _anchor_image("img_cell")
    shp_cell = _shape("shp_cell")
    tbl = TableBlock(
        id="tbl0",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id="c0", blocks=(img_cell, shp_cell)),
                )
            ),
        ),
        col_fractions=(1.0,),
    )
    img_hdr = _anchor_image("img_hdr")
    shp_hdr = _shape("shp_hdr")
    doc = Document(
        section=replace(SECTION, header=(img_hdr, shp_hdr)),
        blocks=(_para("p0"), img_body, shp_body, tbl),
    )

    r_img = apply_op(
        doc,
        SetImagePropsOp(block_id="img_body", patch=ImagePropsPatch(width_px=90.0)),
    )
    assert r_img.in_place is True
    assert r_img.dirty_block_indices == (1,)

    r_shp = apply_op(
        doc,
        SetShapePropsOp(block_id="shp_body", patch=ShapePropsPatch(width_px=95.0)),
    )
    assert r_shp.in_place is True
    assert r_shp.dirty_block_indices == (2,)

    r_img_cell = apply_op(
        doc,
        SetImagePropsOp(block_id="img_cell", patch=ImagePropsPatch(rotation=15.0)),
    )
    assert r_img_cell.in_place is True
    assert r_img_cell.dirty_block_indices == (3,)

    r_shp_cell = apply_op(
        doc,
        SetShapePropsOp(block_id="shp_cell", patch=ShapePropsPatch(rotation=30.0)),
    )
    assert r_shp_cell.in_place is True
    assert r_shp_cell.dirty_block_indices == (3,)

    r_img_hdr = apply_op(
        doc,
        SetImagePropsOp(block_id="img_hdr", patch=ImagePropsPatch(width_px=80.0)),
    )
    assert r_img_hdr.in_place is False
    assert r_img_hdr.dirty_block_indices is None

    r_shp_hdr = apply_op(
        doc,
        SetShapePropsOp(block_id="shp_hdr", patch=ShapePropsPatch(width_px=80.0)),
    )
    assert r_shp_hdr.in_place is False
    assert r_shp_hdr.dirty_block_indices is None


def test_wave4_anchor_page_edit_reuses_prefix_and_matches_fresh_layout() -> None:
    """Editing after pages with anchored images reuses earlier pages and matches fresh."""
    blocks = []
    for p_idx in range(10):
        blocks.append(
            _para(f"h_{p_idx}", f"Page {p_idx}", page_break_before=p_idx > 0)
        )
        if p_idx in (2, 4, 7):
            blocks.append(_anchor_image(f"anc_{p_idx}", behind=(p_idx == 4)))
        blocks.append(_para(f"t_{p_idx}", f"Line on page {p_idx}"))

    doc = Document(section=SECTION, blocks=tuple(blocks))
    engine = create_layout_engine()
    base = engine.layout(doc)
    assert len(base.pages) == 10

    target_idx = len(blocks) - 1
    edited = list(blocks)
    old_last = edited[target_idx]
    assert isinstance(old_last, Paragraph)
    edited[target_idx] = replace(
        old_last,
        revision=1,
        runs=(Run(text="Updated final line after anchor pages", style=CHAR),),
    )
    updated = replace(doc, blocks=tuple(edited))

    inc = engine.layout(updated)
    fresh = create_layout_engine().layout(updated)
    assert inc == fresh
    # Page 2 has an anchor, yet it sits before the edited page and is reused verbatim.
    assert inc.pages[2].blocks is base.pages[2].blocks
    assert inc.pages[4].blocks is base.pages[4].blocks


def test_wave4_page_shift_convergence_add_and_remove_page_matches_fresh() -> None:
    """Page-shifted suffix splice handles +1, consecutive edit, and -1 bit-identically."""
    n_pages = 120
    blocks = []
    for p_idx in range(n_pages):
        blocks.append(
            _para(f"ch_{p_idx}", f"Chapter {p_idx}", page_break_before=p_idx > 0)
        )
        if p_idx in (5, 40, 90):
            blocks.append(_anchor_image(f"anc_{p_idx}", behind=(p_idx == 40)))
        blocks.append(_para(f"body_{p_idx}", f"Paragraph {p_idx}"))

    sec = replace(
        SECTION,
        header=(_para("hdr", "Doc {page}"),),
        footer=(_para("ftr", "Page {page} of {pages}"),),
    )
    doc0 = Document(section=sec, blocks=tuple(blocks))
    engine = create_layout_engine()
    base = engine.layout(doc0)
    assert len(base.pages) == n_pages

    # Step 1: add a page break on Page 1 -> +1 page shift (120 -> 121).
    b1 = list(blocks)
    lead_copy = _para("ch_0_extra", "Inserted Page 2", page_break_before=True)
    b1.insert(2, lead_copy)
    doc1 = replace(doc0, blocks=tuple(b1))
    inc1 = engine.layout(doc1)
    fresh1 = create_layout_engine().layout(doc1)
    assert len(inc1.pages) == n_pages + 1
    assert inc1 == fresh1
    assert inc1.pages[50].blocks is base.pages[49].blocks

    # Step 2: consecutive height-neutral edit on Page 2 using shifted artifacts.
    b2 = list(b1)
    b2[2] = replace(
        lead_copy,
        revision=1,
        runs=(Run(text="Edited Page 2 text", style=CHAR),),
    )
    doc2 = replace(doc1, blocks=tuple(b2))
    inc2 = engine.layout(doc2)
    fresh2 = create_layout_engine().layout(doc2)
    assert len(inc2.pages) == n_pages + 1
    assert inc2 == fresh2
    assert inc2.pages[50].blocks is inc1.pages[50].blocks

    # Step 3: remove the extra page -> -1 page shift (121 -> 120).
    inc3 = engine.layout(doc0)
    fresh3 = create_layout_engine().layout(doc0)
    assert len(inc3.pages) == n_pages
    assert inc3 == fresh3
    assert inc3.pages[49].blocks is inc2.pages[50].blocks


def test_wave4_page_shift_convergence_with_mirror_margins_and_toc() -> None:
    """Mirror-margin parity and TOC page numbers remain bit-identical across shifts."""
    # Part A: mirror margins allow even page deltas (+2) and stay exact on odd (+1).
    pages_count = 30
    blocks = [
        _para(f"mp_{i}", f"Mirror page {i}", page_break_before=i > 0)
        for i in range(pages_count)
    ]
    mirror_sec = replace(
        SECTION,
        margin_px=PageMargins(top=48.0, right=40.0, bottom=48.0, left=72.0),
    )
    mdoc0 = Document(section=mirror_sec, blocks=tuple(blocks), mirror_margins=True)
    eng_m = create_layout_engine()
    eng_m.layout(mdoc0)

    mdoc1 = replace(
        mdoc0,
        blocks=(
            blocks[0],
            _para("ins1", "Odd shift page", page_break_before=True),
            *blocks[1:],
        ),
    )
    minc1 = eng_m.layout(mdoc1)
    assert minc1 == create_layout_engine().layout(mdoc1)

    eng_m2 = create_layout_engine()
    mbase2 = eng_m2.layout(mdoc0)
    mdoc2 = replace(
        mdoc0,
        blocks=(
            blocks[0],
            _para("ins_a", "Even shift 1", page_break_before=True),
            _para("ins_b", "Even shift 2", page_break_before=True),
            *blocks[1:],
        ),
    )
    minc2 = eng_m2.layout(mdoc2)
    assert minc2 == create_layout_engine().layout(mdoc2)
    assert minc2.pages[20].blocks is mbase2.pages[18].blocks

    # Part B: TOC target page number updates accurately after a shifted splice.
    toc_blocks = [
        _para("toc_line", "Target chapter", toc_entry=TocEntry(target_id="h_last", level=1)),
    ]
    for i in range(1, 15):
        bid = "h_last" if i == 14 else f"sec_{i}"
        toc_blocks.append(_para(bid, f"Section {i}", page_break_before=True))
    tdoc0 = Document(
        section=SECTION,
        blocks=tuple(toc_blocks),
        toc_anchor_block_id="toc_line",
    )
    eng_toc = create_layout_engine()
    tbase = eng_toc.layout(tdoc0)
    assert tbase.pages[0].blocks[0].toc is not None
    assert tbase.pages[0].blocks[0].toc.num_text == "15"

    tdoc1 = replace(
        tdoc0,
        blocks=(
            toc_blocks[0],
            _para("extra_toc_shift", "Inserted page", page_break_before=True),
            *toc_blocks[1:],
        ),
    )
    tinc1 = eng_toc.layout(tdoc1)
    tfresh1 = create_layout_engine().layout(tdoc1)
    assert tinc1 == tfresh1
    assert tinc1.pages[0].blocks[0].toc is not None
    assert tinc1.pages[0].blocks[0].toc.num_text == "16"
