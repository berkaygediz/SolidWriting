# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Axis-aligned group members and shape positions in page bands."""

import pytest
from test_docx_rt_shapes import SECTION, doc_of, first_shape, shape
from test_engine import doc_of as band_doc
from test_engine import layout, para
from test_export_pdf_shape_rotated_text import _RecordingDoc

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.formats.pdf.paint_block import PaintCtx, paint_placed_shape_pdf
from solidwriting.layout.layout_tree import PlacedShape
from solidwriting.model.document import ImageAnchor, ShapeGeometry, ShapeGroup, ShapeGroupChild


def test_group_axis_lines_round_trip() -> None:
    rects = ((40, 0), (0, 30))
    members = tuple(
        ShapeGroupChild(
            x_px=10 * i,
            y_px=5 * i,
            shape=shape(geometry=ShapeGeometry(preset="line"), width_px=w, height_px=h),
        )
        for i, (w, h) in enumerate(rects)
    )
    group = shape(group=ShapeGroup(
        children=members, child_offset_x_px=0, child_offset_y_px=0,
        child_extent_x_px=220, child_extent_y_px=90,
    ))
    result = run_import(write_docx(doc_of(group)).bytes)
    imported = first_shape(result.doc).group
    assert imported is not None
    assert len(imported.children) == 2
    assert not any(w.code == "shape-group-child-unsized" for w in result.warnings)
    for actual, expected in zip(imported.children, members, strict=True):
        assert actual.shape.geometry.preset == "line"
        assert (actual.x_px, actual.y_px) == (expected.x_px, expected.y_px)
        assert (actual.shape.width_px, actual.shape.height_px) == (
            expected.shape.width_px, expected.shape.height_px,
        )
    placed = layout(result.doc).pages[0].blocks[0].shape
    assert placed is not None and placed.children is not None
    assert tuple((c.shape.width, c.shape.height) for c in placed.children) == rects


@pytest.mark.parametrize("band", ["header", "footer"])
def test_band_column_paragraph_shape_offsets(band: str) -> None:
    prefix, suffix = para("Before"), para("After")
    anchor = ImageAnchor(
        behind=True, offset_x_px=-7, offset_y_px=23,
        rel_from_h="column", rel_from_v="paragraph",
    )
    drawing = shape(anchor=anchor, align="right")
    body = para("Body")
    reference = getattr(layout(band_doc(body, **{band: (prefix, suffix)})).pages[0], band)
    placed = getattr(
        layout(band_doc(body, **{band: (prefix, drawing, suffix)})).pages[0], band,
    )
    assert placed[1].shape is not None and placed[1].shape.behind
    assert placed[1].x == pytest.approx(SECTION.margin_px.left - 7)
    assert placed[1].y == pytest.approx(reference[1].y - suffix.style.space_before_px + 23)
    assert placed[2].y == reference[1].y


def test_empty_shape_group_pdf_does_not_paint() -> None:
    doc = _RecordingDoc()
    ctx = PaintCtx(doc=doc, font=lambda *_: "", image=lambda _: b"", warn=lambda *_: None)
    paint_placed_shape_pdf(
        ctx, PlacedShape(preset="rect", width=100, height=50, children=()), 0, 0,
    )
    assert doc.ops == []
