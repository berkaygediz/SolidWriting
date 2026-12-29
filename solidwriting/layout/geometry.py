# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Geometry queries over the LayoutTree - read-only input-layer math."""

from __future__ import annotations

import bisect
import math
import weakref
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from unified_libs.unicode_text.segmenter import graphemes
from unified_libs.unicode_text.utf16 import u16_len, u16_slice

from solidwriting.layout.layout_tree import (
    CellRotation,
    InlineFragment,
    LayoutTree,
    LineBox,
    Page,
    PlacedBlock,
    PlacedImage,
    PlacedShape,
    PlacedTableCell,
)
from solidwriting.layout.metrics import char_style_to_font, measure_text_width
from solidwriting.layout.paint_style import width_scale
from solidwriting.model.position import DocPosition, DocSelection

__all__ = [
    "BandScope",
    "CaretRect",
    "CellHit",
    "ColumnBoundaryHit",
    "DocumentEdges",
    "GeoScope",
    "InlineEquationRange",
    "LineEdges",
    "ObjectHit",
    "Rect",
    "RowBoundaryHit",
    "ShapeScope",
    "TableCornerHit",
    "TableMoveHandleHit",
    "caret_rect",
    "cell_range_rects",
    "clear_geometry_caches",
    "compare_positions",
    "document_edges",
    "hit_test",
    "hit_test_behind_object",
    "hit_test_cell",
    "hit_test_column_boundary",
    "hit_test_custom",
    "hit_test_equation",
    "hit_test_object",
    "hit_test_row_boundary",
    "hit_test_selectable_object",
    "hit_test_shape",
    "hit_test_table_corner",
    "hit_test_table_move_handle",
    "inline_equation_at",
    "line_edges",
    "link_at",
    "list_selectable_objects",
    "object_rect",
    "point_on_text",
    "shape_text_at",
    "position_in_table_column",
    "position_on_adjacent_line",
    "selection_rects",
    "space_mark_xs",
    "table_move_affordance",
    "visual_caret_step",
]


@dataclass(frozen=True, slots=True)
class CaretRect:
    """Placement of the caret bar on a page.

    """

    page_index: int
    x: float
    y: float
    height: float
    #: Rotation (radians) for a caret inside a vertical-text cell - the painter
    #: rotates the bar about its center so it follows the text angle instead of
    #: staying upright. Absent/0 for normal horizontal text.
    angle: float | None = None


@dataclass(frozen=True, slots=True)
class Rect:
    """A page rectangle.

    """

    page_index: int
    x: float
    y: float
    width: float
    height: float


# ---------------------------------------------------------------------------
# Vertical-text cells (w:textDirection tbRl/btLr): the cell's blocks/lines carry
# LOCAL (pre-rotation) coordinates; the cell's `rotation` (translate origin +
# angle) maps them to the page. Hit-testing inverse-rotates the click; caret /
# selection forward-rotate their local results back to page coordinates.
# (Rotation record: CellRotation, mirroring PlacedTableCell["rotation"].)


def _rot_page_to_local(rot: CellRotation, px: float, py: float) -> tuple[float, float]:
    """Page point → a rotated cell's local frame.

    """
    cos = math.cos(rot.angle)
    sin = math.sin(rot.angle)
    dx = px - rot.origin_x
    dy = py - rot.origin_y
    return (dx * cos + dy * sin, -dx * sin + dy * cos)


def _rot_local_to_page(rot: CellRotation, lx: float, ly: float) -> tuple[float, float]:
    """A rotated cell's local point → the page.

    """
    cos = math.cos(rot.angle)
    sin = math.sin(rot.angle)
    return (rot.origin_x + lx * cos - ly * sin, rot.origin_y + lx * sin + ly * cos)


def _rot_rect_to_page(
    rot: CellRotation, lx: float, ly: float, w: float, h: float, page_index: int
) -> Rect:
    """Axis-aligned page bounding box of a local rect under a cell rotation.

    """
    corners = (
        _rot_local_to_page(rot, lx, ly),
        _rot_local_to_page(rot, lx + w, ly),
        _rot_local_to_page(rot, lx, ly + h),
        _rot_local_to_page(rot, lx + w, ly + h),
    )
    # folds ±Infinity over the four corners; four corners always exist, so
    # min()/max() over them is equivalent.
    min_x = min(c[0] for c in corners)
    min_y = min(c[1] for c in corners)
    max_x = max(c[0] for c in corners)
    max_y = max(c[1] for c in corners)
    return Rect(page_index=page_index, x=min_x, y=min_y, width=max_x - min_x, height=max_y - min_y)


# ---------------------------------------------------------------------------
# Flattened line list (document order), cached per tree


@dataclass(frozen=True, slots=True)
class _LineEntry:
    """One line of the flattened index.

    """

    page_index: int
    block: PlacedBlock
    line: LineBox
    #: Paragraph-text offsets covered by this line (empty line: 0..0).
    start_offset: int
    end_offset: int
    #: The table cell this line lives in, if any - shared by reference across all
    #: of the cell's lines so hit-testing can pin a click to its cell.
    cell: PlacedTableCell | None = None


@dataclass(frozen=True, slots=True)
class _TreeIndex:

    entries: tuple[_LineEntry, ...]
    #: Block id -> indexes into entries, in order.
    by_block: dict[str, tuple[int, ...]]
    #: Block id -> document-order ordinal, for cross-block position comparison.
    block_order: dict[str, int]


@dataclass(frozen=True, slots=True)
class _PageBlocks:
    """A page's placed blocks passed to ``_build_index``."""

    page_index: int
    blocks: tuple[PlacedBlock, ...]


@dataclass(frozen=True, slots=True)
class BandScope:
    """Story-editing scope: limit every query to ONE page's margin band. The same
    band block ids repeat on every page, so an unscoped lookup would be
    ambiguous - the scope pins queries to the page being edited.

    """

    band: Literal["header", "footer"]
    page_index: int


@dataclass(frozen=True, slots=True)
class ShapeScope:
    """Shape text-box editing scope: limit every query to ONE drawing shape's
    nested text sub-flow (wps:txbx). Its paragraphs are laid out in the shape's
    LOCAL frame; the scoped index shifts them to absolute page coords so
    caret/hit-test/selection all work through the SAME geometry queries, with
    the shape's text invisible to normal body hit-testing (like a band story).
    

    """

    shape: str
    page_index: int


#: A restricted-query scope: a margin-band story OR a shape text box. Only
#: ``_get_index`` reads the discriminant; every other query passes it through.
GeoScope = BandScope | ShapeScope


class _IdentityCache[T]:
    """Identity-keyed bounded LRU cache.

    Entries are keyed by ``id(obj)`` and keep a strong reference to the
    object, so ids cannot be reused after garbage collection while the entry
    lives. A cache hit moves to the most-recent end; at capacity the least
    recently used entry is evicted. Eviction only causes a cached value to be
    recomputed, never changes query results.
    """

    __slots__ = ("_capacity", "_data")

    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._data: dict[int, tuple[object, T]] = {}

    def get(self, obj: object) -> T | None:
        key = id(obj)
        hit = self._data.get(key)
        if hit is None:
            return None
        if hit[0] is not obj:
            # Unreachable while the stored strong ref is alive (an id can only
            # be recycled once the referent dies) - defensive, never wrong.
            return None
        self._data[key] = self._data.pop(key)  # LRU touch (MRU re-insert)
        return hit[1]

    def set(self, obj: object, value: T) -> None:
        key = id(obj)
        self._data.pop(key, None)
        while len(self._data) >= self._capacity:
            self._data.pop(next(iter(self._data)))  # evict least-recently-used
        self._data[key] = (obj, value)

    def clear(self) -> None:
        """Drop every entry (used when the measure context swaps: cluster
        advances measured through the old context must not outlive it)."""
        self._data.clear()


_TREE_CACHE_CAPACITY = 16
_CLUSTER_CACHE_CAPACITY = 4096

_index_cache: _IdentityCache[_TreeIndex] = _IdentityCache(_TREE_CACHE_CAPACITY)
#: Last merge + its exact per-page contrib tuple. A keystroke rebuilds ONE
#: page (freeze reuse) but mints a fresh tree, so the per-tree LRU above
#: never hits when it matters; the fast path below detects the
#: one-changed-page case by identity and splices instead of re-merging.
_merge_memo: tuple[tuple[_PageContrib, ...], _TreeIndex] | None = None
_band_index_cache: _IdentityCache[dict[str, _TreeIndex]] = _IdentityCache(_TREE_CACHE_CAPACITY)
_object_rect_cache: _IdentityCache[dict[str, Rect]] = _IdentityCache(_TREE_CACHE_CAPACITY)


_PAGE_INDEX_CACHE_CAPACITY = 1024


@dataclass(frozen=True, slots=True)
class _PageContrib:
    """One page's index slice: its entries plus per-block LOCAL index maps."""

    entries: tuple[_LineEntry, ...]
    by_block: dict[str, tuple[int, ...]]
    #: Block ids of the page in first-seen order (merge preserves doc order).
    block_order: tuple[str, ...]


_page_index_cache: _IdentityCache[_PageContrib] = _IdentityCache(
    _PAGE_INDEX_CACHE_CAPACITY
)

#: repeated caret/arrow/selection queries resolve the same body block
#: over and over. At 64k pages a cold `_resolve_body_position` scan is ~50-115ms,
#: and a selection drag asks for both endpoints on every move. A full
#: block->page dict would cost ~60-70MB, so this keeps a tiny per-tree hint map
#: instead: only blocks the user actually touched, capped, and never a strong
#: tree reference (the weakref callback drops the whole entry when the tree
#: dies). `LayoutTree` opts into `weakref_slot` for exactly this cache.
_BODY_HINT_TREE_CAPACITY = 8
_BODY_HINT_BLOCK_CAPACITY = 4096

_body_page_hints: dict[int, tuple[weakref.ref[LayoutTree], dict[str, int]]] = {}


def _body_page_hint(tree: LayoutTree, block_id: str) -> int | None:
    """A earlier resolved page for ``block_id`` in THIS tree, if any."""
    entry = _body_page_hints.get(id(tree))
    if entry is None:
        return None
    ref, hints = entry
    if ref() is not tree:
        # id() reuse after the old tree died before its callback ran.
        _body_page_hints.pop(id(tree), None)
        return None
    return hints.get(block_id)


def _remember_body_page(tree: LayoutTree, block_id: str, page_index: int) -> None:
    """Record a resolved block page in the tiny per-tree hint map."""
    key = id(tree)
    entry = _body_page_hints.get(key)
    if entry is not None and entry[0]() is not tree:
        entry = None
    if entry is None:
        while len(_body_page_hints) >= _BODY_HINT_TREE_CAPACITY:
            oldest = next(iter(_body_page_hints))
            if oldest == key:
                break
            _body_page_hints.pop(oldest, None)
        hints: dict[str, int] = {}

        def _drop(ref: weakref.ref[LayoutTree], *, key: int = key) -> None:
            live = _body_page_hints.get(key)
            if live is not None and live[0] is ref:
                _body_page_hints.pop(key, None)

        _body_page_hints[key] = (weakref.ref(tree, _drop), hints)
    else:
        hints = entry[1]
    if len(hints) >= _BODY_HINT_BLOCK_CAPACITY and block_id not in hints:
        hints.pop(next(iter(hints)), None)
    hints[block_id] = page_index


#: a caret move to a NEW block had no hint and paid the full 64k-page
#: scan (~280ms). Imported block ids are ``i<global counter>`` in document
#: order, so the maximum id on each page is a non-decreasing key: one small
#: array (64k ints, ~0.5MB) lets a new block be found with a binary search.
#: The array is built once per tree and validated (numeric ids, monotonic page
#: maxima); any mismatch disables it and the exact scan still runs.
_BODY_SCAN_TREE_CAPACITY = 8
_body_page_maxes: dict[int, tuple[weakref.ref[LayoutTree], tuple[int, ...] | None]] = {}


def _block_ids(block: PlacedBlock) -> Iterable[str]:
    """Every block id the body index may carry, table cells one level deep."""
    yield block.block_id
    table = block.table
    if table is not None:
        for row in table.rows:
            for cell in row.cells:
                for child in cell.blocks:
                    yield child.block_id


def _numeric_block_id(block_id: str) -> int | None:
    """``i<digits>`` -> the integer, else None (custom ids are not ordered)."""
    if not block_id.startswith("i"):
        return None
    suffix = block_id[1:]
    if not suffix.isdigit():
        return None
    return int(suffix)


def _body_page_maxes_for(tree: LayoutTree) -> tuple[int, ...] | None:
    """The highest block id seen up to each page, or None when not orderable."""
    key = id(tree)
    entry = _body_page_maxes.get(key)
    if entry is not None:
        ref, cached = entry
        if ref() is tree:
            return cached
        _body_page_maxes.pop(key, None)
    maxes: list[int] = []
    previous = 0
    for page in tree.pages:
        # Ids are minted in document order, so a page's highest id is its LAST
        # numeric one: read a handful of ids per page instead of parsing every
        # id in the document (the 904k-block fixture spent ~2s in
        # `_numeric_block_id` alone). A page whose trailing blocks carry custom
        # ids walks back until it finds one, and `_body_page_from_maxes`
        # validates the page it lands on, so a wrong hint only costs the exact
        # scan - never a wrong answer.
        page_max = previous
        for block in reversed(page.blocks):
            number = None
            for block_id in reversed(tuple(_block_ids(block))):
                number = _numeric_block_id(block_id)
                if number is not None:
                    break
            if number is not None:
                page_max = max(previous, number)
                break
        maxes.append(page_max)
        previous = page_max
    result = tuple(maxes)
    while len(_body_page_maxes) >= _BODY_SCAN_TREE_CAPACITY:
        oldest = next(iter(_body_page_maxes))
        if oldest == key:
            break
        _body_page_maxes.pop(oldest, None)

    def _drop(ref: weakref.ref[LayoutTree], *, key: int = key) -> None:
        live = _body_page_maxes.get(key)
        if live is not None and live[0] is ref:
            _body_page_maxes.pop(key, None)

    _body_page_maxes[key] = (weakref.ref(tree, _drop), result)
    return result


def _body_page_from_maxes(tree: LayoutTree, block_id: str) -> int | None:
    """Binary-search the page-max array, then validate the page carries it."""
    number = _numeric_block_id(block_id)
    if number is None:
        return None
    maxes = _body_page_maxes_for(tree)
    if maxes is None:
        return None
    page_index = bisect.bisect_left(maxes, number)
    if page_index >= len(tree.pages):
        return None
    if not _page_has_block(tree.pages[page_index], block_id):
        return None
    return page_index


def _line_offsets(line: LineBox) -> tuple[int, int]:
    """The logical [start, end] model offsets a line paints.

    Fragments are stored in VISUAL order, so on a bidi-reordered line the
    first/last fragment offsets can run backwards. Scan for the logical
    min/max; an empty line uses its ``empty_offset``. Shared by the tree index
    and the optimistic caret preview so both pick the same line.
    """
    if len(line.fragments) == 1:
        frag = line.fragments[0]
        return frag.start_offset, frag.end_offset
    if line.fragments:
        return (
            min(f.start_offset for f in line.fragments),
            max(f.end_offset for f in line.fragments),
        )
    empty = line.empty_offset if line.empty_offset is not None else 0
    return empty, empty


def _index_page_blocks(
    page_index: int,
    blocks: Sequence[PlacedBlock],
    index_band_tables: bool,
) -> _PageContrib:
    """Index one page's block list into a cacheable slice."""
    entries: list[_LineEntry] = []
    by_block: dict[str, list[int]] = {}
    block_order: list[str] = []

    def index_block(
        block: PlacedBlock,
        depth: int = 0,
        cell: PlacedTableCell | None = None,
    ) -> None:
        if block.table is not None:
            # Cell paragraphs are regular PlacedBlocks - index them in cell order
            # and every caret/selection query works inside tables with no special
            # cases. (Band tables stay unindexed; NESTED tables render but their
            # inner cells are read-only - the paragraph locator only goes one
            # level deep.)
            if not index_band_tables or depth > 0:
                return
            for row in block.table.rows:
                for c in row.cells:
                    for cb in c.blocks:
                        index_block(cb, depth + 1, c)
            return
        if block.image is not None:
            return  # images carry no lines
        if block.block_id not in by_block:
            block_order.append(block.block_id)
            by_block[block.block_id] = []
        line_idxs = by_block[block.block_id]
        for line in block.lines:
            # Fragments are stored in VISUAL order, so on a bidi-reordered
            # (RTL/mixed) line fragments[0]/[last] are the visually-, not
            # logically-, first/last - their offsets can run backwards. Scan for
            # the logical min/max so line ownership lookup, the caret's line
            # pick, and selection rects stay correct on multi-run RTL lines.
            # (Single-fragment & LTR lines are unaffected: min/max == first/last
            # always overwrites the seed, so min()/max() is equivalent.
            start_offset, end_offset = _line_offsets(line)
            line_idxs.append(len(entries))
            entries.append(
                _LineEntry(
                    page_index=page_index,
                    block=block,
                    line=line,
                    start_offset=start_offset,
                    end_offset=end_offset,
                    cell=cell,
                )
            )

    for block in blocks:
        index_block(block)
    return _PageContrib(
        entries=tuple(entries),
        by_block={k: tuple(v) for k, v in by_block.items()},
        block_order=tuple(block_order),
    )


def _merge_contribs(contribs: Sequence[_PageContrib]) -> _TreeIndex:
    """Concatenate page slices into the whole-tree index.

    INVARIANT: ``entries`` is sorted by page_index - contribs are merged
    first-to-last and every entry of a page is appended before the next page
    starts, so each page's lines form one contiguous span. ``_page_span``'s
    binary search (and the ``earlier = entries[span.start - 1]`` derivation in
    ``hit_test``) depend on this; don't reorder the merge without updating them.
    """
    entries: list[_LineEntry] = []
    by_block: dict[str, list[int]] = {}
    block_order: dict[str, int] = {}
    for contrib in contribs:
        base = len(entries)
        entries.extend(contrib.entries)
        for block_id, idxs in contrib.by_block.items():
            slot = by_block.get(block_id)
            if slot is None:
                by_block[block_id] = [i + base for i in idxs]
            else:
                slot.extend(i + base for i in idxs)
        for block_id in contrib.block_order:
            if block_id not in block_order:
                block_order[block_id] = len(block_order)
    return _TreeIndex(
        entries=tuple(entries),
        by_block={k: tuple(v) for k, v in by_block.items()},
        block_order=block_order,
    )


def _build_index(page_blocks: Iterable[_PageBlocks], index_band_tables: bool) -> _TreeIndex:
    """Flatten pages into document-ordered line entries (see ``_merge_contribs``)."""
    return _merge_contribs(
        [
            _index_page_blocks(pb.page_index, pb.blocks, index_band_tables)
            for pb in page_blocks
        ]
    )


def _lower_bound_page(entries: Sequence[_LineEntry], p: int) -> int:
    """Index of the first entry whose page_index >= p.

    first-to-last, so entries are sorted by page_index and one page's lines form
    a contiguous span.
    """
    lo = 0
    hi = len(entries)
    while lo < hi:
        mid = (lo + hi) >> 1
        if entries[mid].page_index < p:
            lo = mid + 1
        else:
            hi = mid
    return lo


def _page_span(idx: _TreeIndex, page_index: int) -> tuple[int, int]:
    """The contiguous [start, end) entry range of one page.

    (hit-testing, hover probes) iterate this span instead of every line in the
    document, so a click/hover costs O(lines on the page), not O(lines in doc).
    """
    return (
        _lower_bound_page(idx.entries, page_index),
        _lower_bound_page(idx.entries, page_index + 1),
    )


def _page_contrib(page: Page) -> _PageContrib:
    """One body page's index slice, cached per Page identity.

    Relayout reuses untouched ``Page`` objects (the engine's freeze reuse), so
    after a keystroke only the edited page's slice rebuilds - the tree index
    merges the cached slices instead of re-walking every line in the doc.
    """
    hit = _page_index_cache.get(page)
    if hit is not None:
        return hit
    contrib = _index_page_blocks(page.index, page.blocks, True)
    _page_index_cache.set(page, contrib)
    return contrib


def _page_has_block(page: Page, block_id: str) -> bool:
    """Whether this page's body index carries ``block_id``.

    Mirrors ``_index_page_blocks``: top-level non-table blocks and ONE level of
    table-cell paragraphs are indexed; a nested table's cells are not. A block
    split across pages (a long paragraph or a table row) appears on each page
    that carries a piece of it.
    """

    def has(block: PlacedBlock, depth: int) -> bool:
        if block.table is not None:
            if depth > 0:
                return False
            for row in block.table.rows:
                for cell in row.cells:
                    for cb in cell.blocks:
                        if has(cb, depth + 1):
                            return True
            return False
        if block.image is not None:
            return False
        return block.block_id == block_id

    return any(has(b, 0) for b in page.blocks)


def _page_has_cells(page: Page) -> bool:
    """Whether this page's body index carries any table-cell line."""
    return any(entry.cell is not None for entry in _page_contrib(page).entries)


def _table_index_for(tree: LayoutTree, page_index: int) -> _TreeIndex | None:
    """Merge only the contiguous pages that carry table-cell lines.

    ``position_in_table_column`` needs the table's cell runs in reading order,
    not the whole document. At 64k pages the whole-tree merge is ~16s, so this
    walks outward from the caret page while pages still carry cell lines and
    merges just that span. The result is used only when it contains exactly one
    table span; back-to-back tables (or a partially included neighbour) fall
    back to the whole-tree index so the column rule can never pick a cell from
    the wrong grid.
    """
    pages = tree.pages
    lo = page_index
    while lo > 0 and _page_has_cells(pages[lo - 1]):
        lo -= 1
    hi = page_index
    while hi + 1 < len(pages) and _page_has_cells(pages[hi + 1]):
        hi += 1
    idx = _merge_contribs([_page_contrib(pages[i]) for i in range(lo, hi + 1)])
    tables = 0
    in_cells = False
    previous_row: int | None = None
    for entry in idx.entries:
        cell = entry.cell
        if cell is None:
            in_cells = False
            previous_row = None
            continue
        if not in_cells:
            tables += 1
            in_cells = True
        elif previous_row is not None and cell.origin_row < previous_row:
            tables += 1
        previous_row = cell.origin_row
    return idx if tables == 1 else None


def _resolve_body_position(
    tree: LayoutTree,
    pos: DocPosition,
    hint_page: int | None = None,
    *,
    bounded: bool = False,
) -> tuple[int, _LineEntry] | None:
    """Resolve a body position to ``(page_index, line entry)`` without merging.

    A block may be split across pages, so every page carrying it is visited in document order
    and the last line whose ``start_offset`` is at/before the position wins. If the offset
    sits before the block's first line, the first line is used - exactly ``_entry_index_of``'s
    affinity, but bounded to the pages that actually carry the block.
    """
    pages = tree.pages
    if hint_page is None:
        hint_page = _body_page_hint(tree, pos.block_id)
    if hint_page is None:
        hint_page = _body_page_from_maxes(tree, pos.block_id)
    if hint_page is not None and 0 <= hint_page < len(pages):
        start = -1
        for delta in (0, -1, 1, -2, 2):
            pi = hint_page + delta
            if 0 <= pi < len(pages) and _page_has_block(pages[pi], pos.block_id):
                start = pi
                break
        if start >= 0:
            lo = start
            while lo > 0 and _page_has_block(pages[lo - 1], pos.block_id):
                lo -= 1
            hi = start
            while hi + 1 < len(pages) and _page_has_block(pages[hi + 1], pos.block_id):
                hi += 1
            found = _scan_body_pages(pages, pos, lo, hi)
            if found is not None:
                _remember_body_page(tree, pos.block_id, found[0])
                return found
    if bounded:
        return None
    found = _scan_body_pages(pages, pos, 0, len(pages) - 1)
    if found is not None:
        _remember_body_page(tree, pos.block_id, found[0])
    return found


def _edge_position_any(
    tree: LayoutTree, block_id: str
) -> tuple[int, _LineEntry, bool] | None:
    """A non-text block on either document edge, with which edge it was."""
    hit = _edge_position_for_block(tree, block_id, leading=True)
    if hit is not None:
        return hit[0], hit[1], True
    hit = _edge_position_for_block(tree, block_id, leading=False)
    if hit is not None:
        return hit[0], hit[1], False
    return None


def _edge_position_for_block(
    tree: LayoutTree, block_id: str, *, leading: bool
) -> tuple[int, _LineEntry] | None:
    """Resolve a non-text block at a document edge to the text beside it.

    Select All anchors at ``doc.blocks[0]``/``blocks[-1]``, which may be an
    image or a shape: those carry no line entry, so ``_resolve_body_position``
    missed and scanned every page (~1.7s at 64k pages) to answer nothing, and
    the selection painted no highlight at all. When the block is really placed
    on the first (last) page, the selection starts at the first line (ends at
    the last line) instead - what the user sees when they select a document
    whose logo leads it.
    """
    pages = tree.pages
    if not pages:
        return None
    page_index = 0 if leading else len(pages) - 1
    page = pages[page_index]
    if not page.blocks:
        return None
    edge = page.blocks[0] if leading else page.blocks[-1]
    if edge.block_id != block_id or edge.lines:
        return None
    entries = _page_contrib(page).entries
    if not entries:
        return None
    return page_index, (entries[0] if leading else entries[-1])


def _scan_body_pages(
    pages: Sequence[Page], pos: DocPosition, lo: int, hi: int
) -> tuple[int, _LineEntry] | None:
    """Scan the inclusive page range ``[lo, hi]`` for ``pos``'s line."""
    chosen: tuple[int, _LineEntry] | None = None
    first: tuple[int, _LineEntry] | None = None
    for page_index in range(lo, hi + 1):
        page = pages[page_index]
        if not _page_has_block(page, pos.block_id):
            continue
        contrib = _page_contrib(page)
        line_idxs = contrib.by_block.get(pos.block_id)
        if not line_idxs:
            continue
        if first is None:
            first = (page_index, contrib.entries[line_idxs[0]])
            if pos.offset < first[1].start_offset:
                # Every later page's lines start even later; the first line is
                # the only possible affinity match.
                return first
        for li in line_idxs:
            entry = contrib.entries[li]
            if entry.start_offset <= pos.offset:
                chosen = (page_index, entry)
                if pos.offset < entry.end_offset:
                    # The offset is inside this line. Later pages carry later
                    # lines only, so no later entry can be a better match - a
                    # block split across pages still resolves on the right page.
                    return chosen
            else:
                break
    return chosen if chosen is not None else first


def warm_tree_index(tree: LayoutTree) -> None:
    """Build the body geometry index now, off the first key's turn.

    Measured: the first caret query after a cold install paid
    976ms at 100k blocks / 2778 pages and 330ms on schema sample (707 pages) while
    every later key was 5ms - the merge walks every page and only the install
    path has no warm index yet. Building it one event-loop turn after
    ``set_tree`` moves that cost out of the keystroke without changing any
    query result.
    """
    _tree_index(tree)


def _tree_index(tree: LayoutTree) -> _TreeIndex:
    """The body index of a whole tree (cached per tree).

    ``_merge_contribs`` walks every page's by_block map - ~83ms on a 707-page schema sample -
    and a keystroke mints a fresh ``LayoutTree``, so the per-tree LRU misses exactly when it
    matters. The memo detects the common editing case by identity (freeze reuse leaves every
    untouched ``Page`` object alive, hence the same cached ``_PageContrib``): exactly ONE
    page's contrib changed AND its line/block counts are unchanged, so the merged index can be
    spliced in place - entries replace one page's contiguous span, only that page's by_block
    """
    global _merge_memo
    idx = _index_cache.get(tree)
    if idx is not None:
        return idx
    contribs = tuple(_page_contrib(p) for p in tree.pages)
    memo = _merge_memo
    if memo is not None and len(memo[0]) == len(contribs):
        prev_contribs, prev_idx = memo
        changed = [
            i
            for i, (a, b) in enumerate(zip(prev_contribs, contribs, strict=True))
            if a is not b
        ]
        if not changed:
            idx = prev_idx
        elif len(changed) == 1:
            k = changed[0]
            oc, nc = prev_contribs[k], contribs[k]
            if (
                len(oc.entries) == len(nc.entries)
                and oc.block_order == nc.block_order
                and oc.by_block.keys() == nc.by_block.keys()
            ):
                start, end = _page_span(prev_idx, k)
                new_by_block = dict(prev_idx.by_block)
                for block_id, local in nc.by_block.items():
                    previous = prev_idx.by_block[block_id]
                    shifted = tuple(i + start for i in local)
                    if previous and (previous[0] < start or previous[-1] >= end):
                        first = bisect.bisect_left(previous, start)
                        last = bisect.bisect_left(previous, end, lo=first)
                        shifted = previous[:first] + shifted + previous[last:]
                    new_by_block[block_id] = shifted
                idx = _TreeIndex(
                    entries=prev_idx.entries[:start]
                    + nc.entries
                    + prev_idx.entries[end:],
                    by_block=new_by_block,
                    block_order=prev_idx.block_order,
                )
                _merge_memo = (contribs, idx)
                _index_cache.set(tree, idx)
                return idx
    idx = _merge_contribs(contribs)
    _merge_memo = (contribs, idx)
    _index_cache.set(tree, idx)
    return idx


def _shape_text_blocks_abs(tree: LayoutTree, shape_id: str) -> _PageBlocks | None:
    """The shape's placed text box body shifted from its LOCAL frame to absolute
    page coords, so the shared line index (which reads block.x/y as page coords)
    works unchanged. Searches every page for the placed shape; returns None if
    it has no laid-out text.

    """
    for page in tree.pages:
        for b in page.blocks:
            if b.block_id != shape_id or b.shape is None or b.shape.text is None:
                continue
            t = b.shape.text
            ox = b.x + t.offset_x
            oy = b.y + t.offset_y
            # The paragraphs are pure text (no nested tables/images), so shifting
            # each block's own x/y is enough - lines/fragments stay
            # block-relative.
            blocks = tuple(replace(cb, x=cb.x + ox, y=cb.y + oy) for cb in t.blocks)
            return _PageBlocks(page.index, blocks)
    return None


def _page_of(tree: LayoutTree, page_index: int) -> Page | None:
    return tree.pages[page_index] if 0 <= page_index < len(tree.pages) else None


def _get_index(tree: LayoutTree, scope: GeoScope | None = None) -> _TreeIndex:
    """The index a query runs against - body, one band page, or one shape.

    """
    if scope is None:
        return _tree_index(tree)
    per_tree = _band_index_cache.get(tree)
    if per_tree is None:
        per_tree = {}
        _band_index_cache.set(tree, per_tree)
    if isinstance(scope, ShapeScope):
        key = f"shape:{scope.shape}"
        idx = per_tree.get(key)
        if idx is None:
            abs_blocks = _shape_text_blocks_abs(tree, scope.shape)
            idx = _build_index([abs_blocks] if abs_blocks is not None else [], True)
            per_tree[key] = idx
        return idx
    key = f"{scope.band}:{scope.page_index}"
    idx = per_tree.get(key)
    if idx is None:
        # Band tables ARE indexed (imported footers are routinely a table of text
        # beside a page-number paragraph) - their cell paragraphs edit like body
        # cells.
        page = _page_of(tree, scope.page_index)
        band_blocks: tuple[PlacedBlock, ...] = ()
        if page is not None:
            band_blocks = getattr(page, scope.band) or ()
        idx = _build_index([_PageBlocks(scope.page_index, band_blocks)], True)
        per_tree[key] = idx
    return idx


def _compare_positions_in_index(
    idx: _TreeIndex, a: DocPosition, b: DocPosition
) -> int:
    """Document-order comparison inside one (possibly page-range) index."""
    order = idx.block_order
    oa = order.get(a.block_id, 0)
    ob = order.get(b.block_id, 0)
    return (oa - ob) if oa != ob else (a.offset - b.offset)


def compare_positions(
    tree: LayoutTree,
    a: DocPosition,
    b: DocPosition,
    scope: GeoScope | None = None,
) -> int:
    """Document-order comparison of two positions (negative: a first).

    the body path would build the whole-tree index just to read two
    block ordinals - measured ~16s extrapolated at 64k pages / 1.7M blocks, and
    selection drags call this on every pointer move. Body positions now resolve
    page-locally through :func:`_resolve_body_position` and compare by page,
    then by that page's block order. An endpoint that is a non-text block at a
    document edge (Select All's leading logo) resolves through the page-edge
    fallback; only an endpoint that cannot be resolved at all (a ghost id, an
    unindexed nested-table cell) falls back to the merged index, so the common
    drag path never pays for the whole document.
    """
    if scope is not None:
        return _compare_positions_in_index(_get_index(tree, scope), a, b)
    if a.block_id == b.block_id:
        return a.offset - b.offset
    ra = _resolve_body_position(tree, a)
    rb = _resolve_body_position(tree, b)
    if ra is None:
        edge = _edge_position_any(tree, a.block_id)
        if edge is not None:
            ra = (edge[0], edge[1])
    if rb is None:
        edge = _edge_position_any(tree, b.block_id)
        if edge is not None:
            rb = (edge[0], edge[1])
    if ra is None or rb is None:
        return _compare_positions_in_index(_tree_index(tree), a, b)
    pa, ea = ra
    pb, eb = rb
    if pa != pb:
        return pa - pb
    order = _page_index(tree.pages[pa]).block_order
    oa = order.get(a.block_id, 0)
    ob = order.get(b.block_id, 0)
    return (oa - ob) if oa != ob else (ea.start_offset - eb.start_offset)


# ---------------------------------------------------------------------------
# Lazy per-fragment cluster advances


@dataclass(frozen=True, slots=True)
class _ClusterInfo:
    """Per-cluster advances of one fragment.

    """

    #: Local cluster boundary offsets: [0, ...], in UTF-16 units - length n+1.
    boundaries: tuple[int, ...]
    #: Cumulative advance at each boundary - length n+1, advances[0] == 0.
    advances: tuple[float, ...]


_cluster_cache: _IdentityCache[_ClusterInfo] = _IdentityCache(_CLUSTER_CACHE_CAPACITY)


def clear_geometry_caches() -> None:
    """Drop every process-global geometry cache that pins a tree or its pages.

    The body index caches keep strong references to their keys so ids cannot be
    reused while an entry lives. That is correct for a live tree, but across a
    document replace it also kept the outgoing tree, every page contrib and the
    merged index alive indefinitely. Callers release them when the document (or
    the editor) goes away; every value recomputes transparently on demand.
    """
    global _merge_memo
    _index_cache.clear()
    _band_index_cache.clear()
    _object_rect_cache.clear()
    _page_index_cache.clear()
    _cluster_cache.clear()
    _merge_memo = None
    _body_page_hints.clear()
    _body_page_maxes.clear()


def _clusters_of(frag: InlineFragment) -> _ClusterInfo:
    """Return cached grapheme-cluster boundaries and prefix advances for ``frag``."""
    cached = _cluster_cache.get(frag)
    if cached is not None:
        return cached
    if frag.equation is not None or frag.style.inline_image is not None:
        info = _ClusterInfo(boundaries=(0, u16_len(frag.text)), advances=(0.0, frag.width))
        _cluster_cache.set(frag, info)
        return info
    font = char_style_to_font(frag.style)
    boundaries: list[int] = [0]
    advances: list[float] = [0.0]
    scale = width_scale(frag.style)
    for segment in graphemes.segment(frag.text):
        end = segment.index + u16_len(segment.segment)
        boundaries.append(end)
        prefix = u16_slice(frag.text, 0, end)
        advances.append(measure_text_width(prefix, font) * scale)
    info = _ClusterInfo(boundaries=tuple(boundaries), advances=tuple(advances))
    _cluster_cache.set(frag, info)
    return info


def cluster_paint_spans(frag: InlineFragment) -> tuple[tuple[int, int, float], ...]:
    """Return ``(u16_start, u16_end, local_x)`` for every grapheme cluster.

    The x position is the fragment-relative layout prefix advance also used by
    caret placement and hit-testing, so drawing each cluster at its own layout
    position aligns painted glyphs with the caret without repainting preceding
    clusters when later text changes width.
    """
    info = _clusters_of(frag)
    return tuple(
        (info.boundaries[index], info.boundaries[index + 1], info.advances[index])
        for index in range(len(info.boundaries) - 1)
    )


def space_mark_xs(frag: InlineFragment) -> list[float]:
    """Return the fragment-relative midpoint of every rendered space cluster."""
    info = _clusters_of(frag)
    xs: list[float] = []
    for index in range(len(info.boundaries) - 1):
        cluster_text = u16_slice(
            frag.text, info.boundaries[index], info.boundaries[index + 1]
        )
        if cluster_text == " ":
            xs.append(
                frag.x + (info.advances[index] + info.advances[index + 1]) / 2
            )
    return xs


def _local_to_model(frag: InlineFragment, local: int) -> int:
    """Map a fragment-text-local index to a model-offset delta.

    The delta is relative to ``frag.start_offset``. It is the identity
    unless whitespace was collapsed inside the fragment; ``frag.offset_map``
    maps local indices back to deltas.
    """
    offset_map = frag.offset_map
    if offset_map is None:
        return local
    if 0 <= local < len(offset_map):
        return offset_map[local]
    return offset_map[-1]


def _is_bidi_line(line: LineBox) -> bool:
    """A bidi-reordered line: at least one fragment carries an embedding level
    (set by the engine only when it reordered the line). LTR-only lines keep
    ``level`` missing and take the original, monotonic-x fast path.

    """
    return any(f.level is not None for f in line.fragments)


def _is_rtl_frag(frag: InlineFragment) -> bool:
    level = frag.level if frag.level is not None else 0
    return (level & 1) == 1


def _x_within_frag(frag: InlineFragment, offset: int) -> float:
    """Block-local x of ``offset`` WITHIN one fragment, honoring its direction:
    in an RTL fragment the logical prefix occupies the RIGHT side, so the
    boundary after k logical clusters sits at the fragment's right edge minus
    the prefix advance.

    """
    info = _clusters_of(frag)
    model_local = offset - frag.start_offset
    adv = info.advances[-1]
    for k, b in enumerate(info.boundaries):
        if _local_to_model(frag, b) >= model_local:
            adv = info.advances[k]
            break
    return frag.x + frag.width - adv if _is_rtl_frag(frag) else frag.x + adv


def _x_at_offset_bidi(entry: _LineEntry, offset: int) -> float:
    """X of ``offset`` within a bidi-reordered line. Fragments are in VISUAL
    order, so the offset can live anywhere in the array; find its owning
    fragment, else snap to the visually-nearest fragment edge.

    """
    block, line = entry.block, entry.line
    best_x = block.x + line.fragments[0].x
    best_dist = math.inf
    for frag in line.fragments:
        if frag.start_offset <= offset <= frag.end_offset:
            return block.x + _x_within_frag(frag, offset)
        # Track the nearest boundary for the eaten-gap / out-of-range fallback.
        d = frag.start_offset - offset if offset < frag.start_offset else offset - frag.end_offset
        if d < best_dist:
            best_dist = d
            edge_off = frag.start_offset if offset < frag.start_offset else frag.end_offset
            best_x = block.x + _x_within_frag(frag, edge_off)
    return best_x


def _x_at_offset(entry: _LineEntry, offset: int) -> float:
    """X of ``offset`` within a line, in page coordinates. Clamps into the line.

    """
    block, line = entry.block, entry.line
    if not line.fragments:
        return block.x
    if _is_bidi_line(line):
        return _x_at_offset_bidi(entry, offset)
    first = line.fragments[0]
    if offset <= first.start_offset:
        return block.x + first.x
    for frag in line.fragments:
        if offset > frag.end_offset:
            continue
        if offset < frag.start_offset:
            return block.x + frag.x  # offset in an eaten gap
        info = _clusters_of(frag)
        model_local = offset - frag.start_offset
        for k, b in enumerate(info.boundaries):
            if _local_to_model(frag, b) >= model_local:
                return block.x + frag.x + info.advances[k]
        return block.x + frag.x + info.advances[-1]
    last_frag = line.fragments[-1]
    advances = _clusters_of(last_frag).advances
    x = block.x + last_frag.x + advances[-1]
    # A paragraph-final whitespace run (the space you just typed at the end of a
    # word) is collapsed by rich_inline into a gap that only materialises when a
    # FOLLOWING item exists; at paragraph end it is dropped from every painted
    # fragment, so the caret offset landing past the last fragment's end_offset
    # would freeze at the last visible glyph and never advance. Advance it by the
    # collapsed space's width (matching OOXML: typing a space moves the caret).
    # ``caret_rect`` lets such an offset through by clamping to the block's true
    # ``text_len`` rather than the painted ``end_offset``.
    if offset > last_frag.end_offset:
        hidden = sum(
            max(0, min(offset, end) - max(last_frag.end_offset, start))
            for start, end in block.hidden_ranges
        )
        font = char_style_to_font(last_frag.style)
        scale = width_scale(last_frag.style)
        x += measure_text_width(" " * (offset - last_frag.end_offset - hidden), font) * scale
    return x


def _offset_within_frag(frag: InlineFragment, fx: float) -> int:
    """Cluster-boundary offset nearest local-x within ONE fragment, honoring its
    direction (RTL measures the cursor distance from the fragment's right edge).

    """
    info = _clusters_of(frag)
    rtl = _is_rtl_frag(frag)
    target = frag.width - fx if rtl else fx  # distance along the logical run
    for k in range(len(info.advances) - 1):
        if target <= info.advances[k + 1]:
            mid = (info.advances[k] + info.advances[k + 1]) / 2
            boundary = info.boundaries[k] if target < mid else info.boundaries[k + 1]
            return frag.start_offset + _local_to_model(frag, boundary)
    return frag.end_offset


def _offset_at_x_bidi(entry: _LineEntry, x: float) -> int:
    """Hit-test x within a bidi-reordered line. Fragments are in visual (L→R)
    order, so walk them by x; map within the owning fragment honoring its
    direction.

    """
    block, line = entry.block, entry.line
    local = x - block.x
    frags = line.fragments
    for fi, frag in enumerate(frags):
        nxt = frags[fi + 1] if fi + 1 < len(frags) else None
        frag_end = frag.x + frag.width
        if local > frag_end:
            if nxt is not None and local >= nxt.x:
                continue
            # In the visual gap after this fragment: snap to the nearer edge. The
            # logical offset at a fragment's visual-right edge depends on
            # direction.
            here = frag.start_offset if _is_rtl_frag(frag) else frag.end_offset
            if nxt is not None:
                mid = (frag_end + nxt.x) / 2
                there = nxt.end_offset if _is_rtl_frag(nxt) else nxt.start_offset
                return here if local < mid else there
            return here
        if local <= frag.x:
            # Before the first/this fragment visually: its visual-left edge offset.
            return frag.end_offset if _is_rtl_frag(frag) else frag.start_offset
        return _offset_within_frag(frag, local - frag.x)
    return entry.end_offset


def _offset_at_x(entry: _LineEntry, x: float) -> int:
    """Nearest cluster-boundary offset at page-x within a line (rounds to
    midpoint).

    """
    block, line = entry.block, entry.line
    if not line.fragments:
        return entry.start_offset
    if _is_bidi_line(line):
        return _offset_at_x_bidi(entry, x)
    local = x - block.x
    first = line.fragments[0]
    if local <= first.x:
        return first.start_offset
    for fi, frag in enumerate(line.fragments):
        nxt = line.fragments[fi + 1] if fi + 1 < len(line.fragments) else None
        frag_end = frag.x + frag.width
        if local > frag_end:
            if nxt is not None and local >= nxt.x:
                continue
            # In the gap after this fragment (or past the last one): nearest edge.
            if nxt is not None:
                mid = (frag_end + nxt.x) / 2
                return frag.end_offset if local < mid else nxt.start_offset
            return frag.end_offset
        info = _clusters_of(frag)
        fx = local - frag.x
        for k in range(len(info.advances) - 1):
            if fx <= info.advances[k + 1]:
                mid = (info.advances[k] + info.advances[k + 1]) / 2
                boundary = info.boundaries[k] if fx < mid else info.boundaries[k + 1]
                return frag.start_offset + _local_to_model(frag, boundary)
        return frag.end_offset
    return entry.end_offset


def _entry_of(idx: _TreeIndex, pos: DocPosition) -> _LineEntry | None:
    """The line entry a position renders on (offsets in eaten line-break
    whitespace get previous-line affinity, matching where the text visually
    ended).

    """
    line_idxs = idx.by_block.get(pos.block_id)
    if not line_idxs:
        return None
    chosen = idx.entries[line_idxs[0]]
    for li in line_idxs:
        e = idx.entries[li]
        if e.start_offset <= pos.offset:
            chosen = e
        else:
            break
    return chosen


def _entry_index_of(idx: _TreeIndex, pos: DocPosition) -> int:
    """Like ``_entry_of`` but as an entries index (-1 when the block is absent).

    """
    line_idxs = idx.by_block.get(pos.block_id)
    if not line_idxs:
        return -1
    chosen = line_idxs[0]
    for li in line_idxs:
        if idx.entries[li].start_offset <= pos.offset:
            chosen = li
        else:
            break
    return chosen


# ---------------------------------------------------------------------------
# Public queries


def _x_distance_at(entry: _LineEntry, xp: float) -> float:
    """Horizontal distance from ``xp`` to a line's visual span (0 inside).

    out of the closure; ``x`` is passed explicitly).
    """
    frags = entry.line.fragments
    first = frags[0] if frags else None
    last = frags[-1] if frags else None
    left = entry.block.x + (first.x if first is not None else 0)
    right = (
        entry.block.x + last.x + last.width
        if first is not None and last is not None
        else left + 1
    )
    if xp < left:
        return left - xp
    if xp > right:
        return xp - right
    return 0.0


def hit_test(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
    scope: GeoScope | None = None,
) -> DocPosition | None:
    """Point on a page -> nearest document position. Vertically-containing lines
    are ranked by horizontal distance - table cells put several lines at the
    same y, so pure line-by-y would always land in the leftmost column.

    """
    if scope is None:
        # a click only needs the clicked page. Building the merged
        # whole-tree index costs ~16s at 64k pages/1.7M blocks and hundreds of
        # MB; the per-page contribution is cached by Page identity. A stale
        # page index from before a tree swap has no hit.
        page = _page_of(tree, page_index)
        if page is None:
            return None
        contrib = _page_contrib(page)
        idx = _TreeIndex(
            contrib.entries,
            contrib.by_block,
            {bid: i for i, bid in enumerate(contrib.block_order)},
        )
        span_start = 0
        span_end = len(idx.entries)
    else:
        idx = _get_index(tree, scope)
        span_start, span_end = _page_span(idx, page_index)

    # If the point lands inside a table cell, the caret belongs in THAT cell -
    # never a neighbour. A short line in the clicked cell can sit farther from x
    # than a longer line in the next column, so the x-distance ranking below
    # would otherwise jump columns. Pin candidates to the containing cell.
    target_cell: PlacedTableCell | None = None
    for i in range(span_start, span_end):
        e = idx.entries[i]
        if e.cell is None:
            continue
        c = e.cell
        if x >= c.x and x < c.x + c.width and y >= c.y and y < c.y + c.height:
            target_cell = c
            break

    # Vertical-text cell: inverse-rotate the click into the cell's local frame,
    # then pick the line/offset there (its lines run in local, swapped
    # coordinates).
    if target_cell is not None and target_cell.rotation is not None:
        rot = target_cell.rotation
        lx, ly = _rot_page_to_local(rot, x, y)
        contain: _LineEntry | None = None
        nearest: _LineEntry | None = None
        nearest_d = math.inf
        for i in range(span_start, span_end):
            e = idx.entries[i]
            if e.cell is not target_cell:
                continue
            top = e.block.y + e.line.y
            bottom = top + e.line.height
            if ly >= top and ly < bottom:
                if contain is None or _x_distance_at(e, lx) < _x_distance_at(contain, lx):
                    contain = e
            dy = top - ly if ly < top else (ly - bottom if ly > bottom else 0.0)
            d = dy + _x_distance_at(e, lx) * 0.001
            if d < nearest_d:
                nearest_d = d
                nearest = e
        pick = contain if contain is not None else nearest
        if pick is not None:
            return DocPosition(block_id=pick.block.block_id, offset=_offset_at_x(pick, lx))

    containing: _LineEntry | None = None  # best line whose vertical span holds y
    before: _LineEntry | None = None  # nearest line fully above y on this page
    after: _LineEntry | None = None  # first line below y on this page
    # Last line on an earlier page. The page-local path walks back until a
    # page with content; the merged path can use the entry before the span.
    earlier: _LineEntry | None = None
    if scope is None:
        for pi in range(page_index - 1, -1, -1):
            prev = _page_contrib(tree.pages[pi])
            if prev.entries:
                earlier = prev.entries[-1]
                break
    elif span_start > 0:
        earlier = idx.entries[span_start - 1]

    for i in range(span_start, span_end):
        e = idx.entries[i]
        if target_cell is not None and e.cell is not target_cell:
            continue  # pinned to the clicked cell
        top = e.block.y + e.line.y
        bottom = top + e.line.height
        if y >= top and y < bottom:
            if containing is None or _x_distance_at(e, x) < _x_distance_at(containing, x):
                containing = e
        elif bottom <= y:
            if before is None or top >= before.block.y + before.line.y:
                before = e
        elif after is None:
            after = e

    best = containing
    if best is None:
        best = before
    if best is None:
        best = after
    if best is None:
        best = earlier
    if best is None and scope is None and not idx.entries:
        # Empty page with nothing before it: the merged index used the first
        # entry of the whole tree, i.e. the next page's first line.
        for pi in range(page_index + 1, len(tree.pages)):
            nxt = _page_contrib(tree.pages[pi])
            if nxt.entries:
                best = nxt.entries[0]
                break
    if best is None and idx.entries:
        best = idx.entries[0]
    if best is None:
        return None
    return DocPosition(block_id=best.block.block_id, offset=_offset_at_x(best, x))


def _caret_rect_from_entry(e: _LineEntry, pos: DocPosition) -> CaretRect:
    """Build the caret bar for an already-resolved line entry."""
    # A caret offset can exceed this line's painted end_offset only for a
    # paragraph-final whitespace run (collapsed out of the fragment by
    # rich_inline). Clamp to the block's TRUE text length when known so such an
    # offset survives and :func:`_x_at_offset` can advance it by the collapsed
    # space; synthetic/test trees carry text_len=0 and fall back to the painted
    # end_offset, pinning an out-of-range offset to the line end as before.
    limit = e.block.text_len or max(e.end_offset, e.start_offset)
    off = min(pos.offset, limit)
    rot = e.cell.rotation if e.cell is not None else None
    if rot is not None:
        # Vertical text: the caret's local x is the text-advance position; map
        # the line-center point to the page and carry the cell angle so the
        # painter rotates the bar about its center to follow the text direction.
        px, py = _rot_local_to_page(
            rot, _x_at_offset(e, off), e.block.y + e.line.y + e.line.height / 2
        )
        return CaretRect(
            page_index=e.page_index,
            x=px,
            y=py - e.line.height / 2,
            height=e.line.height,
            angle=rot.angle,
        )
    return CaretRect(
        page_index=e.page_index,
        x=_x_at_offset(e, off),
        y=e.block.y + e.line.y,
        height=e.line.height,
    )


def caret_rect_for_lines(
    pos: DocPosition,
    *,
    page_index: int,
    origin_x: float,
    origin_y: float,
    lines: Sequence[LineBox],
    text_len: int = 0,
    hidden_ranges: tuple[tuple[int, int], ...] = (),
    block_id: str | None = None,
) -> CaretRect | None:
    """Caret bar for a block whose lines were just re-broken outside the tree.

    The optimistic caret preview runs one paragraph through the engine before
    the next layout pass publishes, so it has fresh ``LineBox`` objects but no
    ``PlacedBlock`` on a page yet. This builds the minimal synthetic entry and
    reuses the same line-pick and x-mapping the real tree uses: the last line
    whose start offset is at/before the caret, falling back to the first line
    for an offset before the paragraph start. The caller supplies the old
    block/page origin, which stays valid for an in-place edit or an Enter split.
    """
    if not lines:
        return None
    block = PlacedBlock(
        block_id=block_id if block_id is not None else pos.block_id,
        x=origin_x,
        y=origin_y,
        first_line_index=0,
        lines=tuple(lines),
        text_len=text_len,
        hidden_ranges=hidden_ranges,
    )
    chosen: _LineEntry | None = None
    for line in lines:
        start_offset, end_offset = _line_offsets(line)
        entry = _LineEntry(
            page_index=page_index,
            block=block,
            line=line,
            start_offset=start_offset,
            end_offset=end_offset,
            cell=None,
        )
        if chosen is None:
            chosen = entry
        if start_offset <= pos.offset:
            chosen = entry
        else:
            break
    if chosen is None:
        return None
    return _caret_rect_from_entry(chosen, pos)


def caret_rect(
    tree: LayoutTree,
    pos: DocPosition,
    scope: GeoScope | None = None,
    hint_page: int | None = None,
) -> CaretRect | None:
    """Where the caret bar for ``pos`` goes on its page.

    Body scope delegates to :func:`caret_rect_for_block`, which resolves the
    block's own page instead of merging the whole tree. A cold whole-tree
    merge measured ~16s at 64k pages, and every selection-controller caret
    query (arrow-key stop walking, shift-click focus) would pay it.
    Band/shape scopes keep the scoped index path.
    """
    if scope is None:
        return caret_rect_for_block(tree, pos, hint_page)
    e = _entry_of(_get_index(tree, scope), pos)
    if e is None:
        return None
    return _caret_rect_from_entry(e, pos)


def caret_rect_for_block(
    tree: LayoutTree,
    pos: DocPosition,
    hint_page: int | None = None,
    *,
    bounded: bool = False,
) -> CaretRect | None:
    """Resolve a body caret against its block's own page only.

    a partial publish mints a new tree; when the edited page gains a wrapped line, the
    one-page splice gate in :func:`_tree_index` cannot apply (the page's entry count changed),
    so a full-tree caret query paid the full merge - measured as a 1044ms event-loop block at
    100k blocks/2778 pages. The caret only needs the block's page, whose contribution is
    cached per page identity, so this walks the pages carrying ``pos.block_id`` and picks the
    line whose start is closest at/before the offset. A block split across pages (a long
    """
    resolved = _resolve_body_position(tree, pos, hint_page, bounded=bounded)
    if resolved is None:
        return None
    return _caret_rect_from_entry(resolved[1], pos)


def _page_index(page: Page) -> _TreeIndex:
    """One page's index as a ``_TreeIndex`` (per-page contrib is cached)."""
    contrib = _page_contrib(page)
    return _TreeIndex(
        entries=contrib.entries,
        by_block=contrib.by_block,
        block_order={bid: i for i, bid in enumerate(contrib.block_order)},
    )


def _selection_rects_in_index(
    idx: _TreeIndex, anchor: DocPosition, focus: DocPosition
) -> list[Rect]:
    """Build the highlight from an index that already covers the range."""
    if _compare_positions_in_index(idx, anchor, focus) <= 0:
        frm, to = anchor, focus
    else:
        frm, to = focus, anchor
    return _selection_rects_between(idx, frm, to)


def _selection_rects_between(
    idx: _TreeIndex, frm: DocPosition, to: DocPosition
) -> list[Rect]:
    """Per-line rects from an index covering ``frm``..``to`` (already ordered).

    ``PageSelectionRects`` calls this with a three-page window and synthetic
    edge positions, where the index cannot order the real endpoints itself.
    """
    from_idx = _entry_index_of(idx, frm)
    to_idx = _entry_index_of(idx, to)
    if from_idx < 0 or to_idx < 0:
        return []

    rects: list[Rect] = []
    for i in range(from_idx, to_idx + 1):
        e = idx.entries[i]
        y = e.block.y + e.line.y
        lo = frm.offset if i == from_idx else e.start_offset
        hi = to.offset if i == to_idx else e.end_offset
        rot = e.cell.rotation if e.cell is not None else None
        if rot is not None:
            # Vertical text: build the highlight in the cell's local frame, then
            # map it to an axis-aligned page box. (Full per-grapheme selection
            # inside rotated cells is a known limitation; this keeps the
            # highlight contained to the cell.)
            x1 = _x_at_offset(e, frm.offset) if i == from_idx else _x_at_offset(e, e.start_offset)
            x2 = _x_at_offset(e, to.offset) if i == to_idx else _x_at_offset(e, e.end_offset)
            lx = min(x1, x2)
            w = abs(x2 - x1)
            if w > 0:
                rects.append(
                    _rot_rect_to_page(rot, lx, e.block.y + e.line.y, w, e.line.height, e.page_index)
                )
            continue
        if _is_bidi_line(e.line):
            # A logical range can be visually discontiguous: emit one rect per
            # fragment-portion it covers (each fragment is single-direction).
            for frag in e.line.fragments:
                a = max(lo, frag.start_offset)
                b = min(hi, frag.end_offset)
                if b <= a:
                    continue
                xa = e.block.x + _x_within_frag(frag, a)
                xb = e.block.x + _x_within_frag(frag, b)
                rx1 = min(xa, xb)
                rx2 = max(xa, xb)
                if rx2 <= rx1:
                    continue
                rects.append(
                    Rect(
                        page_index=e.page_index,
                        x=rx1,
                        y=y,
                        width=rx2 - rx1,
                        height=e.line.height,
                    )
                )
            continue
        # Interior full lines span the whole line box. Derive it straight from
        # fragment geometry: _x_at_offset(e, start_offset) returns exactly
        # block.x + first.x (offset <= first.start_offset) and at end_offset
        # it re-clusters every fragment just to reach the last advance - a
        # select-all over 18.6k blocks measured ~6s of pure cluster walking
        # for what is provably first.x .. last.x+width.
        frags = e.line.fragments
        if i == from_idx:
            x1 = _x_at_offset(e, frm.offset)
        elif frags:
            x1 = e.block.x + frags[0].x
        else:
            x1 = e.block.x
        if i == to_idx:
            x2 = _x_at_offset(e, to.offset)
        elif frags:
            last_frag = frags[-1]
            x2 = e.block.x + last_frag.x + last_frag.width + 4
        else:
            x2 = e.block.x + 4  # empty line kept its 4px break marker (OOXML)
        if x2 <= x1:
            continue
        rects.append(
            Rect(page_index=e.page_index, x=x1, y=y, width=x2 - x1, height=e.line.height)
        )
    return rects


def selection_rects(
    tree: LayoutTree, sel: DocSelection, scope: GeoScope | None = None
) -> list[Rect]:
    """Per-line highlight rectangles; handles multi-block and multi-page
    selections.

    a body selection only needs the pages between its endpoints.
    Building the merged whole-tree index first cost ~16s at 64k pages and
    hundreds of MB; this resolves each endpoint against the pages carrying its
    block, then merges just that page range. Band/shape scopes keep the old
    scoped index (their story is small and page-pinned).
    """
    if scope is not None:
        return _selection_rects_in_index(
            _get_index(tree, scope), sel.anchor, sel.focus
        )
    a = _resolve_body_position(tree, sel.anchor)
    b = _resolve_body_position(tree, sel.focus)
    if a is None or b is None:
        return []
    start_page = min(a[0], b[0])
    end_page = max(a[0], b[0])
    idx = _merge_contribs(
        tuple(_page_contrib(tree.pages[i]) for i in range(start_page, end_page + 1))
    )
    return _selection_rects_in_index(idx, sel.anchor, sel.focus)


def _entry_ordinal(page: Page, entry: _LineEntry) -> int:
    """Position of ``entry`` among ``page``'s indexed lines (identity, not eq)."""
    for i, candidate in enumerate(_page_contrib(page).entries):
        if candidate is entry:
            return i
    return -1


class PageSelectionRects:
    """One page's selection highlights, built on demand.

    ``selection_rects`` returns EVERY selected line's rect. That is the right shape for export
    and for the small documents the tests use, but a select-all over 64k pages spends ~5s
    building tens of millions of rects the painter then filters page by page - the freeze the
    user sees after Ctrl+A. The viewport only ever paints a page or two, so this resolves the
    selection's endpoints ONCE and then builds a single page's rects from a three-page window
    (the neighbours keep a split paragraph's edge lines in the merged index, so the window
    """

    __slots__ = (
        "_cache",
        "_eager",
        "_frm",
        "_frm_page",
        "_pages",
        "_to",
        "_to_page",
        "selection",
        "tree",
    )

    def __init__(
        self, tree: LayoutTree, sel: DocSelection, scope: GeoScope | None = None
    ) -> None:
        self.tree = tree
        self.selection = sel
        self._cache: dict[int, tuple[Rect, ...]] = {}
        self._eager: dict[int, tuple[Rect, ...]] | None = None
        self._frm: DocPosition | None = None
        self._to: DocPosition | None = None
        self._frm_page = 0
        self._to_page = -1
        if scope is not None:
            # Band/shape stories are small and page-pinned: one scoped index
            # is cheap, so keep the old eager path and just bucket by page.
            rects = _selection_rects_in_index(
                _get_index(tree, scope), sel.anchor, sel.focus
            )
            buckets: dict[int, list[Rect]] = {}
            for rect in rects:
                buckets.setdefault(rect.page_index, []).append(rect)
            self._eager = {k: tuple(v) for k, v in buckets.items()}
            self._pages: range | tuple[int, ...] = tuple(sorted(buckets))
            return
        anchor_pos, focus_pos = sel.anchor, sel.focus
        # Edge blocks (a leading logo, a trailing image) have no line entry,
        # and the body scan would walk every page before giving up. Check the
        # two page edges first - it is O(page blocks) either way, and the
        # fallback below still covers every ordinary endpoint.
        edge = _edge_position_any(tree, sel.anchor.block_id)
        a: tuple[int, _LineEntry] | None
        if edge is None:
            a = _resolve_body_position(tree, sel.anchor)
        else:
            edge_page, entry, leading = edge
            anchor_pos = DocPosition(
                block_id=entry.block.block_id,
                offset=entry.start_offset if leading else entry.end_offset,
            )
            a = (edge_page, entry)
        edge = _edge_position_any(tree, sel.focus.block_id)
        b: tuple[int, _LineEntry] | None
        if edge is None:
            b = _resolve_body_position(tree, sel.focus)
        else:
            edge_page, entry, leading = edge
            focus_pos = DocPosition(
                block_id=entry.block.block_id,
                offset=entry.start_offset if leading else entry.end_offset,
            )
            b = (edge_page, entry)
        if a is None or b is None:
            self._pages = ()
            return
        a_page, a_entry = a
        b_page, b_entry = b
        if a_page != b_page:
            anchor_first = a_page < b_page
        else:
            anchor_first = _entry_ordinal(tree.pages[a_page], a_entry) <= _entry_ordinal(
                tree.pages[b_page], b_entry
            )
        if anchor_first:
            self._frm, self._frm_page = anchor_pos, a_page
            self._to, self._to_page = focus_pos, b_page
        else:
            self._frm, self._frm_page = focus_pos, b_page
            self._to, self._to_page = anchor_pos, a_page
        self._pages = range(min(a_page, b_page), max(a_page, b_page) + 1)

    def pages(self) -> range | tuple[int, ...]:
        """The pages the selection can paint on (empty when it resolved to none)."""
        return self._pages

    def rects(self, page_index: int) -> tuple[Rect, ...]:
        """The rects on ``page_index``; identical to filtering ``selection_rects``."""
        hit = self._cache.get(page_index)
        if hit is not None:
            return hit
        frm_pos = self._frm
        to_pos = self._to
        if self._eager is not None:
            out = self._eager.get(page_index, ())
        elif frm_pos is None or to_pos is None or self._to_page < self._frm_page:
            out = ()
        elif page_index < self._frm_page or page_index > self._to_page:
            out = ()
        else:
            tree = self.tree
            lo = max(self._frm_page, page_index - 1)
            hi = min(self._to_page, page_index + 1)
            idx = _merge_contribs(
                tuple(_page_contrib(tree.pages[i]) for i in range(lo, hi + 1))
            )
            entries = idx.entries
            if not entries:
                out = ()
            else:
                if self._frm_page < lo:
                    first = entries[0]
                    frm = DocPosition(block_id=first.block.block_id, offset=first.start_offset)
                else:
                    frm = frm_pos
                if self._to_page > hi:
                    last = entries[-1]
                    to = DocPosition(block_id=last.block.block_id, offset=last.end_offset)
                else:
                    to = to_pos
                out = tuple(
                    rect
                    for rect in _selection_rects_between(idx, frm, to)
                    if rect.page_index == page_index
                )
        self._cache[page_index] = out
        return out


def visual_caret_step(
    tree: LayoutTree,
    pos: DocPosition,
    dir: Literal[-1, 1],
    scope: GeoScope | None = None,
) -> DocPosition | None:
    """Next caret stop VISUALLY left (``-1``) or right (``1``) of ``pos`` within
    its own line, for bidi-aware arrow movement. Returns None on a non-bidi line
    (the caller uses the cheap logical step) or when ``pos`` is already at the
    line's visual edge (the caller crosses to the adjacent line). Walks every
    cluster boundary on the line and picks the nearest stop strictly beyond the
    caret's current x.

    """
    if scope is None:
        resolved = _resolve_body_position(tree, pos)
        e = None if resolved is None else resolved[1]
    else:
        e = _entry_of(_get_index(tree, scope), pos)
    if e is None or not _is_bidi_line(e.line):
        return None
    cur_x = _x_at_offset(e, pos.offset)
    best_off = -1
    best_x = math.inf if dir == 1 else -math.inf

    def consider(offset: int, x: float) -> None:
        nonlocal best_off, best_x
        if dir == 1:
            hit = x > cur_x + 0.01 and x < best_x
        else:
            hit = x < cur_x - 0.01 and x > best_x
        if hit:
            best_x = x
            best_off = offset

    for frag in e.line.fragments:
        for b in _clusters_of(frag).boundaries:
            offset = frag.start_offset + _local_to_model(frag, b)
            consider(offset, _x_at_offset(e, offset))
    return None if best_off < 0 else DocPosition(block_id=e.block.block_id, offset=best_off)


@dataclass(frozen=True, slots=True)
class LineEdges:
    """Home/End stops of one line.

    ``{ home: DocPosition; end: DocPosition }``.
    """

    home: DocPosition
    end: DocPosition


def line_edges(
    tree: LayoutTree, pos: DocPosition, scope: GeoScope | None = None
) -> LineEdges | None:
    """Home/End need line geometry, not just the model.

    """
    if scope is None:
        resolved = _resolve_body_position(tree, pos)
        e = None if resolved is None else resolved[1]
    else:
        e = _entry_of(_get_index(tree, scope), pos)
    if e is None:
        return None
    return LineEdges(
        home=DocPosition(block_id=e.block.block_id, offset=e.start_offset),
        end=DocPosition(block_id=e.block.block_id, offset=e.end_offset),
    )


def position_on_adjacent_line(
    tree: LayoutTree,
    pos: DocPosition,
    direction: Literal["up", "down"],
    goal_x: float,
    scope: GeoScope | None = None,
) -> DocPosition | None:
    """The position at ``goal_x`` on the line above/below ``pos``'s line.

    """
    if scope is not None:
        idx = _get_index(tree, scope)
        i = _entry_index_of(idx, pos)
        if i < 0:
            return None
        j = i - 1 if direction == "up" else i + 1
        # Guard the index explicitly before reading: Python negative indexes
        # would wrap to the end of the tuple.
        if j < 0 or j >= len(idx.entries):
            return None
        e = idx.entries[j]
        return DocPosition(block_id=e.block.block_id, offset=_offset_at_x(e, goal_x))

    # Body scope: resolve the current line page-locally, then step one entry in
    # the page's reading order. At a page edge the adjacent non-empty page's
    # first/last entry is the next line; an empty (placeholder) page is skipped.
    resolved = _resolve_body_position(tree, pos)
    if resolved is None:
        return None
    page_index, entry = resolved
    contrib = _page_contrib(tree.pages[page_index])
    i = next((k for k, e in enumerate(contrib.entries) if e is entry), -1)
    if i < 0:
        return None
    step = -1 if direction == "up" else 1
    j = i + step
    if 0 <= j < len(contrib.entries):
        e = contrib.entries[j]
        return DocPosition(block_id=e.block.block_id, offset=_offset_at_x(e, goal_x))
    pages = tree.pages
    pi = page_index + step
    while 0 <= pi < len(pages):
        adjacent = _page_contrib(pages[pi])
        if adjacent.entries:
            e = adjacent.entries[-1] if step < 0 else adjacent.entries[0]
            return DocPosition(block_id=e.block.block_id, offset=_offset_at_x(e, goal_x))
        pi += step
    return None


def position_in_table_column(
    tree: LayoutTree,
    pos: DocPosition,
    direction: Literal["up", "down"],
    goal_x: float,
    scope: GeoScope | None = None,
) -> DocPosition | None:
    if scope is None:
        # Up/Down calls this for EVERY caret move, including plain
        # body text. Building the whole-tree index just to discover the line
        # has no cell cost ~13s on the real 64k document (measured as the
        # ArrowUp freeze). Resolve the one page first; a body line returns
        found = _resolve_body_position(tree, pos)
        if found is None or found[1].cell is None:
            return None
        idx = _table_index_for(tree, found[0])
        if idx is None:
            idx = _get_index(tree, None)
    else:
        idx = _get_index(tree, scope)
    i = _entry_index_of(idx, pos)
    if i < 0:
        return None
    entries = idx.entries
    cell = entries[i].cell
    if cell is None:
        return None
    # The run of lines belonging to this cell: [start, end).
    start = i
    while start > 0 and entries[start - 1].cell is cell:
        start -= 1
    end = i + 1
    while end < len(entries) and entries[end].cell is cell:
        end += 1
    inside = i + 1 if direction == "down" else i - 1
    if start <= inside < end:
        # ``inside`` is guaranteed to fall within the cell's entry range.
        target = entries[inside]
        return DocPosition(
            block_id=target.block.block_id, offset=_offset_at_x(target, goal_x)
        )
    # Cell edge - the table span is the maximal run of cell-bearing entries.
    table_start = start
    while table_start > 0 and entries[table_start - 1].cell is not None:
        table_start -= 1
    table_end = end
    while table_end < len(entries) and entries[table_end].cell is not None:
        table_end += 1
    runs: list[tuple[PlacedTableCell, int, int]] = []
    run_start = table_start
    for k in range(table_start + 1, table_end + 1):
        if k == table_end or entries[k].cell is not entries[run_start].cell:
            # Bind before narrowing: mypy drops the ``entries[...]`` guard the
            # moment ``run_start`` is reassigned below it.
            cell_of_run = entries[run_start].cell
            if cell_of_run is not None:
                runs.append((cell_of_run, run_start, k))
            run_start = k
    # Split runs into tables at origin_row decreases, EXCEPT when the repeated
    # header row reuses an already-seen block_id of the same split table.
    tables: list[list[tuple[PlacedTableCell, int, int]]] = []
    table_ids: list[set[str]] = []
    for run in runs:
        run_bid = entries[run[1]].block.block_id
        if tables and run[0].origin_row < tables[-1][-1][0].origin_row:
            if run_bid in table_ids[-1]:
                # Continuation page repeated header of the SAME split table.
                continue
            tables.append([run])
            table_ids.append({run_bid})
        elif tables:
            tables[-1].append(run)
            table_ids[-1].add(run_bid)
        else:
            tables.append([run])
            table_ids.append({run_bid})
    here = next(
        (t for t in tables if any(r[0] is cell for r in t)),
        None,
    )
    if here is None:  # pragma: no build - ``cell`` came from these very entries
        return None
    if direction == "down":
        wanted = [
            r
            for r in here
            if r[0].origin_col == cell.origin_col and r[0].origin_row > cell.origin_row
        ]
        wanted.sort(key=lambda r: r[0].origin_row)
        if wanted:
            target = entries[wanted[0][1]]  # the row's FIRST line
        elif table_end < len(entries):
            target = entries[table_end]  # exit below the table
        else:
            return None
    else:
        wanted = [
            r
            for r in here
            if r[0].origin_col == cell.origin_col and r[0].origin_row < cell.origin_row
        ]
        wanted.sort(key=lambda r: r[0].origin_row, reverse=True)
        if wanted:
            target = entries[wanted[0][2] - 1]  # the row's LAST line
        elif table_start > 0:
            target = entries[table_start - 1]  # exit above the table
        else:
            return None
    return DocPosition(
        block_id=target.block.block_id, offset=_offset_at_x(target, goal_x)
    )


# ---------------------------------------------------------------------------
# Object (image) and table-structure hit-testing


@dataclass(frozen=True, slots=True)
class ObjectHit:
    """A hit object and where it sits on its page.

    """

    block_id: str
    rect: Rect


def _scan_images(blocks: tuple[PlacedBlock, ...], visit: Callable[[PlacedBlock], bool]) -> bool:
    """Visit every image block (incl. table cells) in paint order.

    stop).
    """
    for block in blocks:
        if block.image is not None and visit(block):
            return True
        if block.table is not None:
            for row in block.table.rows:
                for cell in row.cells:
                    if _scan_images(cell.blocks, visit):
                        return True
    return False


def _hit_image(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
    want: Callable[[PlacedImage], bool],
) -> ObjectHit | None:
    """Topmost image under a page point matching ``want`` - including images
    inside table cells. page.blocks is in paint order, so keeping the LAST match
    yields the visually-topmost image. (Band objects stay read-only.)

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    hit: ObjectHit | None = None

    def visit(block: PlacedBlock) -> bool:
        nonlocal hit
        im = block.image
        if im is None:
            return False  # unreachable - _scan_images only calls back on images
        if not want(im):
            return False
        if x >= block.x and x <= block.x + im.width and y >= block.y and y <= block.y + im.height:
            hit = ObjectHit(
                block_id=block.block_id,
                rect=Rect(
                    page_index=page_index, x=block.x, y=block.y, width=im.width, height=im.height
                ),
            )
        return False

    _scan_images(page.blocks, visit)
    return hit


def _foreground_image(im: PlacedImage) -> bool:
    """
    Keep images whose ``behind`` flag is not exactly true (absent, None and
    False all match)."""
    return im.behind is not True


def hit_test_object(
    tree: LayoutTree, page_index: int, x: float, y: float
) -> ObjectHit | None:
    """Foreground image (inline or in-front-of-text anchor) under a page point.
    Behind-text backgrounds are excluded - those select only via the gaps (see
    hit_test_selectable_object), so clicks on the text in front fall through.

    """
    return _hit_image(tree, page_index, x, y, _foreground_image)


def hit_test_behind_object(
    tree: LayoutTree, page_index: int, x: float, y: float
) -> ObjectHit | None:
    """Behind-text image under a page point (full-page backgrounds).

    """
    return _hit_image(tree, page_index, x, y, lambda im: im.behind is True)


def point_on_text(
    tree: LayoutTree, page_index: int, x: float, y: float, scope: GeoScope | None = None
) -> bool:
    """True when (x,y) lands on the painted glyphs of some text line on the page.
    Lets a behind-text image stay selectable in its empty regions without ever
    stealing a click meant for the text drawn on top of it.

    """
    if scope is None:
        page = _page_of(tree, page_index)
        if page is None:
            return False
        entries = _page_contrib(page).entries
        span_start, span_end = 0, len(entries)
    else:
        idx = _get_index(tree, scope)
        entries = idx.entries
        span_start, span_end = _page_span(idx, page_index)
    for i in range(span_start, span_end):
        e = entries[i]
        top = e.block.y + e.line.y
        bottom = top + e.line.height
        if y < top or y >= bottom:
            continue
        first = e.line.fragments[0] if e.line.fragments else None
        last = e.line.fragments[-1] if e.line.fragments else None
        if first is None or last is None:
            continue  # blank line - no glyphs, let the click pass through
        left = e.block.x + first.x
        right = e.block.x + last.x + last.width
        if x >= left and x <= right:
            return True
    return False


def shape_text_at(
    tree: LayoutTree, page_index: int, x: float, y: float
) -> str | None:
    """Block id of the placed shape whose text-box line covers (x, y).

    Shape text lives outside the body index (only a ShapeScope sees it), so a
    click on e.g. the cover design's white text would miss ``point_on_text``
    and fall through to the behind-text cover image - the image stole the
    click and the text could never be reached. Callers use this to keep such
    clicks away from the behind layer (selection parity).

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    for b in page.blocks:
        if b.shape is None or b.shape.text is None:
            continue
        if point_on_text(
            tree, page_index, x, y, ShapeScope(shape=b.block_id, page_index=page_index)
        ):
            return b.block_id
    return None


def hit_test_equation(
    tree: LayoutTree, page_index: int, x: float, y: float
) -> ObjectHit | None:
    """Display-equation block under a page point (incl. equations inside table
    cells). Equations aren't object-selectable like images (no resize frame);
    this is used by the context menu to offer "Edit Equation…". Returns the
    topmost match.

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    hit: ObjectHit | None = None

    def scan(blocks: tuple[PlacedBlock, ...]) -> None:
        nonlocal hit
        for block in blocks:
            if block.equation is not None:
                eq = block.equation
                if (
                    x >= block.x
                    and x <= block.x + eq.width
                    and y >= block.y
                    and y <= block.y + eq.height
                ):
                    hit = ObjectHit(
                        block_id=block.block_id,
                        rect=Rect(
                            page_index=page_index,
                            x=block.x,
                            y=block.y,
                            width=eq.width,
                            height=eq.height,
                        ),
                    )
            if block.table is not None:
                for row in block.table.rows:
                    for cell in row.cells:
                        scan(cell.blocks)

    scan(page.blocks)
    return hit


def hit_test_custom(
    tree: LayoutTree, page_index: int, x: float, y: float
) -> ObjectHit | None:
    """Custom block under a page point (incl. custom blocks inside table cells).
    Object-selectable like an equation - a plain, non-resizable selection box.

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    hit: ObjectHit | None = None

    def scan(blocks: tuple[PlacedBlock, ...]) -> None:
        nonlocal hit
        for block in blocks:
            if block.custom is not None:
                cu = block.custom
                if (
                    x >= block.x
                    and x <= block.x + cu.width
                    and y >= block.y
                    and y <= block.y + cu.height
                ):
                    hit = ObjectHit(
                        block_id=block.block_id,
                        rect=Rect(
                            page_index=page_index,
                            x=block.x,
                            y=block.y,
                            width=cu.width,
                            height=cu.height,
                        ),
                    )
            if block.table is not None:
                for row in block.table.rows:
                    for cell in row.cells:
                        scan(cell.blocks)

    scan(page.blocks)
    return hit


def _foreground_shape(s: PlacedShape) -> bool:
    """
    Keep shapes whose ``behind`` flag is not exactly true (layer filter)."""
    return s.behind is not True


def hit_test_shape(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
    want: Callable[[PlacedShape], bool] | None = None,
) -> ObjectHit | None:
    """Drawing shape under a page point (incl. shapes inside table cells).
    Object-selectable + resizable like an image - the topmost match in paint
    order. ``want`` filters by layer (default: foreground - inline /
    in-front-of-text; a behind-text shape only matches when explicitly
    requested, so text on top stays clickable - mirrors ``_hit_image``,
    ).

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    predicate = want if want is not None else _foreground_shape
    hit: ObjectHit | None = None

    def scan(blocks: tuple[PlacedBlock, ...]) -> None:
        nonlocal hit
        for block in blocks:
            if block.shape is not None and predicate(block.shape):
                sh = block.shape
                if (
                    x >= block.x
                    and x <= block.x + sh.width
                    and y >= block.y
                    and y <= block.y + sh.height
                ):
                    hit = ObjectHit(
                        block_id=block.block_id,
                        rect=Rect(
                            page_index=page_index,
                            x=block.x,
                            y=block.y,
                            width=sh.width,
                            height=sh.height,
                        ),
                    )
            if block.table is not None:
                for row in block.table.rows:
                    for cell in row.cells:
                        scan(cell.blocks)

    scan(page.blocks)
    return hit


def hit_test_selectable_object(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
    scope: GeoScope | None = None,
) -> ObjectHit | None:
    """Object to select for a click/right-click at a page point: a foreground
    image wins anywhere it's hit; a behind-text image is selectable only where
    no text covers it (so text on top stays clickable).

    """
    fg = hit_test_object(tree, page_index, x, y)
    if fg is not None:
        return fg
    sh = hit_test_shape(tree, page_index, x, y)  # foreground shapes (behind excluded)
    if sh is not None:
        return sh
    eq = hit_test_equation(tree, page_index, x, y)
    if eq is not None:
        return eq
    cu = hit_test_custom(tree, page_index, x, y)
    if cu is not None:
        return cu
    if point_on_text(tree, page_index, x, y, scope):
        return None
    # Shape text-box lines (wps:txbx) are body-invisible but still text: a click
    # on them must not fall through to the behind cover image underneath.
    if shape_text_at(tree, page_index, x, y) is not None:
        return None
    # Behind-text layer: an anchored image or shape, selectable only where no
    # text covers it (so text on top keeps the click).
    behind = hit_test_behind_object(tree, page_index, x, y)
    if behind is not None:
        return behind
    return hit_test_shape(tree, page_index, x, y, lambda s: s.behind is True)


def _scan_equation_rect(
    blocks: tuple[PlacedBlock, ...], block_id: str, page_index: int
) -> Rect | None:
    """First placed equation rectangle matching ``block_id`` (including cells).

    Unlike the last-match equation hit scan, this returns the first match.
    """
    for block in blocks:
        if block.equation is not None and block.block_id == block_id:
            return Rect(
                page_index=page_index,
                x=block.x,
                y=block.y,
                width=block.equation.width,
                height=block.equation.height,
            )
        if block.table is not None:
            for row in block.table.rows:
                for cell in row.cells:
                    r = _scan_equation_rect(cell.blocks, block_id, page_index)
                    if r is not None:
                        return r
    return None


def _image_rect_of(page: Page, block_id: str) -> Rect | None:
    found: list[Rect] = []

    def visit(block: PlacedBlock) -> bool:
        if block.block_id != block_id:
            return False
        im = block.image
        if im is None:
            return False  # unreachable - _scan_images only calls back on images
        found.append(
            Rect(
                page_index=page.index,
                x=block.x,
                y=block.y,
                width=im.width,
                height=im.height,
            )
        )
        return True

    _scan_images(page.blocks, visit)
    return found[0] if found else None


def _custom_rect_of(page: Page, block_id: str) -> Rect | None:
    found: list[Rect] = []

    def scan(blocks: tuple[PlacedBlock, ...]) -> None:
        for block in blocks:
            if block.custom is not None and block.block_id == block_id:
                found.append(
                    Rect(
                        page_index=page.index,
                        x=block.x,
                        y=block.y,
                        width=block.custom.width,
                        height=block.custom.height,
                    )
                )
                return
            if block.table is not None:
                for row in block.table.rows:
                    for cell in row.cells:
                        scan(cell.blocks)

    scan(page.blocks)
    return found[-1] if found else None


def _shape_rect_of(page: Page, block_id: str) -> Rect | None:
    """Return the last matching shape rectangle on the page, descending into
    table cells.
    """
    found: list[Rect] = []

    def scan(blocks: tuple[PlacedBlock, ...]) -> None:
        for block in blocks:
            if block.shape is not None and block.block_id == block_id:
                found.append(
                    Rect(
                        page_index=page.index,
                        x=block.x,
                        y=block.y,
                        width=block.shape.width,
                        height=block.shape.height,
                    )
                )
                return
            if block.table is not None:
                for row in block.table.rows:
                    for cell in row.cells:
                        scan(cell.blocks)

    scan(page.blocks)
    return found[-1] if found else None


def _build_object_rect_map(tree: LayoutTree) -> dict[str, Rect]:
    """Build all object rects for ``tree`` in one pass matching legacy precedence."""
    # Separate per-kind dicts keep exact image > equation > custom > shape priority
    # and match per-page scan semantics (first image/equation; last custom/shape on
    # first matching page).
    images: dict[str, Rect] = {}
    equations: dict[str, Rect] = {}
    customs: dict[str, Rect] = {}
    shapes: dict[str, Rect] = {}

    def scan_blocks(blocks: tuple[PlacedBlock, ...], page_idx: int) -> None:
        custom_seen_on_page: set[str] = set()
        shape_seen_on_page: set[str] = set()
        for block in blocks:
            bid = block.block_id
            if block.image is not None and bid not in images:
                images[bid] = Rect(
                    page_index=page_idx,
                    x=block.x,
                    y=block.y,
                    width=block.image.width,
                    height=block.image.height,
                )
            if block.equation is not None and bid not in equations:
                equations[bid] = Rect(
                    page_index=page_idx,
                    x=block.x,
                    y=block.y,
                    width=block.equation.width,
                    height=block.equation.height,
                )
            if block.custom is not None:
                if bid not in customs or bid in custom_seen_on_page:
                    custom_seen_on_page.add(bid)
                    customs[bid] = Rect(
                        page_index=page_idx,
                        x=block.x,
                        y=block.y,
                        width=block.custom.width,
                        height=block.custom.height,
                    )
            if block.shape is not None:
                if bid not in shapes or bid in shape_seen_on_page:
                    shape_seen_on_page.add(bid)
                    shapes[bid] = Rect(
                        page_index=page_idx,
                        x=block.x,
                        y=block.y,
                        width=block.shape.width,
                        height=block.shape.height,
                    )
            if block.table is not None:
                for row in block.table.rows:
                    for cell in row.cells:
                        scan_blocks(cell.blocks, page_idx)

    for page in tree.pages:
        scan_blocks(page.blocks, page.index)

    out: dict[str, Rect] = {}
    out.update(shapes)
    out.update(customs)
    out.update(equations)
    out.update(images)
    return out


def object_rect(tree: LayoutTree, block_id: str) -> Rect | None:
    """Where the selection frame for an image OR equation block lives right now
    (post-relayout) - drives the object frame for both. Custom blocks and
    drawing shapes carry their box on their payload, so they scan too.

    """
    rect_map = _object_rect_cache.get(tree)
    if rect_map is None:
        rect_map = _build_object_rect_map(tree)
        _object_rect_cache.set(tree, rect_map)
    return rect_map.get(block_id)


def list_selectable_objects(tree: LayoutTree) -> list[str]:
    """Every object-selectable block (image / drawing shape / display equation /
    custom) in page + reading order, including those nested in table cells and
    the behind-text layer - the order the keyboard object-focus cycle (Tab / F6,
    ) steps through. De-duplicated (an object never splits across pages, but
    the scan is defensive) so each object appears once.

    """
    ids: list[str] = []
    seen: set[str] = set()

    def push(block_id: str) -> None:
        if block_id not in seen:
            seen.add(block_id)
            ids.append(block_id)

    def scan(blocks: tuple[PlacedBlock, ...]) -> None:
        for block in blocks:
            if (
                block.image is not None
                or block.shape is not None
                or block.equation is not None
                or block.custom is not None
            ):
                push(block.block_id)
            if block.table is not None:
                for row in block.table.rows:
                    for cell in row.cells:
                        scan(cell.blocks)

    for page in tree.pages:
        scan(page.blocks)
    return ids


@dataclass(frozen=True, slots=True)
class InlineEquationRange:
    """The character range of a hit inline equation run (one U+FFFC)."""

    block_id: str
    start: int
    end: int


def inline_equation_at(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
    scope: GeoScope | None = None,
) -> InlineEquationRange | None:
    """Inline equation under a page point: the character RANGE of the equation
    run (one U+FFFC), so a click can select it like a small inline object.

    """
    if scope is None:
        # A click only needs the clicked page; building the merged whole-tree
        # index costs ~16s at 64k pages. A stale page index from before a tree
        # swap has no hit.
        page = _page_of(tree, page_index)
        if page is None:
            return None
        entries = _page_contrib(page).entries
        span_start, span_end = 0, len(entries)
    else:
        idx = _get_index(tree, scope)
        entries = idx.entries
        span_start, span_end = _page_span(idx, page_index)
    for i in range(span_start, span_end):
        e = entries[i]
        top = e.block.y + e.line.y
        if y < top or y >= top + e.line.height:
            continue
        for frag in e.line.fragments:
            if frag.equation is None:
                continue
            fx = e.block.x + frag.x
            if x >= fx and x <= fx + frag.width:
                return InlineEquationRange(
                    block_id=frag.block_id, start=frag.start_offset, end=frag.end_offset
                )
    return None


def link_at(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
    scope: GeoScope | None = None,
) -> str | None:
    """Hyperlink under a page point, if the fragment there carries one.

    """
    if scope is None:
        page = _page_of(tree, page_index)
        if page is None:
            return None
        entries = _page_contrib(page).entries
        span_start, span_end = 0, len(entries)
    else:
        idx = _get_index(tree, scope)
        entries = idx.entries
        span_start, span_end = _page_span(idx, page_index)
    for i in range(span_start, span_end):
        e = entries[i]
        top = e.block.y + e.line.y
        if y < top or y >= top + e.line.height:
            continue
        for frag in e.line.fragments:
            fx = e.block.x + frag.x
            if x >= fx and x <= fx + frag.width:
                return frag.style.link
    return None


@dataclass(frozen=True, slots=True)
class ColumnBoundaryHit:
    """A hit column boundary of a table: an interior border, or - when
    ``outer`` is set - the table's own right border (the grip OOXML exposes to
    grow/shrink the whole table).

    """

    table_id: str
    #: Boundary between columns ``boundary_index`` and ``boundary_index + 1``.
    #: ``-1`` on an
    #: OUTER border (``outer is not None``): no column pair borders it, so the
    #: commit must branch on ``outer`` BEFORE any index guard - the guard would
    #: otherwise eat the hit.
    boundary_index: int
    x: float
    table_x: float
    table_width: float
    #: This table chunk's vertical extent on the hit page - drives the hover
    #: guide.
    page_index: int
    table_y: float
    table_height: float
    #: The table's CURRENTLY RENDERED per-column widths - lets a resize that
    #: exits autofit pin the on-screen proportions instead of a stale fractions
    #: snapshot. MODEL order (col 0 first) even under bidi_visual.
    col_widths: tuple[float, ...]
    #: ``w:bidiVisual`` - the grid paints right-to-left. The drag must flip its
    #: delta sign (a rightward drag shrinks the model column LEFT of
    #: ``boundary_index``).
    bidi_visual: bool
    #: ``None`` marks an interior border, which wins when an interior edge and
    #: the table's own edge fall in the same grip pixel, as OOXML prefers the
    #: inner grip. ``"end"`` marks the table's right border at
    #: ``table_x + sum(col_widths)``: dragging it grows or shrinks the whole
    #: table. ``"start"`` marks the left border, which is never produced: the
    #: move affordance is the table's corner handle
    #: (``hit_test_table_move_handle``), and the left edge stays grip-free so
    #: the two cannot claim the same pixel.
    outer: Literal["start", "end"] | None = None


COLUMN_GRIP_PX: float = 6.0


def hit_test_column_boundary(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
) -> ColumnBoundaryHit | None:
    """Column boundary of a body table within grip distance of a point.
    Boundaries come from ``col_widths``, not row cells - merged cells make row-cell
    edges unreliable as column markers.

    Two passes, in OOXML's precedence order: INTERIOR borders first (an inner
    grip wins the pixel it shares with the table's own edge), then the table's
    RIGHT border (``outer="end"``) - the grip that resizes the whole table.
    The LEFT border is deliberately absent: the table's move handle sits on the
    CORNER above it (``hit_test_table_move_handle``), and a grip there
    would fight the handle for the pixels they share.

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    for block in page.blocks:
        t = block.table
        if t is None:
            continue
        if y < t.y or y > t.y + t.height:
            continue
        # Under w:bidiVisual the grid is mirrored about its width (model column 0
        # paints at the right), so the boundary between columns ci and ci + 1 is
        # measured as the grid width minus the cumulative width to the left edge.
        # ``col_widths`` stays in model column order, so ``boundary_index`` maps
        # to the same columns.
        grid_width = sum(t.col_widths)
        cum_left = 0.0
        for ci in range(len(t.col_widths) - 1):
            cum_left += t.col_widths[ci]
            edge = t.x + (grid_width - cum_left if t.bidi_visual else cum_left)
            if abs(x - edge) <= COLUMN_GRIP_PX:
                return ColumnBoundaryHit(
                    table_id=block.block_id,
                    boundary_index=ci,
                    x=edge,
                    table_x=t.x,
                    table_width=t.width,
                    page_index=page_index,
                    table_y=t.y,
                    table_height=t.height,
                    col_widths=t.col_widths,
                    bidi_visual=bool(t.bidi_visual),
                )
    # Second pass: the table's own right border. The grid is anchored at the
    # table's left edge and mirrors inside itself under w:bidiVisual, so the
    # painted right border sits at the table's left edge plus the grid width in
    # both directions; dragging this edge grows the table without moving it.
    for block in page.blocks:
        t = block.table
        if t is None:
            continue
        if y < t.y or y > t.y + t.height:
            continue
        if not t.col_widths:
            continue
        grid_width = sum(t.col_widths)
        if grid_width <= 0:
            continue
        edge = t.x + grid_width
        if abs(x - edge) <= COLUMN_GRIP_PX:
            return ColumnBoundaryHit(
                table_id=block.block_id,
                boundary_index=-1,  # outer: no column pair borders it
                x=edge,
                table_x=t.x,
                table_width=t.width,
                page_index=page_index,
                table_y=t.y,
                table_height=t.height,
                col_widths=t.col_widths,
                bidi_visual=bool(t.bidi_visual),
                outer="end",
            )
    return None


@dataclass(frozen=True, slots=True)
class RowBoundaryHit:
    """A hit horizontal boundary (a row's bottom edge) of a table.

    """

    table_id: str
    #: MODEL index of the row whose bottom edge is being dragged.
    row_index: int
    #: Boundary y (page-local doc coords) and the row's top edge - drag delta is
    #: measured against the rendered height (y - row_top).
    y: float
    row_top: float
    #: This table chunk's horizontal extent on the hit page - drives the hover
    #: guide.
    page_index: int
    table_x: float
    table_width: float


ROW_GRIP_PX: float = 6.0

#: A thin row must keep a clickable caret band in its middle - otherwise the
#: grips of its top and bottom boundaries meet and there's nowhere left to place
#: the caret on the text. Reserve this many pixels at a row's centre; the grip
#: reaches into a row by at most (row_height - ROW_CARET_BAND_PX) / 2 from each
#: of its two edges.
ROW_CARET_BAND_PX: float = 6.0


def _row_grip_into(row_height: float) -> float:
    """How far a boundary grip may reach INTO an adjacent row of the given
    height, shrinking from ROW_GRIP_PX on thin rows so the centre stays
    caret-clickable.

    """
    return min(ROW_GRIP_PX, max(0, (row_height - ROW_CARET_BAND_PX) / 2))


def hit_test_row_boundary(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
) -> RowBoundaryHit | None:
    """Horizontal boundary (a row's bottom edge) of a body table within grip
    distance of a point. Mirrors ``hit_test_column_boundary``; the caller checks
    columns FIRST so a cell-corner pixel prefers the column grip. Every row's
    bottom edge is grabbable (including the last - unlike columns, a row drag
    sets that one row's height rather than redistributing). The returned
    row_index is the MODEL index (chunk offset + placed row), so a continuation
    page / repeated header maps back to the right model row.

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    for block in page.blocks:
        t = block.table
        if t is None:
            continue
        if x < t.x or x > t.x + t.width:
            continue
        for ri, row in enumerate(t.rows):
            edge = row.y + row.height
            # The grip reaches UP into this row and DOWN into the next, each
            # clamped so a thin row keeps a caret band in its centre. Below the
            # last placed row there is no competing text, so the downward reach
            # keeps the full grip.
            next_row = t.rows[ri + 1] if ri + 1 < len(t.rows) else None
            up_extent = _row_grip_into(row.height)
            down_extent = _row_grip_into(next_row.height) if next_row is not None else ROW_GRIP_PX
            within = edge - y <= up_extent if y <= edge else y - edge <= down_extent
            if within:
                return RowBoundaryHit(
                    table_id=block.block_id,
                    row_index=block.first_line_index + ri,
                    y=edge,
                    row_top=row.y,
                    page_index=page_index,
                    table_x=t.x,
                    table_width=t.width,
                )
    return None


#: OOXML's table move handle is a 14px icon sitting ON a table's top-left corner
#: (the four-way arrow you drag to reposition the block). It grew from the
#: first 12px draft because the icon reads too small to discover when it only
#: parks on the corner.
TABLE_MOVE_HANDLE_PX: float = 14.0
#: Reach AROUND that box: 3px OUTSIDE the corner (the icon overhangs the table,
#: so grabbing works from the gap above/left of it) and only 1px past its far
#: corner, leaving the first cell's text and its own grips their territory.
TABLE_MOVE_HANDLE_TOL_PX: float = 3.0
TABLE_MOVE_HANDLE_INNER_TOL_PX: float = 1.0


@dataclass(frozen=True, slots=True)
class TableMoveHandleHit:
    """OOXML's table move handle (the top-left corner icon) under a point.

    Carries the corner the icon is drawn at - same reason ``ColumnBoundaryHit``
    carries ``table_x``/``table_y``: the hover and the live drag preview need
    somewhere to paint the handle.

    """

    table_id: str
    page_index: int
    #: The table's top-left corner: the handle box starts there.
    x: float
    y: float


def hit_test_table_move_handle(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
) -> TableMoveHandleHit | None:
    """The table move handle under a point: the icon OOXML parks on a table's top-left corner,
    dragged to reposition the whole block.

    PRESS semantics: only the corner box itself (plus its small overhang) grabs the block, so
    a click anywhere else in a cell still places a caret or selects cells. Hovering is a
    different question - the icon must be FINDABLE, which is what ``table_move_affordance``
    answers (the whole table parks it).
    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    for block in page.blocks:
        t = block.table
        if t is None:
            continue
        if (
            t.x - TABLE_MOVE_HANDLE_TOL_PX
            <= x
            <= t.x + TABLE_MOVE_HANDLE_PX + TABLE_MOVE_HANDLE_INNER_TOL_PX
            and t.y - TABLE_MOVE_HANDLE_TOL_PX
            <= y
            <= t.y + TABLE_MOVE_HANDLE_PX + TABLE_MOVE_HANDLE_INNER_TOL_PX
        ):
            return TableMoveHandleHit(
                table_id=block.block_id, page_index=page_index, x=t.x, y=t.y
            )
    return None


def table_move_affordance(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
) -> TableMoveHandleHit | None:
    """The move handle's HOVER affordance: the corner quad, OR any point INSIDE
    the table - in both cases the hit parks the icon on the table's top-left
    corner (``x``/``y`` are always that corner).

    OOXML keeps the corner icon visible while the pointer rests anywhere over a
    table, so an ordinary user sees the thing to grab instead of having to hunt
    the one pixel it lives on. Presses must NOT widen with it (a click in a cell
    still has to place a caret), so ``on_mouse_down`` keeps probing
    ``hit_test_table_move_handle`` alone.

    """
    hit = hit_test_table_move_handle(tree, page_index, x, y)
    if hit is not None:
        return hit
    page = _page_of(tree, page_index)
    if page is None:
        return None
    for block in page.blocks:
        t = block.table
        if t is None:
            continue
        if t.x <= x <= t.x + t.width and t.y <= y <= t.y + t.height:
            return TableMoveHandleHit(
                table_id=block.block_id, page_index=page_index, x=t.x, y=t.y
            )
    return None


#: OOXML's bottom-corner resize targets: a square reaching ``TABLE_CORNER_PX``
#: INTO the table from the corner plus ``TABLE_CORNER_TOL_PX`` outside it. The
#: press probes the column/row GRIPS first, so their 6px bands along the bottom
#: edge and the right border keep their pixels and this corner owns the rest of
#: the square (the L-shaped interior + the little strip outside the table).
TABLE_CORNER_PX: float = 16.0
TABLE_CORNER_TOL_PX: float = 4.0


@dataclass(frozen=True, slots=True)
class TableCornerHit:
    """A table's bottom corner under a point - the diagonal resize affordance.

    Carries everything the preview and the commit both need (same contract as
    ``ColumnBoundaryHit``): the painted corner point, the table's box and grid,
    and - because a corner drag resizes the WHOLE table - one entry per placed
    row next to its model index, so the scaled heights can be previewed as
    lines and committed as ``SetRowHeightOp`` operations without re-reading the tree.

    """

    table_id: str
    page_index: int
    #: Which bottom corner: ``"end"`` = bottom-right (width AND height follow
    #: the pointer - the grid's painted right border sits there) or ``"start"``
    #: = bottom-left (height only: the grid is anchored at the table's LEFT
    #: edge, so widening from there would move the left edge/indent, which
    #: stays out of scope - see ``corner_drag_geometry``).
    corner: Literal["start", "end"]
    #: The painted corner point: ``(t.x + sum(col_widths), t.y + height)`` on
    #: ``"end"``, ``(t.x, t.y + height)`` on ``"start"``.
    x: float
    y: float
    table_x: float
    table_y: float
    table_width: float
    table_height: float
    #: The table's CURRENTLY RENDERED per-column widths (MODEL order) - the
    #: same snapshot ``ColumnBoundaryHit`` carries.
    col_widths: tuple[float, ...]
    #: w:bidiVisual - the grid paints right-to-left (read on press; the right
    #: border moves with the pointer either way, the mirror lives in the lines).
    bidi_visual: bool
    #: MODEL row index of each placed row of this chunk (chunk offset + placed
    #: row, the mapping ``hit_test_row_boundary`` uses).
    row_indices: tuple[int, ...]
    #: The rendered height each of those rows had when the corner was grabbed -
    #: the drag scales them all by one ratio.
    row_heights: tuple[float, ...]


def hit_test_table_corner(
    tree: LayoutTree,
    page_index: int,
    x: float,
    y: float,
) -> TableCornerHit | None:
    """A table's bottom corner within grip distance of a point.

    Both bottom corners are targets (bottom-right resizes width + height,
    bottom-left height only). Probed AFTER the column/row grips by every caller
    - a grip band and a corner square overlap near the very corner, and the
    border grips keep the pixels they already owned (OOXML draws the same
    diagonal zone just inside the corner).

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    for block in page.blocks:
        t = block.table
        if t is None or not t.col_widths:
            continue
        bottom = t.y + t.height
        if y < bottom - TABLE_CORNER_PX or y > bottom + TABLE_CORNER_TOL_PX:
            continue
        grid = sum(t.col_widths)
        corners: tuple[tuple[Literal["start", "end"], float, float, float], ...] = (
            ("end", t.x + grid, t.x + grid - TABLE_CORNER_PX, t.x + grid + TABLE_CORNER_TOL_PX),
            ("start", t.x, t.x - TABLE_CORNER_TOL_PX, t.x + TABLE_CORNER_PX),
        )
        for corner, cx, lo_x, hi_x in corners:
            if lo_x <= x <= hi_x:
                return TableCornerHit(
                    table_id=block.block_id,
                    page_index=page_index,
                    corner=corner,
                    x=cx,
                    y=bottom,
                    table_x=t.x,
                    table_y=t.y,
                    table_width=t.width,
                    table_height=t.height,
                    col_widths=t.col_widths,
                    bidi_visual=bool(t.bidi_visual),
                    row_indices=tuple(
                        block.first_line_index + ri for ri in range(len(t.rows))
                    ),
                    row_heights=tuple(row.height for row in t.rows),
                )
    return None


@dataclass(frozen=True, slots=True)
class CellHit:
    """A point's table cell in GRID coordinates (body tables only): the ORIGIN
    (top-left grid slot) of the merged cell the point lands in, so a point
    anywhere inside a merged cell spanning columns or rows maps to one stable
    coordinate - a
    drag across a spanning cell (e.g. a full-width header) stays in that single
    cell instead of flipping columns and tripping a false cross-cell selection.

    """

    table_id: str
    row: int
    col: int


_TABLE_ROW_INDEX_CACHE: dict[int, tuple[object, tuple[float, ...], bool]] = {}


def _table_row_index(table: Any) -> tuple[tuple[float, ...], bool]:
    tid = id(table)
    cached = _TABLE_ROW_INDEX_CACHE.get(tid)
    if cached is not None and cached[0] is table:
        return cached[1], cached[2]
    row_ys = tuple(r.y for r in table.rows)
    has_row_span = any(
        cell.height > row.height + 0.5
        for row in table.rows
        for cell in row.cells
    )
    if len(_TABLE_ROW_INDEX_CACHE) >= 64:
        _TABLE_ROW_INDEX_CACHE.clear()
    _TABLE_ROW_INDEX_CACHE[tid] = (table, row_ys, has_row_span)
    return row_ys, has_row_span


def hit_test_cell(
    tree: LayoutTree, page_index: int, x: float, y: float
) -> CellHit | None:
    """A point's table cell, in GRID coordinates (body tables only).

    """
    page = _page_of(tree, page_index)
    if page is None:
        return None
    for block in page.blocks:
        t = block.table
        if t is None:
            continue
        if x < t.x or x > t.x + t.width or y < t.y or y > t.y + t.height:
            continue
        rows = t.rows
        if len(rows) > 16:
            row_ys, has_row_span = _table_row_index(t)
            if not has_row_span:
                ri = bisect.bisect_right(row_ys, y) - 1
                candidate_rows = rows[max(0, ri) : ri + 2] if ri >= 0 else rows[:1]
            else:
                candidate_rows = rows
        else:
            candidate_rows = rows
        # Placed cell boxes tile the table (a merged cell covers its whole
        # rectangle, including row-span holes), so the box containing the point is
        # the merged cell itself - its origin is the stable grid coordinate.
        for row in candidate_rows:
            for cell in row.cells:
                inside = (
                    x >= cell.x
                    and x < cell.x + cell.width
                    and y >= cell.y
                    and y < cell.y + cell.height
                )
                if inside:
                    return CellHit(
                        table_id=block.block_id, row=cell.origin_row, col=cell.origin_col
                    )
    return None


def cell_range_rects(
    tree: LayoutTree,
    table_id: str,
    r0: int,
    c0: int,
    r1: int,
    c1: int,
) -> list[Rect]:
    """Pixel rectangles covering a NORMALIZED grid rectangle [r0..r1]×[c0..c1] of
    a table (one per page chunk it spans). The caller normalizes against the
    model grid first so the rectangle aligns to whole merged cells.

    """
    rects: list[Rect] = []
    for page_index in range(len(tree.pages)):
        page = tree.pages[page_index]
        for block in page.blocks:
            t = block.table
            if t is None or block.block_id != table_id:
                continue
            chunk_first = block.first_line_index
            chunk_last = chunk_first + len(t.rows) - 1
            lo = max(r0, chunk_first)
            hi = min(r1, chunk_last)
            if lo > hi:
                continue
            top_row = t.rows[lo - chunk_first]
            bot_row = t.rows[hi - chunk_first]
            # The caller passes normalized non-negative grid columns; clamping
            # the slice bounds to [0, len(col_widths)] keeps the rectangle inside
            # the table even when c0 or c1 lies beyond the column list.
            x_left = t.x
            for i in range(0, max(0, min(c0, len(t.col_widths)))):
                x_left += t.col_widths[i]
            width = 0.0
            for i in range(max(c0, 0), min(c1 + 1, len(t.col_widths))):
                width += t.col_widths[i]
            rects.append(
                Rect(
                    page_index=page_index,
                    x=x_left,
                    y=top_row.y,
                    width=width,
                    height=bot_row.y + bot_row.height - top_row.y,
                )
            )
    return rects


@dataclass(frozen=True, slots=True)
class DocumentEdges:
    """First/last positions of the (scoped) document.

    ``{ start: DocPosition; end: DocPosition }``.
    """

    start: DocPosition
    end: DocPosition


def document_edges(tree: LayoutTree, scope: GeoScope | None = None) -> DocumentEdges | None:
    """First/last positions in the document - or in the scoped band story.

    """
    if scope is not None:
        idx = _get_index(tree, scope)
        first = idx.entries[0] if idx.entries else None
        last = idx.entries[-1] if idx.entries else None
    else:
        # Only the first/last non-empty page is needed; merging every page
        # would build the whole-tree index (~16s at 64k pages).
        first = None
        for page in tree.pages:
            entries = _page_contrib(page).entries
            if entries:
                first = entries[0]
                break
        last = None
        for page in reversed(tree.pages):
            entries = _page_contrib(page).entries
            if entries:
                last = entries[-1]
                break
    if first is None or last is None:
        return None
    return DocumentEdges(
        start=DocPosition(block_id=first.block.block_id, offset=first.start_offset),
        end=DocPosition(block_id=last.block.block_id, offset=last.end_offset),
    )
