# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Paragraph spacing in page bands and shape text flows."""

from dataclasses import replace

import pytest
from test_docx_rt_shapes import shape
from test_engine import doc_of, image, para, table_with_cell_blocks

from solidwriting.layout.engine import _layout_band, create_layout_engine
from solidwriting.layout.prepare_cache import PrepareCache
from solidwriting.model.document import ShapeGroup, ShapeGroupChild, ShapeTextBody


def _paragraphs(contextual: bool = False):
    style = {
        "space_before_px": 16 / 3,
        "space_after_px": 16 / 3,
        "contextual_spacing": contextual,
        "named_style": "Band",
    }
    return para("first", style), para("second", style)


def _gap(blocks):
    first, second = blocks
    return second.y - first.y - sum(line.height for line in first.lines)


@pytest.mark.parametrize("leading_text", ["first", ""])
def test_measured_footer_reserves_leading_spacing_and_blank_rows(leading_text: str) -> None:
    def content_bottom(before: float) -> float:
        footer = (
            para(leading_text, {"space_before_px": before}),
            para("second"),
        )
        doc = doc_of(para("body"), footer=footer, footer_distance_px=200)
        return create_layout_engine().layout(doc).pages[0].content_bottom_px

    assert content_bottom(0) - content_bottom(16) == pytest.approx(16)


@pytest.mark.parametrize("band_name", ["header", "footer"])
@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("contextual", [False, True])
def test_measured_band_spacing_matches_collapsed_or_contextual_gap(
    band_name: str, legacy: bool, contextual: bool
) -> None:
    first, second = _paragraphs(contextual)
    doc = doc_of(para("body"), **{band_name: (first, second)})
    doc = replace(doc, compat_do_not_use_html_paragraph_auto_spacing=legacy)
    page = create_layout_engine().layout(doc).pages[0]
    blocks = getattr(page, band_name)
    assert blocks is not None
    expected = 0 if contextual else (32 / 3 if legacy else 16 / 3)
    assert _gap(blocks) == pytest.approx(expected)


@pytest.mark.parametrize("location", ["body", "footer", "nested_table", "group"])
def test_measured_band_spacing_shape_flows_follow_document_flag(location: str) -> None:
    first, second = _paragraphs()
    leaf = shape(text=ShapeTextBody(blocks=(first, second), vertical_anchor="t"))
    if location == "group":
        group = ShapeGroup((ShapeGroupChild(0, 0, leaf),), 0, 0, 220, 90)
        leaf_container = shape(group=group)
    else:
        leaf_container = leaf
    if location == "nested_table":
        container = table_with_cell_blocks(table_with_cell_blocks(leaf_container))
    else:
        container = leaf_container
    if location == "footer":
        doc = doc_of(para("body"), footer=(container,))
    else:
        doc = doc_of(container)
    gaps = []
    for legacy in (False, True):
        variant = replace(doc, compat_do_not_use_html_paragraph_auto_spacing=legacy)
        page = create_layout_engine().layout(variant).pages[0]
        placed = page.footer[0] if location == "footer" else page.blocks[0]
        if location == "nested_table":
            assert placed.table is not None
            placed = placed.table.rows[0].cells[0].blocks[0]
            assert placed.table is not None
            placed = placed.table.rows[0].cells[0].blocks[0]
        assert placed.shape is not None
        placed_shape = placed.shape
        if location == "group":
            placed_shape = placed_shape.children[0].shape
        assert placed_shape.text is not None
        gaps.append(_gap(placed_shape.text.blocks))
    assert gaps == pytest.approx([16 / 3, 32 / 3])


def test_measured_band_spacing_cached_and_interleaved_progressive_flag_flips() -> None:
    first, second = _paragraphs()
    doc = doc_of(para("body"), footer=(first, second))
    legacy = replace(doc, compat_do_not_use_html_paragraph_auto_spacing=True)
    engine = create_layout_engine()
    for variant in (doc, legacy, doc):
        actual = engine.layout(variant)
        fresh = create_layout_engine().layout(variant)
        assert actual.pages[0].footer == fresh.pages[0].footer

    streams = [
        create_layout_engine().layout_progressive(variant, slice_s=1e-9)
        for variant in (doc, legacy)
    ]
    all_streams = streams[:]
    finished = [None, None]
    while streams:
        for stream in streams[:]:
            try:
                result = next(stream)
            except StopIteration:
                streams.remove(stream)
                continue
            if result is not None:
                index = all_streams.index(stream)
                finished[index] = result
    for result, variant in zip(finished, (doc, legacy), strict=True):
        assert result is not None
        assert result.pages[0].footer == create_layout_engine().layout(variant).pages[0].footer


def test_measured_band_spacing_atomic_neighbour_breaks_collapse() -> None:
    first, second = _paragraphs()
    band = _layout_band((first, image(10, 10), second), 300, 0, 1, 1, PrepareCache(), True)
    assert band.placed[1].y - band.placed[0].y - band.placed[0].lines[0].height == pytest.approx(
        16 / 3
    )
    assert band.placed[2].y - band.placed[1].y - 10 == pytest.approx(16 / 3)


@pytest.mark.parametrize("field", ["plain", "Page {page}"])
def test_measured_band_spacing_cache_keys_include_compatibility(field: str) -> None:
    first, second = _paragraphs()
    first = replace(first, runs=(replace(first.runs[0], text=field),))
    blocks = (first, second)
    engine = create_layout_engine()
    results = [
        engine._get_band_layout(blocks, 300, 0, 1, 1, PrepareCache(), False, None, flag)
        for flag in (False, True, False)
    ]
    assert [_gap(result.placed) for result in results] == pytest.approx(
        [16 / 3, 32 / 3, 16 / 3]
    )


def test_measured_band_spacing_header_probe_matches_legacy_geometry() -> None:
    first, second = _paragraphs()
    # A tall header pushes the body, exposing the preliminary band measurement.
    doc = doc_of(para("body"), header=(first, second), header_distance_px=90)
    modern = create_layout_engine().layout(doc)
    legacy_doc = replace(doc, compat_do_not_use_html_paragraph_auto_spacing=True)
    legacy = create_layout_engine().layout(legacy_doc)
    assert legacy.pages[0].blocks[0].y == pytest.approx(
        modern.pages[0].blocks[0].y + 16 / 3
    )
