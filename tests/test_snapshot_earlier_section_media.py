# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Snapshot media stored in earlier section headers and footers."""

from dataclasses import replace

from test_persist_serialize import _doc_with_break, _img, _table_with_image

from solidwriting.model.document import SectionPatch, ShapeBlock, ShapeGeometry, TableBlock
from solidwriting.model.persist_serialize import (
    collect_media_ids,
    deserialize_document,
    for_each_image,
    for_each_shape,
    serialize_document,
)


def test_snapshot_earlier_section_band_media() -> None:
    img = replace(_img("a", "raster", "sw-image:one"), svg_media_id="svg", svg_src="sw-image:svg")
    doc = _doc_with_break(SectionPatch(header=(img,), footer_even=(_table_with_image(img),)))
    assert collect_media_ids(doc) == frozenset({"raster", "svg"})
    snapshot = serialize_document(doc)
    stored = []
    for_each_image(snapshot.doc, stored.append)
    assert len(stored) == 2
    assert all(not item.src and item.svg_src is None for item in stored)
    restored = []
    for_each_image(deserialize_document(snapshot, lambda media_id: "resolved:" + media_id),
                   restored.append)
    assert all(item.src == "resolved:raster" and item.svg_src == "resolved:svg"
               for item in restored)
    assert img.src == "sw-image:one"


def test_snapshot_earlier_section_band_shape_media() -> None:
    shape = ShapeBlock(
        id="shape",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=10,
        height_px=10,
        align="left",
        fill_image_src="sw-image:fill",
        fill_image_media_id="fill",
    )
    table = _table_with_image(_img("placeholder", None, ""))
    table = replace(table, rows=(replace(table.rows[0], cells=(
        replace(table.rows[0].cells[0], blocks=(shape,)),
    )),))
    assert isinstance(table, TableBlock)
    doc = _doc_with_break(SectionPatch(footer=(table,)))
    assert collect_media_ids(doc) == frozenset({"fill"})
    snapshot = serialize_document(doc)
    shapes = []
    for_each_shape(snapshot.doc, shapes.append)
    assert shapes[0].fill_image_src is None
    restored = []
    for_each_shape(deserialize_document(snapshot, lambda _: "resolved:fill"), restored.append)
    assert restored[0].fill_image_src == "resolved:fill"
    assert shape.fill_image_src == "sw-image:fill"
