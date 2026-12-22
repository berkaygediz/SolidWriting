# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Group pages into reorderable sections."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.document import Block, Document, Paragraph
from solidwriting.model.ops import InsertBlockOp, Op, RemoveBlockOp, SetParaStyleOp

__all__ = [
    "PageGroup",
    "compute_page_groups",
    "delete_page_group_ops",
    "group_start_indices",
    "pin_page_break_before_ops",
    "reorder_page_groups_ops",
]


@dataclass(frozen=True, slots=True)
class PageGroup:

    #: 0-based position of this group in the document's group list.
    index: int
    #: Inclusive first/last top-level block indices into ``doc.blocks``.
    start_block: int
    end_block: int
    #: Block ids in this group, in order.
    block_ids: tuple[str, ...]
    #: LayoutTree page indices this group occupies (in order). Empty unless a
    #: tree was passed to :func:`compute_page_groups`.
    page_indices: tuple[int, ...] = ()


@dataclass(slots=True)
class _GroupW:

    index: int
    start_block: int
    end_block: int
    block_ids: list[str] = field(default_factory=list)
    page_indices: list[int] = field(default_factory=list)


def _freeze_group(g: _GroupW) -> PageGroup:
    """A mutable working group becoming the exported record."""
    return PageGroup(
        index=g.index,
        start_block=g.start_block,
        end_block=g.end_block,
        block_ids=tuple(g.block_ids),
        page_indices=tuple(g.page_indices),
    )


# ---------------------------------------------------------------------------
# type guards for paragraph and break predicates.


def _is_para(b: Block | None) -> Paragraph | None:
    return b if isinstance(b, Paragraph) else None


def _has_section_break(b: Block | None) -> bool:
    return isinstance(b, Paragraph) and b.style.section_break is not None


def _has_page_break_before(b: Block | None) -> bool:
    return isinstance(b, Paragraph) and b.style.page_break_before is True


def group_start_indices(doc: Document) -> tuple[int, ...]:
    """
    The top-level block indices at which a new page group begins.
    """
    starts: list[int] = []
    blocks = doc.blocks
    for i in range(len(blocks)):
        if i == 0 or _has_page_break_before(blocks[i]) or _has_section_break(blocks[i - 1]):
            starts.append(i)
    return tuple(starts)


def compute_page_groups(doc: Document, tree: LayoutTree | None = None) -> tuple[PageGroup, ...]:
    """Split the document into page groups - the movable units for reordering. Pass the current
    LayoutTree to (a) fill each unit's ``page_indices`` and (b) MERGE model groups that don't
    actually begin a fresh page.

    The model's hard-break boundaries (``page_break_before`` / section start) USUALLY coincide
    with page boundaries, but not always: a section break followed by an effectively-hidden
    paragraph is layout-skipped, so the "next" group renders on the SAME page as the previous
    one. Those groups are one visual page and must move together - otherwise dragging one
    """
    starts = group_start_indices(doc)
    groups: list[_GroupW] = []
    for g in range(len(starts)):
        start_block = starts[g]
        end_block = (starts[g + 1] if g + 1 < len(starts) else len(doc.blocks)) - 1
        groups.append(
            _GroupW(
                index=g,
                start_block=start_block,
                end_block=end_block,
                block_ids=[b.id for b in doc.blocks[start_block : end_block + 1]],
            )
        )
    if tree is None:
        return tuple(_freeze_group(g) for g in groups)
    units = _merge_to_visual_pages(tree, groups)
    _assign_pages(tree, units)
    return tuple(_freeze_group(g) for g in units)


def _merge_to_visual_pages(tree: LayoutTree, groups: Sequence[_GroupW]) -> list[_GroupW]:
    """
    Merge each model group that does not begin a fresh page into the unit
    before it, so a movable unit is exactly what renders together as a page-run.
    """
    page_first: set[str] = set()
    for page in tree.pages:
        first = page.blocks[0] if page.blocks else None
        if first is not None:
            page_first.add(first.block_id)
    units: list[_GroupW] = []
    for g in groups:
        prev = units[-1] if units else None
        # An empty group has no first id, so it is never in pageFirst and
        # merges; the None-in-set guard below matches that behaviour.
        first_id = g.block_ids[0] if g.block_ids else None
        if prev is not None and first_id not in page_first:
            prev.end_block = g.end_block
            prev.block_ids.extend(g.block_ids)
        else:
            units.append(
                _GroupW(
                    index=len(units),
                    start_block=g.start_block,
                    end_block=g.end_block,
                    block_ids=list(g.block_ids),
                )
            )
    return units


def _assign_pages(tree: LayoutTree, groups: Sequence[_GroupW]) -> None:
    """
    Attach each rendered page to the unit that owns its first placed body
    block. After merging, every page's first block belongs to exactly one unit.
    """
    group_of: dict[str, int] = {}
    for gi, g in enumerate(groups):
        for block_id in g.block_ids:
            group_of[block_id] = gi
    for page in tree.pages:
        first = page.blocks[0] if page.blocks else None
        owner = group_of.get(first.block_id) if first is not None else None
        if owner is not None:
            groups[owner].page_indices.append(page.index)


def _seam_break_ops(
    by_id: dict[str, Block],
    ids: Sequence[str],
    required_start_ids: dict[str, None],
) -> tuple[Op, ...]:
    """Seam-normalization ops for a reordered body (given as ``ids`` in final order, with
    ``required_start_ids`` the block ids that MUST begin a fresh page - every group start plus
    the moved content's first block). For each required start except the one at document
    position 0, guarantee a leading hard break: a section break on the preceding block already
    does it, otherwise pin ``page_break_before`` on the (paragraph) first block. Redundant
    breaks are inert (the engine no-ops ``page_break_before`` at page top), and the very first
    block's now-inert break is stripped so a reordered doc exports clean. We never touch
    section-break paragraphs - the reorder leaves those in place - so no other section's
    """
    pos_of = {block_id: i for i, block_id in enumerate(ids)}
    pin: dict[str, None] = {}
    strip: dict[str, None] = {}
    for block_id in required_start_ids:
        i = pos_of.get(block_id)
        if i is None:
            continue
        b = by_id.get(block_id)
        if i == 0:
            if _has_page_break_before(b):
                strip[block_id] = None
            continue
        # section break already starts a page
        if _has_section_break(by_id.get(ids[i - 1])):
            continue
        if _has_page_break_before(b):  # already breaks
            continue
        if _is_para(b) is not None:
            pin[block_id] = None
    ops: list[Op] = []
    for block_id in pin:
        ops.append(SetParaStyleOp(block_id=block_id, patch={"page_break_before": True}))
    for block_id in strip:
        if block_id not in pin:
            ops.append(SetParaStyleOp(block_id=block_id, patch={"page_break_before": False}))
    return tuple(ops)


def pin_page_break_before_ops(doc: Document, block_id: str) -> tuple[Op, ...]:
    """
    Ops to pin an explicit ``page_break_before`` on a paragraph (the
    layout-verified repair for a group that merged onto the previous page after
    a reorder - usually a section-chain disruption or a skipped hidden first
    paragraph). No-op if the block isn't a paragraph or already carries the
    break.
    """
    b = next((x for x in doc.blocks if x.id == block_id), None)
    if _is_para(b) is None or _has_page_break_before(b):
        return ()
    return (SetParaStyleOp(block_id=block_id, patch={"page_break_before": True}),)


def _index_of(blocks: Sequence[Block], block_id: str) -> int:
    for i, b in enumerate(blocks):
        if b.id == block_id:
            return i
    return -1


def reorder_page_groups_ops(
    doc: Document, first_id: str, last_id: str, anchor_id: str | None
) -> tuple[Op, ...]:
    """Ops that move the contiguous block range ``[first_id..last_id]`` (a movable unit) so it
    lands immediately before ``anchorId`` (or at the document end when ``None``). Emits a
    remove+insert batch plus seam-normalization breaks. Returns ``()`` for an invalid range, a
    drop into itself, or a no-op (already in that position).

    Section-boundary safety: if the range ends in a section-break paragraph, that terminator
    is LEFT in place - moving it would relocate the section boundary and reflow OTHER sections
    (e.g. split a Table of Contents that isn't being moved). Only the content before it
    """
    blocks = doc.blocks
    from_i = _index_of(blocks, first_id)
    to_i = _index_of(blocks, last_id)
    if from_i < 0 or to_i < from_i:
        return ()

    by_id: dict[str, Block] = {b.id: b for b in blocks}
    moved_ids = [b.id for b in blocks[from_i : to_i + 1]]
    last_b = by_id.get(moved_ids[-1])
    if isinstance(last_b, Paragraph) and last_b.style.section_break is not None:
        moved_ids = moved_ids[:-1]
    if not moved_ids:
        return ()

    moved_set = set(moved_ids)
    if anchor_id is not None and anchor_id in moved_set:  # dropped into itself
        return ()
    after_removal = [b.id for b in blocks if b.id not in moved_set]
    if anchor_id is None:
        insert_pos = len(after_removal)
    elif anchor_id in after_removal:
        insert_pos = after_removal.index(anchor_id)
    else:
        insert_pos = -1
    if insert_pos < 0:
        return ()

    result_ids = list(after_removal)
    result_ids[insert_pos:insert_pos] = moved_ids
    if len(result_ids) == len(blocks) and all(
        rid == blocks[i].id for i, rid in enumerate(result_ids)
    ):
        return ()  # unchanged

    ops: list[Op] = []
    for block_id in moved_ids:
        ops.append(RemoveBlockOp(block_id=block_id))
    for k, block_id in enumerate(moved_ids):
        ops.append(
            InsertBlockOp(index=insert_pos + k, block=by_id[block_id], where="body")
        )

    # Boundaries that must still begin a fresh page: the ORIGINAL group starts
    # (so a page stays distinct even if it loses its section-break predecessor),
    # the group starts of the reordered body, and the moved content's first
    # block. dict = insertion-ordered Set.
    required: dict[str, None] = {}
    for i in group_start_indices(doc):
        required[blocks[i].id] = None
    for i, rid in enumerate(result_ids):
        b = by_id.get(rid)
        prev = by_id.get(result_ids[i - 1]) if i > 0 else None
        if i == 0 or _has_page_break_before(b) or _has_section_break(prev):
            required[rid] = None
    required[moved_ids[0]] = None
    for op in _seam_break_ops(by_id, result_ids, required):
        ops.append(op)
    return tuple(ops)


def delete_page_group_ops(doc: Document, first_id: str, last_id: str) -> tuple[Op, ...]:
    """
    Ops that delete the contiguous block range ``[first_id..last_id]`` (a movable
    unit). Returns ``()`` when that would empty the document. Strips a trailing
    section break the deletion would leave as the document's last block (which
    would show as an empty section), and a now-inert leading break when the
    first block is removed.
    """
    blocks = doc.blocks
    from_i = _index_of(blocks, first_id)
    to_i = _index_of(blocks, last_id)
    if from_i < 0 or to_i < from_i:
        return ()
    moved_ids = [b.id for b in blocks[from_i : to_i + 1]]
    if len(moved_ids) >= len(blocks):
        return ()  # never empty the document
    removed = set(moved_ids)
    ops: list[Op] = [RemoveBlockOp(block_id=block_id) for block_id in moved_ids]

    remaining = [b for b in blocks if b.id not in removed]
    last_b = remaining[-1] if remaining else None
    last_para = _is_para(last_b)
    if last_para is not None and last_para.style.section_break is not None:
        ops.append(SetParaStyleOp(block_id=last_para.id, patch={"section_break": None}))
    if from_i == 0:
        first = remaining[0] if remaining else None
        first_para = _is_para(first)
        if first_para is not None and first_para.style.page_break_before is True:
            ops.append(
                SetParaStyleOp(block_id=first_para.id, patch={"page_break_before": False})
            )
    return tuple(ops)
