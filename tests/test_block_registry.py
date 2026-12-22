# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Test custom block registration, commands, layout and hit testing."""

from __future__ import annotations

from typing import Any

import pytest

from solidwriting.editor.commands import remove_block_object, set_custom_block_data
from solidwriting.editor.state import EditorState
from solidwriting.layout.block_registry import (
    CustomBlockMeasureCtx,
    CustomBlockSize,
    CustomBlockType,
    _clear_block_types,
    get_block_type,
    has_block_type,
    register_block_type,
)
from solidwriting.layout.engine import CUSTOM_BLOCK_PLACEHOLDER_H, create_layout_engine
from solidwriting.layout.geometry import hit_test_custom, hit_test_selectable_object, object_rect
from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock
from solidwriting.model.document import (
    CharStyle,
    CustomBlock,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import SetCustomBlockDataOp, apply_op

SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
)


@pytest.fixture(autouse=True)
def _clear_registry():
    _clear_block_types()
    yield
    _clear_block_types()


def _box(type: str, height: float) -> CustomBlockType:
    """Box."""
    return CustomBlockType(
        type=type,
        measure=lambda _data, _ctx: CustomBlockSize(height=height),
        paint=lambda _ctx, _paint_box, _data: None,
    )


def _custom_block(custom_type: str, data: Any = None) -> CustomBlock:
    return CustomBlock(
        id="c0",
        revision=0,
        custom_type=custom_type,
        data={} if data is None else data,
    )


def _doc(*blocks: Any) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def _find(tree: LayoutTree, block_id: str) -> PlacedBlock | None:
    for page in tree.pages:
        for pb in page.blocks:
            if pb.block_id == block_id:
                return pb
    return None


_CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
_PARA_STYLE = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


# ---------------------------------------------------------------------------
# Block registry (pure)


def test_registers_looks_up_and_reports_presence():
    """registers, looks up, and reports presence"""
    assert not has_block_type("x")
    defn = CustomBlockType(
        type="x",
        measure=lambda _data, _ctx: CustomBlockSize(height=10.0),
        paint=lambda _ctx, _box, _data: None,
    )
    register_block_type(defn)
    assert has_block_type("x")
    assert get_block_type("x") is defn


def test_dispose_unregisters():
    """dispose unregisters"""
    off = register_block_type(_box("x", 10.0))
    off()
    assert not has_block_type("x")


def test_dispose_is_a_no_op_after_the_type_was_overwritten():
    """dispose is a no-op after the type was overwritten"""
    off1 = register_block_type(_box("x", 1.0))
    defn2 = _box("x", 2.0)
    with pytest.warns(UserWarning, match="overwriting existing block type"):
        register_block_type(defn2)  # overwrites
    off1()  # must NOT remove defn2
    assert get_block_type("x") is defn2


def test_custom_block_registry_mutations_invalidate_same_engine_layout():
    """Overwrite and unregister remeasure custom blocks on an existing engine."""
    dispose_original = register_block_type(_box("box", 100.0))
    cb = _custom_block("box")
    doc = _doc(cb)
    engine = create_layout_engine()

    original = engine.layout(doc)
    original_placed = _find(original, cb.id)
    assert original_placed is not None
    assert original_placed.custom is not None
    assert original_placed.custom.height == 100.0

    with pytest.warns(UserWarning, match="overwriting existing block type"):
        dispose_replacement = register_block_type(_box("box", 250.0))
    dispose_original()
    overwritten = engine.layout(doc)
    fresh_overwritten = create_layout_engine().layout(doc)
    overwritten_placed = _find(overwritten, cb.id)
    fresh_overwritten_placed = _find(fresh_overwritten, cb.id)
    assert overwritten_placed is not None
    assert overwritten_placed.custom is not None
    assert fresh_overwritten_placed is not None
    assert fresh_overwritten_placed.custom is not None
    assert overwritten_placed.custom.height == 250.0
    assert (
        overwritten_placed.x,
        overwritten_placed.y,
        overwritten_placed.custom.width,
        overwritten_placed.custom.height,
    ) == (
        fresh_overwritten_placed.x,
        fresh_overwritten_placed.y,
        fresh_overwritten_placed.custom.width,
        fresh_overwritten_placed.custom.height,
    )

    dispose_replacement()
    unregistered = engine.layout(doc)
    fresh_unregistered = create_layout_engine().layout(doc)
    unregistered_placed = _find(unregistered, cb.id)
    fresh_unregistered_placed = _find(fresh_unregistered, cb.id)
    assert unregistered_placed is not None
    assert unregistered_placed.custom is not None
    assert fresh_unregistered_placed is not None
    assert fresh_unregistered_placed.custom is not None
    assert unregistered_placed.custom.height == CUSTOM_BLOCK_PLACEHOLDER_H
    assert (
        unregistered_placed.x,
        unregistered_placed.y,
        unregistered_placed.custom.width,
        unregistered_placed.custom.height,
    ) == (
        fresh_unregistered_placed.x,
        fresh_unregistered_placed.y,
        fresh_unregistered_placed.custom.width,
        fresh_unregistered_placed.custom.height,
    )


def test_custom_block_registry_change_rejects_suspended_progressive_layout():
    """A progressive pass cannot resume after custom block registration changes."""
    register_block_type(_box("box", 100.0))
    doc = _doc(
        _custom_block("box"),
        *(Paragraph(
            id=f"p{i}",
            revision=0,
            runs=(Run(text=f"paragraph {i}", style=_CHAR),),
            style=_PARA_STYLE,
        ) for i in range(10)),
    )
    engine = create_layout_engine()
    stream = engine.layout_progressive(doc, slice_s=1e-9)
    assert next(stream) is None

    with pytest.warns(UserWarning, match="overwriting existing block type"):
        register_block_type(_box("box", 250.0))
    with pytest.raises(RuntimeError, match="measurement inputs changed"):
        next(stream)


# ---------------------------------------------------------------------------
# Block registry (layout integration)


def test_measures_and_places_a_registered_custom_block_as_an_atomic_block():
    """measures + places a registered custom block as an atomic block"""
    register_block_type(
        CustomBlockType(
            type="box",
            measure=lambda data, _ctx: CustomBlockSize(height=float(data["h"])),
            paint=lambda _ctx, _box, _data: None,
        )
    )
    cb = _custom_block("box", {"h": 120})
    tree = create_layout_engine().layout(_doc(cb))
    placed = _find(tree, cb.id)
    assert placed is not None
    assert placed.custom is not None
    assert placed.custom.custom_type == "box"
    assert placed.custom.height == 120
    assert placed.custom.width == 624  # 816 - 96*2 content width
    assert placed.lines == ()  # atomic - carries no lines (no caret)


def test_measure_receives_the_content_width():
    """measure receives the content width"""
    seen: list[float] = []

    def measure(_data: Any, ctx: CustomBlockMeasureCtx) -> CustomBlockSize:
        seen.append(ctx.width)
        return CustomBlockSize(height=20.0)

    register_block_type(
        CustomBlockType(
            type="wprobe",
            measure=measure,
            paint=lambda _ctx, _box, _data: None,
        )
    )
    create_layout_engine().layout(_doc(_custom_block("wprobe")))
    assert seen, "measure() never ran"
    assert seen[-1] == 624


def test_falls_back_to_a_placeholder_height_when_the_type_isnt_registered():
    """falls back to a placeholder height when the type isn't registered"""
    cb = _custom_block("missing")
    tree = create_layout_engine().layout(_doc(cb))
    placed = _find(tree, cb.id)
    assert placed is not None
    assert placed.custom is not None
    assert placed.custom.height == CUSTOM_BLOCK_PLACEHOLDER_H


def test_a_throwing_measure_falls_back_to_the_placeholder_height_never_crashes_layout():
    """a throwing measure falls back to the placeholder height (never crashes layout)"""

    def boom(_data: Any, _ctx: CustomBlockMeasureCtx) -> CustomBlockSize:
        raise RuntimeError("bad measure")

    register_block_type(
        CustomBlockType(
            type="boom",
            measure=boom,
            paint=lambda _ctx, _box, _data: None,
        )
    )
    cb = _custom_block("boom")
    # Must not raise - the engine catches it (and reports it on stderr).
    tree = create_layout_engine().layout(_doc(cb))
    placed = _find(tree, cb.id)
    assert placed is not None
    assert placed.custom is not None
    assert placed.custom.height == CUSTOM_BLOCK_PLACEHOLDER_H


def test_is_object_selectable_hit_test_and_object_rect_resolve_its_box():
    """is object-selectable: hit-test + object_rect resolve its box"""
    register_block_type(_box("box", 100.0))
    cb = _custom_block("box")
    tree = create_layout_engine().layout(_doc(cb))
    placed = _find(tree, cb.id)
    assert placed is not None
    assert placed.custom is not None
    cx = placed.x + 5
    cy = placed.y + 5
    # hitTestCustom + the generic selectable-object hit-test both find it.
    hit = hit_test_custom(tree, 0, cx, cy)
    assert hit is not None
    assert hit.block_id == cb.id
    selected = hit_test_selectable_object(tree, 0, cx, cy)
    assert selected is not None
    assert selected.block_id == cb.id
    # A click clearly outside the box misses.
    assert hit_test_custom(tree, 0, placed.x + placed.custom.width + 50, cy) is None
    # object_rect (drives the selection frame) returns the block's box.
    rect = object_rect(tree, cb.id)
    assert rect is not None
    assert rect.page_index == 0
    assert rect.x == placed.x
    assert rect.y == placed.y
    assert rect.width == placed.custom.width
    assert rect.height == 100


def test_set_custom_block_data_command_emits_the_op_none_for_a_non_custom_id():
    """Updating custom data emits an operation only for a custom block."""
    block = _custom_block("box")
    state = EditorState(doc=_doc(block), selection=None)
    transaction = set_custom_block_data(block.id, {"v": 2})(state)
    assert transaction is not None
    assert tuple(transaction.ops) == (SetCustomBlockDataOp(block_id=block.id, data={"v": 2}),)
    assert set_custom_block_data("missing", {})(state) is None


def test_set_custom_block_data_op_replaces_data_bumps_revision_and_its_inverse_restores_it():
    """setCustomBlockData op replaces data, bumps revision, and its inverse restores it"""
    cb = _custom_block("box", {"v": 1})
    doc = _doc(cb)
    res = apply_op(doc, SetCustomBlockDataOp(block_id=cb.id, data={"v": 2}))
    updated = res.doc.blocks[0]
    assert isinstance(updated, CustomBlock)
    assert updated.data == {"v": 2}
    assert updated.revision == cb.revision + 1  # revision bump → re-layout of just this block
    back = apply_op(res.doc, res.inverse).doc.blocks[0]
    assert isinstance(back, CustomBlock)
    assert back.data == {"v": 1}
    assert back.revision == cb.revision + 2


def test_remove_block_object_deletes_a_custom_block_drives_object_delete():
    """Removing a custom object produces an operation that deletes it."""
    block = _custom_block("box")
    doc = _doc(block)
    state = EditorState(doc=doc, selection=None)
    transaction = remove_block_object(block.id)(state)
    assert transaction is not None
    updated = doc
    for op in transaction.ops:
        updated = apply_op(updated, op).doc
    assert all(item.id != block.id for item in updated.blocks)
    assert remove_block_object("missing")(state) is None


def test_a_following_paragraph_is_pushed_below_the_custom_block():
    """a following paragraph is pushed below the custom block"""
    register_block_type(_box("tall", 300.0))
    cb = _custom_block("tall")
    para = Paragraph(
        id="p1",
        revision=0,
        runs=(Run(text="after", style=_CHAR),),
        style=_PARA_STYLE,
    )
    tree = create_layout_engine().layout(_doc(cb, para))
    c = _find(tree, cb.id)
    p = _find(tree, "p1")
    assert c is not None
    assert c.custom is not None
    assert p is not None
    assert p.y >= c.y + c.custom.height
