# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for interactive crop (a:srcRect).

``setImageCropCmd`` writes the 0..1 crop insets onto the selected image as ONE
``setImageProps`` op (its inverse is the undo), accepts ``None`` to clear, takes
a ``transient`` origin for live previews and clamps malformed insets at the op
boundary."""

from __future__ import annotations

from solidwriting.editor.commands import set_image_crop_cmd
from solidwriting.editor.state import EditorState, Transaction
from solidwriting.model.document import Document, ImageBlock, ImageCrop, PageMargins, SectionProps
from solidwriting.model.ops import apply_op

# --- builders -----------------------

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

CROP = ImageCrop(left=0.1, top=0.2, right=0.05, bottom=0.15)


def img(block_id: str, crop: ImageCrop | None = None) -> ImageBlock:
    return ImageBlock(
        id=block_id,
        revision=0,
        src="sw-image:x",
        width_px=100,
        height_px=100,
        align="center",
        crop=crop,
    )


def doc_of(*blocks: ImageBlock) -> Document:
    return Document(section=SECTION, blocks=blocks)


def image_of(doc: Document, block_id: str) -> ImageBlock:
    for b in doc.blocks:
        if b.id == block_id:
            assert isinstance(b, ImageBlock)
            return b
    raise AssertionError(f"image {block_id} not found")


def trn_of(state: EditorState, cmd: object) -> Transaction:
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "no transaction"
    return trn




def test_writes_the_crop_insets_onto_the_selected_image() -> None:
    """writes the crop insets onto the selected image"""
    trn = trn_of(EditorState(doc=doc_of(img("a")), selection=None), set_image_crop_cmd("a", CROP))
    doc = doc_of(img("a"))
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    assert image_of(doc, "a").crop == CROP


def test_is_one_undoable_step_the_op_inverse_restores_the_prior_un_cropped_state() -> None:
    """is one undoable step: the op inverse restores the prior (un-cropped) state"""
    base = doc_of(img("a"))
    trn = trn_of(EditorState(doc=base, selection=None), set_image_crop_cmd("a", CROP))
    res = apply_op(base, trn.ops[0])
    assert image_of(res.doc, "a").crop == CROP
    undone = apply_op(res.doc, res.inverse).doc
    assert image_of(undone, "a").crop is None  # back to no crop


def test_clears_an_existing_crop_when_passed_none_and_undo_restores_it() -> None:
    """Clears an existing crop when passed None, and undo restores it."""
    base = doc_of(img("a", CROP))
    trn = trn_of(EditorState(doc=base, selection=None), set_image_crop_cmd("a", None))
    res = apply_op(base, trn.ops[0])
    assert image_of(res.doc, "a").crop is None
    undone = apply_op(res.doc, res.inverse).doc
    assert image_of(undone, "a").crop == CROP


def test_bails_no_transaction_when_the_target_id_is_not_an_image() -> None:
    """bails (no transaction) when the target id is not an image"""
    assert (
        set_image_crop_cmd("nope", CROP)(EditorState(doc=doc_of(img("a")), selection=None)) is None
    )


def test_supports_a_transient_origin_for_live_previews_no_committed_step() -> None:
    """supports a transient origin for live previews (no committed step)"""
    trn = trn_of(
        EditorState(doc=doc_of(img("a")), selection=None),
        set_image_crop_cmd("a", CROP, "transient"),
    )
    assert trn.origin == "transient"


def test_normalizes_out_of_range_window_collapsing_insets_at_the_op_boundary() -> None:
    """normalizes out-of-range / window-collapsing insets at the op boundary"""
    # A malformed local/remote patch (negative + a collapsing left/right pair) must
    # not persist an impossible crop: insets clamp into [0,1) with a non-empty window.
    base = doc_of(img("a"))
    trn = trn_of(
        EditorState(doc=base, selection=None),
        set_image_crop_cmd("a", ImageCrop(left=0.8, top=-0.5, right=0.8, bottom=2)),
    )
    out = image_of(apply_op(base, trn.ops[0]).doc, "a").crop
    assert out is not None
    assert out.top == 0  # negative clamped to 0
    assert out.bottom < 1  # >1 clamped below 1
    assert out.left + out.right < 1  # visible window stays non-empty
