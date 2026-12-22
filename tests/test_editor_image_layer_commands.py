# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for image layer / z-order.

Covers ``set_image_layer`` / ``bringImageToFront`` / ``sendImageToBack`` /
``moveAnchoredImage`` (behind/front layers, anchor preservation, z order), the
cell-aware ``setImageProps``, the ``setImageProps`` op's wrap/anchor toggle +
inverse, and the ``wrapImageInContentControl`` / ``removeContentControl``
round-trip for top-level and cell images."""

from __future__ import annotations

from solidwriting.editor.commands import (
    bring_image_to_front,
    move_anchored_image,
    remove_content_control,
    send_image_to_back,
    set_image_layer,
    set_image_props,
    wrap_image_in_content_control,
)
from solidwriting.editor.state import EditorState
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
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import ImagePropsPatch, SetImagePropsOp, apply_op

# --- builders ---------------------

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def img(
    block_id: str, anchor: ImageAnchor | None = None, wrap: str | None = None
) -> ImageBlock:
    return ImageBlock(
        id=block_id,
        revision=0,
        src="sw-image:x",
        width_px=100,
        height_px=100,
        align="center",
        anchor=anchor,
        wrap=wrap,  # type: ignore[arg-type]
    )


def doc_of(*blocks: object) -> Document:
    return Document(section=SECTION, blocks=blocks)  # type: ignore[arg-type]


def apply(state: EditorState, cmd: object) -> Document:
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "no transaction"
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return doc


def image_of(doc: Document, block_id: str) -> ImageBlock:
    for b in doc.blocks:
        if b.id == block_id:
            assert isinstance(b, ImageBlock)
            return b
    raise AssertionError(f"image {block_id} not found")


def anchor_of(doc: Document, block_id: str) -> ImageAnchor:
    a = image_of(doc, block_id).anchor
    assert a is not None
    return a




def test_set_image_layer_lifts_an_in_line_image_into_the_behind_layer_and_clears_wrap() -> None:
    """set_image_layer lifts an in-line image into the behind layer and clears wrap"""
    a = img("a", None, "square")
    doc = apply(EditorState(doc=doc_of(a), selection=None), set_image_layer("a", True))
    out = image_of(doc, "a")
    assert out.anchor is not None and out.anchor.behind is True
    assert out.wrap is None  # exclusive - wrap cleared


def test_set_image_layer_keeps_an_existing_anchor_s_offsets_only_flipping_the_layer() -> None:
    """set_image_layer keeps an existing anchor's offsets, only flipping the layer"""
    a = img(
        "a",
        ImageAnchor(
            behind=True,
            offset_x_px=-98,
            offset_y_px=-238,
            rel_from_h="margin",
            rel_from_v="paragraph",
        ),
    )
    doc = apply(EditorState(doc=doc_of(a), selection=None), set_image_layer("a", False))
    out = anchor_of(doc, "a")
    assert out.behind is False
    assert out.offset_x_px == -98
    assert out.offset_y_px == -238


def test_bring_image_to_front_sets_the_front_layer_with_the_highest_z() -> None:
    """bringImageToFront sets the front layer with the highest z"""
    a = img(
        "a",
        ImageAnchor(
            behind=True,
            offset_x_px=0,
            offset_y_px=0,
            rel_from_h="page",
            rel_from_v="page",
            z=3,
        ),
    )
    b = img(
        "b",
        ImageAnchor(
            behind=False,
            offset_x_px=0,
            offset_y_px=0,
            rel_from_h="page",
            rel_from_v="page",
            z=7,
        ),
    )
    doc = apply(EditorState(doc=doc_of(a, b), selection=None), bring_image_to_front("a"))
    out = anchor_of(doc, "a")
    assert out.behind is False
    assert out.z == 8  # max(3,7) + 1


def test_send_image_to_back_sets_the_behind_layer_with_the_lowest_z() -> None:
    """sendImageToBack sets the behind layer with the lowest z"""
    a = img(
        "a",
        ImageAnchor(
            behind=False,
            offset_x_px=0,
            offset_y_px=0,
            rel_from_h="page",
            rel_from_v="page",
            z=2,
        ),
    )
    b = img(
        "b",
        ImageAnchor(
            behind=True,
            offset_x_px=0,
            offset_y_px=0,
            rel_from_h="page",
            rel_from_v="page",
            z=-1,
        ),
    )
    doc = apply(EditorState(doc=doc_of(a, b), selection=None), send_image_to_back("a"))
    out = anchor_of(doc, "a")
    assert out.behind is True
    assert out.z == -2  # min(2,-1) - 1


def test_move_anchored_image_sets_new_absolute_offsets_preserving_the_rest() -> None:
    """moveAnchoredImage sets new absolute offsets, preserving the rest of the anchor"""
    a = img(
        "a",
        ImageAnchor(
            behind=True,
            offset_x_px=0,
            offset_y_px=0,
            rel_from_h="margin",
            rel_from_v="paragraph",
            z=5,
        ),
    )
    doc = apply(EditorState(doc=doc_of(a), selection=None), move_anchored_image("a", -120, 40))
    out = anchor_of(doc, "a")
    assert out.offset_x_px == -120
    assert out.offset_y_px == 40
    assert out.behind is True
    assert out.rel_from_h == "margin"
    assert out.z == 5


def test_move_anchored_image_is_a_no_op_on_an_in_flow_non_anchored_image() -> None:
    """moveAnchoredImage is a no-op on an in-flow (non-anchored) image"""
    a = img("a", None, "square")
    assert move_anchored_image("a", 10, 10)(
        EditorState(doc=doc_of(a), selection=None)
    ) is None


def test_set_image_props_resizes_aligns_an_image_inside_a_table_cell_content_control() -> None:
    """setImageProps resizes/aligns an image inside a table cell (content-control templates)"""
    # Reports wrap a table in a content control and drop the image in a cell; the
    # image must still resize & align. Regression: the command's old top-level-only
    # guard made cell images inert (frame showed, handles/align did nothing).
    cell_img = img("ci")
    para = Paragraph(
        id="p", revision=0, runs=(Run(text="", style=CHAR),), style=PARA
    )
    table = TableBlock(
        id="t",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c", blocks=(cell_img, para)),)),),
    )
    doc = Document(section=SECTION, blocks=(table,))

    cmd = set_image_props("ci", ImagePropsPatch(width_px=200, height_px=150, align="right"))
    trn = cmd(EditorState(doc=doc, selection=None))
    assert trn is not None  # command not bails on a cell image

    out = doc
    for op in trn.ops:
        out = apply_op(out, op).doc
    updated = out.blocks[0]
    assert isinstance(updated, TableBlock)
    block = updated.rows[0].cells[0].blocks[0]
    assert isinstance(block, ImageBlock)
    assert block.width_px == 200
    assert block.height_px == 150
    assert block.align == "right"


def test_clearing_the_anchor_wrap_toggle_is_undoable_back_to_the_anchored_state() -> None:
    """clearing the anchor (wrap toggle) is undoable back to the anchored state"""
    a = img(
        "a",
        ImageAnchor(
            behind=True,
            offset_x_px=-98,
            offset_y_px=-238,
            rel_from_h="margin",
            rel_from_v="paragraph",
        ),
    )
    base = doc_of(a)
    res = apply_op(
        base,
        SetImagePropsOp(block_id="a", patch=ImagePropsPatch(wrap="block", anchor=None)),
    )
    first = res.doc.blocks[0]
    assert isinstance(first, ImageBlock)
    assert first.anchor is None
    assert first.wrap == "block"
    # Inverse restores the anchor and clears the wrap.
    undone = apply_op(res.doc, res.inverse).doc
    block = undone.blocks[0]
    assert isinstance(block, ImageBlock)
    assert block.anchor is not None
    assert block.anchor.behind is True
    assert block.anchor.offset_x_px == -98
    assert block.wrap is None




def para(block_id: str) -> Paragraph:
    return Paragraph(
        id=block_id, revision=0, runs=(Run(text="", style=CHAR),), style=PARA
    )


def cell_image_doc() -> Document:
    return Document(
        section=SECTION,
        blocks=(
            TableBlock(
                id="t",
                revision=0,
                rows=(TableRow(cells=(TableCell(id="c", blocks=(img("ci"), para("p"))),)),),
            ),
        ),
    )


def cell_block(doc: Document, index: int = 0) -> ImageBlock:
    table = doc.blocks[0]
    assert isinstance(table, TableBlock)
    block = table.rows[0].cells[0].blocks[index]
    assert isinstance(block, ImageBlock)
    return block


def test_tags_a_top_level_image_with_a_fresh_control_id_and_registers_its_props() -> None:
    """tags a top-level image with a fresh control id and registers its props"""
    out = apply(
        EditorState(doc=doc_of(img("a")), selection=None),
        wrap_image_in_content_control("a", "richText", {"alias": "Pic"}),
    )
    image = image_of(out, "a")
    assert image.sdt_path is not None and len(image.sdt_path) == 1
    sdt_id = image.sdt_path[0]
    props = (out.sdts or {})[sdt_id]
    assert props.type == "richText"
    assert props.alias == "Pic"


def test_nests_wrapping_an_already_wrapped_image_appends_to_its_existing_ancestry() -> None:
    """nests: wrapping an already-wrapped image appends to its existing ancestry"""
    once = apply(
        EditorState(doc=doc_of(img("a")), selection=None),
        wrap_image_in_content_control("a"),
    )
    once_path = image_of(once, "a").sdt_path
    assert once_path is not None
    outer = once_path[0]
    twice = apply(
        EditorState(doc=once, selection=None), wrap_image_in_content_control("a")
    )
    path = image_of(twice, "a").sdt_path
    assert path is not None
    assert len(path) == 2
    assert path[0] == outer  # outer ancestry preserved, new id appended inside


def test_wraps_an_image_that_lives_in_a_table_cell() -> None:
    """wraps an image that lives in a table cell"""
    out = apply(
        EditorState(doc=cell_image_doc(), selection=None),
        wrap_image_in_content_control("ci"),
    )
    cell_img = cell_block(out)
    assert cell_img.sdt_path is not None and len(cell_img.sdt_path) == 1
    props = (out.sdts or {})[cell_img.sdt_path[0]]
    assert props.type == "richText"


def test_round_trips_remove_content_control_strips_the_id_off_a_top_level_image() -> None:
    """round-trips: removeContentControl strips the id off a top-level image and drops its props"""
    wrapped = apply(
        EditorState(doc=doc_of(img("a")), selection=None),
        wrap_image_in_content_control("a"),
    )
    path = image_of(wrapped, "a").sdt_path
    assert path is not None
    sdt_id = path[0]
    out = apply(
        EditorState(doc=wrapped, selection=None), remove_content_control(sdt_id, False)
    )
    assert image_of(out, "a").sdt_path is None
    assert (out.sdts or {}).get(sdt_id) is None


def test_round_trips_a_cell_image_remove_content_control_clears_the_sdt_path() -> None:
    """round-trips a cell image: removeContentControl clears the cell image's sdtPath"""
    wrapped = apply(
        EditorState(doc=cell_image_doc(), selection=None),
        wrap_image_in_content_control("ci"),
    )
    path = cell_block(wrapped).sdt_path
    assert path is not None
    sdt_id = path[0]
    out = apply(
        EditorState(doc=wrapped, selection=None), remove_content_control(sdt_id, False)
    )
    assert cell_block(out).sdt_path is None
    assert (out.sdts or {}).get(sdt_id) is None
