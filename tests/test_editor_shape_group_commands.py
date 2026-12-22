# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for group / ungroup authoring.

Multi-select drag is not scriptable, so the group/ungroup commit logic is
verified here on the ops: N shapes collapse into one ``wpg:wgp`` container
(identity child map), ungroup restores them at their page positions, and the
round-trip is exact."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import GroupMemberRect, group_shapes, ungroup_shape
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    Document,
    ImageAnchor,
    PageMargins,
    SectionProps,
    ShapeBlock,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import Op, apply_op
from solidwriting.model.position import DocSelection

# --- builders --------------------

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def shape(block_id: str, **patch: object) -> ShapeBlock:
    base = ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=100,
        height_px=80,
        align="left",
    )
    return replace(base, **patch)  # type: ignore[arg-type]


def doc_of(*blocks: object) -> Document:
    return Document(section=SECTION, blocks=blocks)  # type: ignore[arg-type]


def shape_of(doc: Document, block_id: str) -> ShapeBlock | None:
    for b in doc.blocks:
        if b.id == block_id:
            return b if isinstance(b, ShapeBlock) else None
    return None


def apply_all(
    doc: Document, cmd: object, sel: DocSelection | None = None
) -> tuple[Document, list[Op]]:
    trn = cmd(EditorState(doc=doc, selection=sel))  # type: ignore[operator]
    assert trn is not None, "no transaction"
    d = doc
    inverses: list[Op] = []
    for op in trn.ops:
        res = apply_op(d, op)
        d = res.doc
        inverses.append(res.inverse)
    return d, inverses


def undo_all(doc: Document, inverses: list[Op]) -> Document:
    d = doc
    for i in range(len(inverses) - 1, -1, -1):
        d = apply_op(d, inverses[i]).doc
    return d


def group_of(block: ShapeBlock) -> ShapeGroup:
    assert block.group is not None
    return block.group




def test_collapses_two_body_shapes_into_one_anchored_group_with_an_identity_child_map() -> None:
    """
    "collapses two body shapes into one anchored group with an identity child map"
    """
    # a at page (200,300) 100×80 ; b at (350,420) 100×80. bbox = (200,300)..(450,500).
    base = doc_of(shape("a"), shape("b"))
    doc, _ = apply_all(
        base,
        group_shapes(
            [
                GroupMemberRect(block_id="a", x_px=200, y_px=300),
                GroupMemberRect(block_id="b", x_px=350, y_px=420),
            ],
            "g1",
        ),
    )
    assert shape_of(doc, "a") is None
    assert shape_of(doc, "b") is None
    g = shape_of(doc, "g1")
    assert g is not None
    assert g.group is not None
    assert g.width_px == 250  # 450-200
    assert g.height_px == 200  # 500-300
    assert g.anchor == ImageAnchor(
        behind=False,
        offset_x_px=200,
        offset_y_px=300,
        rel_from_h="page",
        rel_from_v="page",
    )
    # Identity map: child_extent == group extent, child_offset 0.
    grp = group_of(g)
    assert grp.child_offset_x_px == 0
    assert grp.child_extent_x_px == 250
    assert grp.child_extent_y_px == 200
    # Children positioned relative to the bbox origin.
    assert [(c.x_px, c.y_px, c.shape.id) for c in grp.children] == [
        (0, 0, "a"),
        (150, 120, "b"),
    ]


def test_strips_a_member_s_anchor_wrap_when_it_becomes_a_child() -> None:
    """
    "strips a member's anchor/wrap when it becomes a child"
    """
    base = doc_of(
        shape(
            "a",
            anchor=ImageAnchor(
                behind=True,
                offset_x_px=10,
                offset_y_px=20,
                rel_from_h="margin",
                rel_from_v="paragraph",
            ),
        ),
        shape("b", wrap="square"),
    )
    doc, _ = apply_all(
        base,
        group_shapes(
            [
                GroupMemberRect(block_id="a", x_px=0, y_px=0),
                GroupMemberRect(block_id="b", x_px=100, y_px=0),
            ],
            "g1",
        ),
    )
    g = shape_of(doc, "g1")
    assert g is not None
    grp = group_of(g)
    assert grp.children[0].shape.anchor is None
    assert grp.children[1].shape.wrap is None


def test_group_ungroup_is_an_exact_round_trip_positions_sizes_restored() -> None:
    """
    "group → ungroup is an exact round-trip (positions + sizes restored)"
    """
    base = doc_of(shape("a", fill=ShapeFillSolid(color="#112233")), shape("b", rotation=30))
    grouped, _ = apply_all(
        base,
        group_shapes(
            [
                GroupMemberRect(block_id="a", x_px=200, y_px=300),
                GroupMemberRect(block_id="b", x_px=350, y_px=420),
            ],
            "g1",
        ),
    )
    # The host resolves the group's page origin (its anchor offset) for ungroup.
    g = shape_of(grouped, "g1")
    assert g is not None and g.anchor is not None
    doc, _ = apply_all(
        grouped, ungroup_shape("g1", g.anchor.offset_x_px, g.anchor.offset_y_px)
    )
    assert shape_of(doc, "g1") is None
    a = shape_of(doc, "a")
    b = shape_of(doc, "b")
    assert a is not None and b is not None
    assert a.width_px == 100
    assert a.height_px == 80
    assert a.anchor is not None
    assert a.anchor.offset_x_px == 200
    assert a.anchor.offset_y_px == 300
    assert a.fill == ShapeFillSolid(color="#112233")
    assert b.anchor is not None
    assert b.anchor.offset_x_px == 350
    assert b.anchor.offset_y_px == 420
    assert b.rotation == 30


def test_ungroup_applies_the_group_s_child_box_scale_imported_non_identity_group() -> None:
    """
    "ungroup applies the group's child→box scale (imported non-identity group)"
    """
    # A group whose box is 2× its child coordinate space: children double in size.
    child = shape("c", width_px=50, height_px=40)
    grp = shape(
        "g1",
        width_px=200,
        height_px=160,
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=100,
            offset_y_px=100,
            rel_from_h="page",
            rel_from_v="page",
        ),
        group=ShapeGroup(
            children=(ShapeGroupChild(x_px=10, y_px=20, shape=child),),
            child_offset_x_px=0,
            child_offset_y_px=0,
            child_extent_x_px=100,
            child_extent_y_px=80,
        ),
    )
    base = doc_of(grp)
    doc, _ = apply_all(base, ungroup_shape("g1", 100, 100))
    c = shape_of(doc, "c")
    assert c is not None and c.anchor is not None
    assert c.width_px == 100  # 50 * (200/100)
    assert c.height_px == 80  # 40 * (160/80)
    assert c.anchor.offset_x_px == 120  # 100 + 10*2
    assert c.anchor.offset_y_px == 140  # 100 + 20*2


def test_is_a_single_undo_step_grouping_is_fully_reversible() -> None:
    """
    "is a single undo step (grouping is fully reversible)"
    """
    base = doc_of(shape("a"), shape("b"))
    doc, inverses = apply_all(
        base,
        group_shapes(
            [
                GroupMemberRect(block_id="a", x_px=0, y_px=0),
                GroupMemberRect(block_id="b", x_px=200, y_px=0),
            ],
            "g1",
        ),
    )
    undone = undo_all(doc, inverses)
    assert [b.id for b in undone.blocks] == ["a", "b"]
    assert shape_of(undone, "g1") is None


def test_guards_lt_2_members_duplicate_ids_missing_cell_nested_shapes_return_none() -> None:
    """
    Guards lt 2 members duplicate ids missing cell nested shapes return None.
    """
    base = doc_of(shape("a"), shape("b"))
    assert group_shapes([GroupMemberRect(block_id="a", x_px=0, y_px=0)], "g1")(
        EditorState(doc=base, selection=None)
    ) is None
    assert group_shapes(
        [
            GroupMemberRect(block_id="a", x_px=0, y_px=0),
            GroupMemberRect(block_id="a", x_px=1, y_px=1),
        ],
        "g1",
    )(EditorState(doc=base, selection=None)) is None
    assert group_shapes(
        [
            GroupMemberRect(block_id="a", x_px=0, y_px=0),
            GroupMemberRect(block_id="nope", x_px=1, y_px=1),
        ],
        "g1",
    )(EditorState(doc=base, selection=None)) is None
    cell_shape = shape("cellbox")
    table = TableBlock(
        id="tbl",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c0", blocks=(cell_shape,)),)),),
    )
    with_cell = Document(section=SECTION, blocks=(shape("a"), table))
    assert group_shapes(
        [
            GroupMemberRect(block_id="a", x_px=0, y_px=0),
            GroupMemberRect(block_id="cellbox", x_px=1, y_px=1),
        ],
        "g1",
    )(EditorState(doc=with_cell, selection=None)) is None




def test_returns_none_for_a_non_group_shape_or_a_missing_id() -> None:
    """
    Returns None for a non-group shape or a missing id.
    """
    base = doc_of(shape("a"))
    assert ungroup_shape("a", 0, 0)(EditorState(doc=base, selection=None)) is None
    assert ungroup_shape("nope", 0, 0)(EditorState(doc=base, selection=None)) is None
