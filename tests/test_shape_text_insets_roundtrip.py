# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DrawingML text insets participate in layout and DOCX round trips."""

from dataclasses import replace

import pytest
from test_docx_rt_shapes import doc_of, first_shape, shape, txt_para

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import ShapeTextBody


@pytest.mark.parametrize(
    ("insets", "expected_left", "expected_top"),
    [((0.0, 0.0, 0.0, 0.0), 0.0, 0.0), ((4.0, None, 8.0, None), 4.0, 4.8)],
)
def test_shape_text_insets_roundtrip_and_layout(
    insets: tuple[float | None, float | None, float | None, float | None],
    expected_left: float,
    expected_top: float,
) -> None:
    body = ShapeTextBody(blocks=(txt_para("Text"),), vertical_anchor="t", insets_px=insets)
    doc = run_import(write_docx(doc_of(shape(text=body))).bytes).doc
    saved = first_shape(doc)
    assert saved.text is not None and saved.text.insets_px == insets
    placed = next(b for b in create_layout_engine().layout(doc).pages[0].blocks if b.shape)
    assert placed.shape is not None and placed.shape.text is not None
    assert placed.shape.text.offset_x == pytest.approx(expected_left)
    assert placed.shape.text.offset_y == pytest.approx(expected_top)


def test_shape_text_insets_edit_reflow_matches_fresh() -> None:
    box = shape(text=ShapeTextBody(blocks=(txt_para("Text"),), vertical_anchor="t"))
    doc = doc_of(box)
    engine = create_layout_engine()
    engine.layout(doc)
    assert box.text is not None
    changed = replace(doc, blocks=(replace(box, text=replace(box.text, insets_px=(0, 0, 0, 0))),))
    assert engine.layout(changed) == create_layout_engine().layout(changed)
    assert engine.layout(doc) == create_layout_engine().layout(doc)
