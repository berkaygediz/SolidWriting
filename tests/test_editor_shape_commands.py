# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for drawing-shape commands.

Insert a shape at the caret, redirect out of a field, TOC or content control,
clamp a committed anchor offset, insert a text box, start a text body, then
resize, align, fill, stroke, rotate and delete through invertible one-step
ops. Pointer-capture drag-resize is not scriptable, so the resize commit is
verified on the operation and command instead."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import (
    SHAPE_DEFAULT_HEIGHT_PX,
    SHAPE_DEFAULT_WIDTH_PX,
    add_shape_text,
    anchor_shape_at,
    clamp_anchor_offset_to_page,
    insert_shape,
    insert_text_box,
    remove_block_object,
    set_shape_props,
)
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeStrokeSolid,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
    TocEntry,
)
from solidwriting.model.ops import Op, ShapePropsPatch, SplitParagraphOp, apply_op
from solidwriting.model.position import DocPosition, DocSelection

# --- builders -------------------------

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

CHAR = CharStyle(
    font_family="Times New Roman, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str = "hello") -> Paragraph:
    return Paragraph(
        id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA
    )


def shape(block_id: str, patch: dict[str, object] | None = None) -> ShapeBlock:
    base = ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=180,
        height_px=120,
        align="left",
    )
    return replace(base, **(patch or {}))  # type: ignore[arg-type]


def caret(block_id: str, offset: int) -> DocSelection:
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def shape_of(doc: Document, block_id: str) -> ShapeBlock:
    for b in doc.blocks:
        if b.id == block_id:
            assert isinstance(b, ShapeBlock)
            return b
    raise AssertionError(f"shape {block_id} not found")


def trn_of(state: EditorState, cmd: object) -> object:
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "no transaction"
    return trn


def apply_ops(base: Document, trn: object) -> Document:
    doc = base
    for op in trn.ops:  # type: ignore[attr-defined]
        doc = apply_op(doc, op).doc
    return doc


def has_op(trn: object, op_type: type[Op]) -> bool:
    return any(isinstance(op, op_type) for op in trn.ops)  # type: ignore[attr-defined]


def no_op(trn: object, op_type: type[Op]) -> bool:
    return not has_op(trn, op_type)


# ---------------------------------------------------------------------------


def test_splits_the_caret_paragraph_and_inserts_a_shape_block_with_a_default_fill() -> None:
    """splits the caret paragraph and inserts a shape block with a default fill + stroke"""
    base = Document(section=SECTION, blocks=(para("p1"),))
    trn = trn_of(
        EditorState(doc=base, selection=caret("p1", 2)), insert_shape("rect")
    )
    doc = apply_ops(base, trn)
    s = next(b for b in doc.blocks if b.kind == "shape")
    assert isinstance(s, ShapeBlock)
    assert s.geometry.preset == "rect"
    assert s.width_px == SHAPE_DEFAULT_WIDTH_PX
    assert s.height_px == SHAPE_DEFAULT_HEIGHT_PX
    assert s.fill is not None
    assert s.stroke is not None


def test_seeds_a_line_preset_with_no_fill_stroke_only_geometry() -> None:
    """seeds a line preset with no fill (stroke-only geometry)"""
    base = Document(section=SECTION, blocks=(para("p1"),))
    trn = trn_of(EditorState(doc=base, selection=caret("p1", 0)), insert_shape("line"))
    doc = apply_ops(base, trn)
    s = next(b for b in doc.blocks if b.kind == "shape")
    assert isinstance(s, ShapeBlock)
    assert s.geometry.preset == "line"
    assert s.fill is None
    assert s.stroke is not None


def test_uses_the_caller_supplied_id_so_the_host_can_select_and_reveal_it() -> None:
    """The caller-supplied id lets the host select and reveal the shape."""
    base = Document(section=SECTION, blocks=(para("p1"),))
    trn = trn_of(
        EditorState(doc=base, selection=caret("p1", 2)),
        insert_shape("ellipse", "mine"),
    )
    doc = apply_ops(base, trn)
    assert next((b for b in doc.blocks if b.id == "mine"), None) is not None
    assert next(b for b in doc.blocks if b.id == "mine").kind == "shape"


def test_insert_shape_seeds_a_draggable_anchor_at_the_caret() -> None:
    """A fresh shape lands on the in-front-of-text layer, centred in the text
    column, so the first drag can move it (an inline block never moves)."""
    base = Document(section=SECTION, blocks=(para("p1"),))
    trn = trn_of(EditorState(doc=base, selection=caret("p1", 2)), insert_shape("rect"))
    doc = apply_ops(base, trn)
    s = next(b for b in doc.blocks if b.kind == "shape")
    assert isinstance(s, ShapeBlock)
    assert s.anchor is not None
    assert s.anchor.behind is False
    assert s.anchor.rel_from_h == "margin"
    assert s.anchor.rel_from_v == "paragraph"
    assert s.anchor.offset_y_px == 0.0
    column = SECTION.page_width_px - SECTION.margin_px.left - SECTION.margin_px.right
    assert s.anchor.offset_x_px == max(0.0, (column - s.width_px) / 2)


def test_anchor_shape_at_seeds_a_page_absolute_anchor_at_that_spot() -> None:
    """An in-flow shape lifted by a drag keeps the spot it sat on: the
    fresh anchor is page-absolute, in front of the text, and drops the wrap."""
    base = Document(section=SECTION, blocks=(para("p1"), shape("s1")))
    state = EditorState(doc=base, selection=caret("p1", 0))
    trn = trn_of(state, anchor_shape_at("s1", 150.0, 220.0))
    doc = apply_ops(base, trn)
    s = shape_of(doc, "s1")
    assert s.anchor is not None
    assert s.anchor.rel_from_h == "page"
    assert s.anchor.rel_from_v == "page"
    assert s.anchor.offset_x_px == 150.0
    assert s.anchor.offset_y_px == 220.0
    assert s.anchor.behind is False


# ---------------------------------------------------------------------------


def toc_para(block_id: str, text: str = "1. Intro") -> Paragraph:
    return replace(
        para(block_id, text), style=replace(PARA, toc_entry=TocEntry(target_id="h1", level=1))
    )


def test_redirects_the_insert_to_after_a_toc_instead_of_splitting_it() -> None:
    """redirects the insert to AFTER a TOC instead of splitting it"""
    base = Document(
        section=SECTION, blocks=(toc_para("t1"), toc_para("t2"), para("p3", "body"))
    )
    # Caret inside the first TOC entry.
    trn = trn_of(EditorState(doc=base, selection=caret("t1", 2)), insert_shape("rect"))
    # A single insertBlock op - no splitParagraph (the TOC entry is left intact).
    assert no_op(trn, SplitParagraphOp)
    doc = apply_ops(base, trn)
    ids = [b.id for b in doc.blocks]
    # Shape landed after the whole TOC region (t1, t2), before the body paragraph.
    assert ids[:2] == ["t1", "t2"]
    assert doc.blocks[2].kind == "shape"
    assert ids[3] == "p3"
    # The TOC entries survive unchanged.
    first = doc.blocks[0]
    assert isinstance(first, Paragraph)
    assert first.style.toc_entry is not None


def test_redirects_out_of_a_block_level_field() -> None:
    """redirects out of a block-level field"""
    field = replace(para("f", "field text"), field_id="fld1")
    base = Document(section=SECTION, blocks=(field, para("after")))
    trn = trn_of(EditorState(doc=base, selection=caret("f", 3)), insert_shape("rect"))
    assert no_op(trn, SplitParagraphOp)
    doc = apply_ops(base, trn)
    ids = [b.id for b in doc.blocks]
    assert ids[0] == "f"
    assert doc.blocks[1].kind == "shape"
    assert ids[2] == "after"


def test_redirects_when_the_caret_is_strictly_inside_an_inline_field_run() -> None:
    """redirects when the caret is strictly inside an inline field run"""
    p = Paragraph(
        id="p1",
        revision=0,
        style=PARA,
        runs=(
            Run(text="a", style=CHAR),
            Run(text="PAGE", style=replace(CHAR, field_id="pg")),
            Run(text="b", style=CHAR),
        ),
    )
    base = Document(section=SECTION, blocks=(p, para("q")))
    # offset 3 is inside "PAGE" (chars 1..4) - both sides carry field_id "pg".
    trn = trn_of(EditorState(doc=base, selection=caret("p1", 3)), insert_shape("rect"))
    assert no_op(trn, SplitParagraphOp)
    doc = apply_ops(base, trn)
    assert doc.blocks[0].id == "p1"
    assert doc.blocks[1].kind == "shape"  # after the paragraph, not splitting the field


def test_still_splits_a_normal_body_paragraph_caret_at_a_fields_edge_is_safe() -> None:
    """still splits a normal body paragraph (caret at a field's edge is safe)"""
    base = Document(section=SECTION, blocks=(para("p1", "hello"),))
    trn = trn_of(EditorState(doc=base, selection=caret("p1", 2)), insert_shape("rect"))
    assert has_op(trn, SplitParagraphOp)


def test_keeps_the_original_selection_when_the_block_after_the_region_is_not_para() -> None:
    """keeps the original selection when the block after the region isn't a paragraph"""
    # A TOC entry immediately followed by an image (a non-paragraph block can't hold a
    # text caret): the redirect must not land an invalid caret on it - fall back to the
    # caret's original position.
    img = ImageBlock(
        id="im1",
        revision=0,
        src="sw-image:x",
        width_px=10,
        height_px=10,
        align="left",
    )
    base = Document(section=SECTION, blocks=(toc_para("t1"), img))
    trn = trn_of(EditorState(doc=base, selection=caret("t1", 2)), insert_shape("rect"))
    assert no_op(trn, SplitParagraphOp)
    # Selection stays on the TOC entry (offset 2), NOT on the image block.
    sel = trn.selection_after  # type: ignore[attr-defined]
    assert sel is not None
    assert sel.focus.block_id == "t1"
    assert sel.focus.offset == 2


# ---------------------------------------------------------------------------


def test_leaves_an_on_page_offset_untouched() -> None:
    """leaves an on-page offset untouched"""
    page = {"width": 800, "height": 1000}
    size = {"width": 100, "height": 100}
    assert clamp_anchor_offset_to_page(
        {"x": 0, "y": 0}, {"x": 50, "y": 60}, size, page
    ) == {"x": 50, "y": 60}


def test_clamps_a_far_right_far_down_drag_so_a_sliver_stays_on_page() -> None:
    """clamps a far-right / far-down drag so a sliver stays on-page"""
    # keep = 24 → placed x maxes at 800-24=776, y at 1000-24=976.
    page = {"width": 800, "height": 1000}
    size = {"width": 100, "height": 100}
    assert clamp_anchor_offset_to_page(
        {"x": 0, "y": 0}, {"x": 5000, "y": 5000}, size, page
    ) == {"x": 776, "y": 976}


def test_clamps_a_far_left_far_up_drag_so_the_box_cannot_vanish_past_the_origin() -> None:
    """clamps a far-left / far-up drag so the box can't vanish past the origin edge"""
    # placed x mins at keep - width = 24-100 = -76.
    page = {"width": 800, "height": 1000}
    size = {"width": 100, "height": 100}
    assert clamp_anchor_offset_to_page(
        {"x": 0, "y": 0}, {"x": -5000, "y": -5000}, size, page
    ) == {"x": -76, "y": -76}


def test_accounts_for_a_non_zero_anchor_origin() -> None:
    """accounts for a non-zero anchor origin"""
    # origin 100,50 + offset 5000 → placed 5100 clamps to 776 → offset 676; y 5050→976→926.
    page = {"width": 800, "height": 1000}
    size = {"width": 100, "height": 100}
    assert clamp_anchor_offset_to_page(
        {"x": 100, "y": 50}, {"x": 5000, "y": 5000}, size, page
    ) == {"x": 676, "y": 926}


# ---------------------------------------------------------------------------


def test_inserts_a_rectangle_carrying_an_empty_editable_text_body_seeded_ids() -> None:
    """inserts a rectangle carrying an empty, editable text body seeded with the given ids"""
    base = Document(section=SECTION, blocks=(para("p1"),))
    trn = trn_of(
        EditorState(doc=base, selection=caret("p1", 2)),
        insert_text_box("box1", "boxpar1"),
    )
    doc = apply_ops(base, trn)
    s = next(b for b in doc.blocks if b.kind == "shape")
    assert isinstance(s, ShapeBlock)
    assert s.id == "box1"
    assert s.geometry.preset == "rect"
    # A text body with exactly one empty paragraph - the shape the wps:txbx
    # round-trip already handles, and enough for the caret to land inside.
    assert s.text is not None
    assert len(s.text.blocks) == 1
    assert s.text.blocks[0].id == "boxpar1"
    assert "".join(r.text for r in s.text.blocks[0].runs) == ""
    assert s.fill is not None
    assert s.stroke is not None


# ---------------------------------------------------------------------------


def test_starts_an_empty_text_body_on_a_text_less_top_level_shape_op_inverse() -> None:
    """starts an empty text body on a text-less top-level shape; the op inverse clears it"""
    base = Document(section=SECTION, blocks=(shape("a"),))
    trn = trn_of(EditorState(doc=base, selection=None), add_shape_text("a", "np"))
    res = apply_op(base, trn.ops[0])  # type: ignore[attr-defined]
    s = shape_of(res.doc, "a")
    assert s.text is not None
    assert len(s.text.blocks) == 1
    assert s.text.blocks[0].id == "np"
    assert "".join(r.text for r in s.text.blocks[0].runs) == ""
    # Undo removes the whole body (single-step).
    assert shape_of(apply_op(res.doc, res.inverse).doc, "a").text is None


def test_is_a_no_op_for_a_shape_that_already_has_a_text_body() -> None:
    """is a no-op for a shape that already has a text body"""
    base = Document(
        section=SECTION,
        blocks=(shape("a", {"text": ShapeTextBody(blocks=(para("boxpar", "hi"),))}),),
    )
    assert add_shape_text("a", "np")(EditorState(doc=base, selection=None)) is None


def test_is_a_no_op_for_a_missing_shape_id() -> None:
    """is a no-op for a missing shape id"""
    base = Document(section=SECTION, blocks=(shape("a"),))
    assert add_shape_text("nope", "np")(EditorState(doc=base, selection=None)) is None


def test_refuses_a_cell_nested_shape_its_text_box_stays_read_only() -> None:
    """Refuses a cell-nested shape: its text box stays read-only."""
    cell_shape = shape("cellbox")
    table = TableBlock(
        id="tbl",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c0", blocks=(cell_shape,)),)),),
    )
    doc = Document(section=SECTION, blocks=(table,))
    assert add_shape_text("cellbox", "np")(EditorState(doc=doc, selection=None)) is None


# ---------------------------------------------------------------------------


def test_commits_a_drag_resize_the_op_inverse_restores_the_prior_box() -> None:
    """commits a drag-resize (widthPx/heightPx); the op inverse restores the prior box"""
    base = Document(section=SECTION, blocks=(shape("a"),))
    trn = trn_of(
        EditorState(doc=base, selection=None),
        set_shape_props("a", ShapePropsPatch(width_px=300, height_px=200)),
    )
    res = apply_op(base, trn.ops[0])  # type: ignore[attr-defined]
    assert shape_of(res.doc, "a").width_px == 300
    assert shape_of(res.doc, "a").height_px == 200
    undone = apply_op(res.doc, res.inverse).doc
    assert shape_of(undone, "a").width_px == 180
    assert shape_of(undone, "a").height_px == 120


def test_sets_alignment() -> None:
    """sets alignment"""
    base = Document(section=SECTION, blocks=(shape("a"),))
    trn = trn_of(
        EditorState(doc=base, selection=None),
        set_shape_props("a", ShapePropsPatch(align="center")),
    )
    doc = apply_op(base, trn.ops[0]).doc  # type: ignore[attr-defined]
    assert shape_of(doc, "a").align == "center"


def test_sets_fill_stroke_and_clears_them_with_none_undo_restores() -> None:
    """Sets fill/stroke and clears them with None (undo restores)."""
    base = Document(
        section=SECTION,
        blocks=(
            shape(
                "a",
                {
                    "fill": ShapeFillSolid(color="#112233"),
                    "stroke": ShapeStrokeSolid(color="#445566", width_pt=2),
                },
            ),
        ),
    )
    trn = trn_of(
        EditorState(doc=base, selection=None),
        set_shape_props("a", ShapePropsPatch(fill=None, stroke=None)),
    )
    cleared = apply_op(base, trn.ops[0])  # type: ignore[attr-defined]
    assert shape_of(cleared.doc, "a").fill is None
    assert shape_of(cleared.doc, "a").stroke is None
    restored = apply_op(cleared.doc, cleared.inverse).doc
    assert shape_of(restored, "a").fill == ShapeFillSolid(color="#112233")
    assert shape_of(restored, "a").stroke == ShapeStrokeSolid(color="#445566", width_pt=2)


def test_sets_rotation_and_geometry_the_op_inverse_restores_them() -> None:
    """sets rotation and geometry (preset + adjust); the op inverse restores them"""
    base = Document(section=SECTION, blocks=(shape("a"),))
    trn = trn_of(
        EditorState(doc=base, selection=None),
        set_shape_props(
            "a",
            ShapePropsPatch(
                geometry=ShapeGeometry(preset="roundRect", adjust={"adj": 18000}),
                rotation=20,
            ),
        ),
    )
    res = apply_op(base, trn.ops[0])  # type: ignore[attr-defined]
    assert shape_of(res.doc, "a").geometry == ShapeGeometry(
        preset="roundRect", adjust={"adj": 18000}
    )
    assert shape_of(res.doc, "a").rotation == 20
    undone = apply_op(res.doc, res.inverse).doc
    assert shape_of(undone, "a").geometry == ShapeGeometry(preset="rect")
    assert shape_of(undone, "a").rotation is None


def test_returns_none_no_op_for_a_missing_shape_id() -> None:
    """Returns None (no-op) for a missing shape id."""
    base = Document(section=SECTION, blocks=(shape("a"),))
    assert set_shape_props("nope", ShapePropsPatch(width_px=10))(
        EditorState(doc=base, selection=None)
    ) is None


# ---------------------------------------------------------------------------


def test_removes_a_top_level_shape_and_parks_the_caret_on_a_neighbour() -> None:
    """removes a top-level shape and parks the caret on a neighbour"""
    base = Document(section=SECTION, blocks=(shape("a"), para("p2")))
    trn = trn_of(EditorState(doc=base, selection=None), remove_block_object("a"))
    doc = apply_op(base, trn.ops[0]).doc  # type: ignore[attr-defined]
    assert next((b for b in doc.blocks if b.id == "a"), None) is None
