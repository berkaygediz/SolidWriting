# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline image model and snapshot persistence."""

from dataclasses import replace

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    DrawingId,
    ImageCrop,
    InlineImage,
    PageMargins,
    Paragraph,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import delete_in_runs, insert_text_in_runs, normalize_runs, style_eq
from solidwriting.model.persist_serialize import (
    collect_media_ids,
    deserialize_document,
    from_json,
    serialize_document,
    to_json,
)


def test_inline_image_snapshot_portability() -> None:
    image = InlineImage(
        src="sw-image:raster",
        width_px=20,
        height_px=10,
        media_id="raster",
        external_src="https://example.invalid/image",
        svg_src="sw-image:svg",
        svg_media_id="svg",
        crop=ImageCrop(0.1, 0.2, 0.3, 0.4),
        rotation=45,
        drawing_id=DrawingId(anchor_id="1234", edit_id="5678"),
    )
    paragraph = Paragraph(
        id="p",
        revision=0,
        runs=(Run("\ufffc", replace(DEFAULT_CHAR_STYLE, inline_image=image)),),
        style=DEFAULT_PARA_STYLE,
    )
    leaf = ShapeBlock(
        id="leaf",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=100,
        height_px=100,
        align="left",
        text=ShapeTextBody(blocks=(paragraph,)),
    )
    group = replace(
        leaf,
        id="group",
        text=None,
        group=ShapeGroup(
            children=(ShapeGroupChild(x_px=0, y_px=0, shape=leaf),),
            child_offset_x_px=0,
            child_offset_y_px=0,
            child_extent_x_px=100,
            child_extent_y_px=100,
        ),
    )
    table = TableBlock(
        id="table",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="cell", blocks=(group,)),)),),
    )
    section = SectionProps(
        page_width_px=800,
        page_height_px=1000,
        margin_px=PageMargins(top=50, right=50, bottom=50, left=50),
        header=(table,),
    )
    doc = Document(section=section, blocks=(paragraph,))
    snapshot = serialize_document(doc)
    assert collect_media_ids(snapshot.doc) == frozenset({"raster", "svg"})
    restored = deserialize_document(
        from_json(to_json(snapshot)), lambda media_id: "resolved:" + media_id
    )
    body = restored.blocks[0]
    assert isinstance(body, Paragraph)
    assert restored.section.header is not None
    restored_table = restored.section.header[0]
    assert isinstance(restored_table, TableBlock)
    restored_group = restored_table.rows[0].cells[0].blocks[0]
    assert isinstance(restored_group, ShapeBlock)
    assert restored_group.group is not None
    restored_leaf = restored_group.group.children[0].shape
    assert restored_leaf.text is not None
    for para in (body, restored_leaf.text.blocks[0]):
        payload = para.runs[0].style.inline_image
        assert payload == replace(image, src="resolved:raster", svg_src="resolved:svg")
    assert image.src == "sw-image:raster"
    stored = snapshot.doc.blocks[0]
    assert isinstance(stored, Paragraph)
    assert stored.runs[0].style.inline_image == replace(image, src="", svg_src=None)


def test_inline_image_atomic_normalization() -> None:
    image = InlineImage(src="data:image/png;base64,AA==", width_px=1, height_px=1)
    style = replace(DEFAULT_CHAR_STYLE, inline_image=image)
    runs = (Run("\ufffc", style), Run("\ufffc", style))
    assert len(normalize_runs(runs, DEFAULT_CHAR_STYLE)) == 2
    assert not style_eq(style, DEFAULT_CHAR_STYLE)
    typed = insert_text_in_runs(runs, 1, "x")
    assert tuple(run.text for run in typed) == ("\ufffc", "x", "\ufffc")
    assert typed[1].style.inline_image is None
    emptied = delete_in_runs(runs[:1], 0, 1)
    assert emptied[0].style.inline_image is None
