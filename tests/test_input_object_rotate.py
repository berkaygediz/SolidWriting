# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for angle math + rotate command.

UTF-16 discipline: every assertion here is degrees, crop-free geometry or a
rotation field - no text offsets (no ``u16_len`` site)."""

from __future__ import annotations

from solidwriting.input.object_controller import (
    ROTATE_GLYPH,
    normalize_deg,
    pointer_angle_deg,
    rotation_from_drag,
    snap_rotation,
)
from solidwriting.model.document import Document, ImageBlock, PageMargins, SectionProps
from solidwriting.model.ops import ImagePropsPatch, SetImagePropsOp, apply_op

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def img(rotation: float | None = None) -> ImageBlock:
    """Img."""
    return ImageBlock(
        kind="image",
        id="i",
        revision=0,
        src="sw-image:x",
        width_px=100,
        height_px=80,
        align="center",
        rotation=rotation,
    )


def doc_of(block: ImageBlock) -> Document:
    return Document(section=SECTION, blocks=(block,))


def image_of(doc: Document) -> ImageBlock:
    block = doc.blocks[0]
    assert isinstance(block, ImageBlock)
    return block




def test_normalize_deg_wraps_into_the_zero_to_360_interval():
    assert normalize_deg(0) == 0
    assert normalize_deg(370) == 10
    assert normalize_deg(-30) == 330
    assert normalize_deg(360) == 0
    assert normalize_deg(720 + 45) == 45


def test_snap_rotation_snaps_to_the_nearest_15_degrees_only_when_held():
    assert snap_rotation(22, False) == 22  # free drag - unchanged
    assert snap_rotation(22, True) == 15  # snaps down
    assert snap_rotation(23, True) == 30  # snaps up
    assert snap_rotation(7, True) == 0  # nearest grid line
    assert snap_rotation(52, True, 45) == 45  # custom step


def test_pointer_angle_deg_is_a_y_down_clockwise_atan2_about_the_center():
    """pointerAngleDeg is a y-down clockwise atan2 about the center"""
    assert pointer_angle_deg(0, 0, 10, 0) == 0  # due right
    assert pointer_angle_deg(0, 0, 0, 10) == 90  # straight down (y-down)
    assert pointer_angle_deg(0, 0, -10, 0) == 180  # due left
    assert pointer_angle_deg(0, 0, 0, -10) == -90  # straight up


def test_rotation_from_drag_adds_the_swept_pointer_angle_to_the_start_rotation():
    """rotationFromDrag adds the swept pointer angle to the start rotation"""
    # Pointer sweeps 0° → 30° with no starting rotation → 30°.
    assert rotation_from_drag(0, 0, 30, False) == 30
    # Starting at 40°, pointer sweeps 10° → 90° (+80°) → 120°.
    assert rotation_from_drag(40, 10, 90, False) == 120
    # Sweeping backwards past zero normalizes into [0,360).
    assert rotation_from_drag(10, 0, -30, False) == 340


def test_rotation_from_drag_snaps_the_result_to_15_degrees_when_shift_is_held():
    """rotationFromDrag snaps the result to 15° when Shift is held"""
    assert rotation_from_drag(0, 0, 22, True) == 15
    assert rotation_from_drag(0, 0, 38, True) == 45
    # Snap applies to the absolute result, not the delta.
    assert rotation_from_drag(7, 0, 5, True) == 15  # 12 → nearest 15




def test_sets_a_rotation_on_an_unrotated_image():
    res = apply_op(
        doc_of(img()),
        SetImagePropsOp(block_id="i", patch=ImagePropsPatch(rotation=18)),
    )
    assert image_of(res.doc).rotation == 18


def test_none_clears_the_rotation():
    res = apply_op(
        doc_of(img(30)),
        SetImagePropsOp(block_id="i", patch=ImagePropsPatch(rotation=None)),
    )
    assert image_of(res.doc).rotation is None  


def test_is_undoable_back_to_the_prior_rotation():
    set_res = apply_op(
        doc_of(img(15)),
        SetImagePropsOp(block_id="i", patch=ImagePropsPatch(rotation=90)),
    )
    assert image_of(set_res.doc).rotation == 90
    undone = apply_op(set_res.doc, set_res.inverse).doc
    assert image_of(undone).rotation == 15  # inverse restores the old angle


def test_undo_of_a_set_from_none_clears_the_field_again():
    set_res = apply_op(
        doc_of(img()),
        SetImagePropsOp(block_id="i", patch=ImagePropsPatch(rotation=45)),
    )
    undone = apply_op(set_res.doc, set_res.inverse).doc
    assert image_of(undone).rotation is None  




def test_rotate_glyph_is_a_well_formed_single_color_svg_renders_in_the_handle():
    """ICONS.rotate is a well-formed single-color svg (renders in the handle)"""

    glyph = ROTATE_GLYPH
    assert glyph.startswith("<svg")
    assert 'viewBox="0 0 16 16"' in glyph
    assert 'stroke="currentColor"' in glyph
    assert "<path" in glyph
