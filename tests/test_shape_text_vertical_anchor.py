# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DrawingML text box alignment survives import, layout and export."""

from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest
from test_docx_rt_shapes import doc_of, first_shape, shape, txt_para

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import ShapeTextBody


@pytest.mark.parametrize("anchor", ["t", "ctr", "b"])
def test_shape_text_anchor_roundtrip_and_layout(anchor: str) -> None:
    body = ShapeTextBody(blocks=(txt_para("Anchor"),), vertical_anchor=anchor)  # type: ignore[arg-type]
    original = doc_of(shape(text=body))
    exported = write_docx(original).bytes
    imported = run_import(exported).doc
    saved = first_shape(imported)
    assert saved.text is not None
    assert saved.text.vertical_anchor == anchor
    laid_out = create_layout_engine().layout(imported)
    placed = next(b for b in laid_out.pages[0].blocks if b.shape is not None)
    assert placed.shape is not None and placed.shape.text is not None
    offset = placed.shape.text.offset_y
    if anchor == "t":
        assert offset == pytest.approx(4.8)
    else:
        assert offset > 4.8


def test_shape_text_anchor_default_is_top_on_import() -> None:
    source = write_docx(doc_of(shape(text=ShapeTextBody(blocks=(txt_para("Anchor"),))))).bytes
    rebuilt = BytesIO()
    with ZipFile(BytesIO(source)) as inp, ZipFile(rebuilt, "w") as out:
        for item in inp.infolist():
            data = inp.read(item.filename)
            if item.filename == "word/document.xml":
                assert b'anchor="ctr"' in data
                data = data.replace(b'anchor="ctr"', b"")
            out.writestr(item, data)
    imported = first_shape(run_import(rebuilt.getvalue()).doc)
    assert imported.text is not None
    assert imported.text.vertical_anchor == "t"


def test_shape_text_anchor_edit_reflow_matches_fresh() -> None:
    box = shape(text=ShapeTextBody(blocks=(txt_para("Anchor"),), vertical_anchor="t"))
    doc = doc_of(box)
    engine = create_layout_engine()
    engine.layout(doc)
    assert box.text is not None
    changed = replace(doc, blocks=(replace(box, text=replace(box.text, vertical_anchor="b")),))
    assert engine.layout(changed) == create_layout_engine().layout(changed)
    assert engine.layout(doc) == create_layout_engine().layout(doc)
