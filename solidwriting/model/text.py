# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared text helpers over the model - paragraph space, locations, caret steps."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Literal, cast

from unified_libs.unicode_text.segmenter import graphemes, words
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.model.document import (
    BAND_CONTAINERS,
    BandContainer,
    Block,
    BookmarkRange,
    CharStyle,
    Document,
    Paragraph,
    Run,
    SectionProps,
    ShapeBlock,
    TableBlock,
)
from solidwriting.model.sections import band_attr
from solidwriting.model.table_styles import WeakIdentityMap

__all__ = [
    "BandLocation",
    "BandName",
    "CellLocation",
    "ContainerWhere",
    "EndnoteLocation",
    "FootnoteLocation",
    "ParaLocation",
    "ShapeLocation",
    "TopLocation",
    "_para_scan_stats",
    "band_paragraph_ids",
    "band_paragraphs",
    "block_by_id",
    "block_exists",
    "block_index_of",
    "body_paragraphs",
    "container_list_of",
    "graphemes",
    "is_hidden_paragraph",
    "is_in_cell",
    "iter_paragraphs",
    "locate_paragraph",
    "navigable_band_paragraphs",
    "navigable_paragraphs",
    "next_grapheme",
    "next_word_end",
    "paragraph_at",
    "paragraphs_of",
    "prev_grapheme",
    "prev_word_start",
    "replace_paragraph_at",
    "reset_para_scan_stats",
    "shape_text_paragraph_ids",
    "style_at_runs",
    "style_of_char_at",
    "text_of_block",
    "text_of_runs",
    "words",
]

# ---------------------------------------------------------------------------
# Step-0 perf diagnostic.

# Counts how often the paragraph list is rebuilt and how many slots are walked,
# i.e. the work a document-keyed index eliminates. Used by the perf read tests.


@dataclass
class _ParaScanStats:

    enabled: bool = False
    # # of full-document traversals (paragraphs_of calls).
    full_calls: int = 0
    # Sum of full-list lengths returned (body + band paragraphs walked).
    full_slots: int = 0
    # # of band_paragraphs calls (incl. the O(N²) is-band-paragraph filter).
    band_calls: int = 0
    # Sum of band-list lengths walked.
    band_slots: int = 0


_para_scan_stats: Final[_ParaScanStats] = _ParaScanStats()


def reset_para_scan_stats() -> None:
    """Zero every ``_para_scan_stats`` counter."""
    _para_scan_stats.full_calls = 0
    _para_scan_stats.full_slots = 0
    _para_scan_stats.band_calls = 0
    _para_scan_stats.band_slots = 0


# ---------------------------------------------------------------------------
# Paragraph space (walkers first, then the per-document indexes).

_hidden_cache: Final[WeakIdentityMap[bool]] = WeakIdentityMap()


def is_hidden_paragraph(p: Paragraph) -> bool:
    """
    A truly empty paragraph (no text at all) is NOT hidden - it is a normal
    blank line, never laid out but caret-reachable and deletable.

    Memoized per paragraph identity: ``Paragraph`` is frozen, so any change
    produces a new object and an identity hit is always the same value. The
    layout measure pass asks every block on every keystroke; the cache turns
    that into one dict lookup per unchanged paragraph.
    """
    cached = _hidden_cache.get(p)
    if cached is not None:
        return cached
    # A non-empty Python str always spans >= 1 UTF-16 code unit, so `r.text`
    if not any(r.text for r in p.runs):
        result = p.style.mark_hidden is True
    else:
        result = all(not r.text or r.style.hidden is True for r in p.runs)
    _hidden_cache.set(p, result)
    return result


def _iter_paragraphs_in_blocks(
    blocks: Sequence[Block],
    include_cells: bool,
    include_shape_text: bool = True,
) -> Iterator[Paragraph]:
    """
    Cell content stays one level deep: a text box nested INSIDE a table cell is
    not an editable/locatable paragraph flow (locate_paragraph indexes only
    top-level shapes), so cells are entered with ``include_shape_text=False`` -
    else find/replace would iterate a paragraph no content op can locate.
    """
    for b in blocks:
        if b.kind == "paragraph":
            yield b
        elif b.kind == "table" and include_cells:
            for row in b.rows:
                for cell in row.cells:
                    yield from _iter_paragraphs_in_blocks(
                        cell.blocks, include_cells, False
                    )
        elif b.kind == "shape" and include_cells and include_shape_text and b.text is not None:
            # A TOP-LEVEL drawing shape's text box body is a nested paragraph
            # sub-flow (like a table cell) - include it so the caret can reach
            # it and content ops locate its paragraphs.
            yield from b.text.blocks


def _paragraphs_in_blocks(
    blocks: Sequence[Block],
    include_cells: bool,
    include_shape_text: bool = True,
) -> list[Paragraph]:
    """Materialize :func:`_iter_paragraphs_in_blocks` for index-style callers."""
    return list(_iter_paragraphs_in_blocks(blocks, include_cells, include_shape_text))


BandName = Literal["header", "footer"]

ContainerWhere = Literal["body", BandContainer]


def _band_blocks(doc: Document, band: BandContainer) -> tuple[Block, ...]:
    blocks: tuple[Block, ...] | None = getattr(doc.section, band_attr(band))
    return () if blocks is None else blocks


def _section_with_band(
    section: SectionProps, band: BandContainer, blocks: tuple[Block, ...]
) -> SectionProps:
    changes: dict[str, Any] = {band_attr(band): blocks}
    return replace(section, **changes)


def _with_container(
    doc: Document, where: ContainerWhere, blocks: tuple[Block, ...]
) -> Document:
    if where == "body":
        return replace(doc, blocks=blocks)
    section = _section_with_band(doc.section, cast(BandContainer, where), blocks)
    return replace(doc, section=section)


def band_paragraphs(doc: Document, band: BandContainer) -> tuple[Paragraph, ...]:
    """Editable paragraphs of one margin band container, document order -
    INCLUDING band-table cells (imported footers are routinely tables)."""
    out = tuple(_paragraphs_in_blocks(_band_blocks(doc, band), True))
    if _para_scan_stats.enabled:
        _para_scan_stats.band_calls += 1
        _para_scan_stats.band_slots += len(out)
    return out


def body_paragraphs(doc: Document) -> tuple[Paragraph, ...]:
    """Body paragraphs in document order, INCLUDING table-cell paragraphs (one
    level deep). Excludes margin bands and footnote notes - the body story only."""
    return tuple(_paragraphs_in_blocks(doc.blocks, True))


@dataclass(frozen=True, slots=True)
class _ParaIndex:

    # None on an edit node: materialize the tuple lazily from its parent chain.
    # Single-id lookup resolves either a same-id replacement or a split overlay.
    paragraphs: tuple[Paragraph, ...] | None
    # id -> its index in `paragraphs` (FIRST occurrence wins for a duplicate id).
    # Shared across an edit chain: replacing a paragraph keeps every index.
    by_id: Mapping[str, int]
    # Ambiguous ids cannot identify which paragraph a location replaced.
    duplicate_ids: frozenset[str] = frozenset()
    parent: _ParaIndex | None = None
    override: Paragraph | None = None
    override_index: int = -1
    split_tail: Paragraph | None = None
    split_depth: int = 0
    # Number of same-id/split overlays since the last tuple-bearing index.
    chain_depth: int = 0


_para_index_cache: Final[WeakIdentityMap[_ParaIndex]] = WeakIdentityMap()
_PARA_INDEX_CHAIN_COMPACT_DEPTH: Final = 128


def _build_para_index(doc: Document) -> _ParaIndex:
    paragraphs = list(iter_paragraphs(doc))
    by_id: dict[str, int] = {}
    duplicate_ids: set[str] = set()
    for i, p in enumerate(paragraphs):  
        if p.id not in by_id:
            by_id[p.id] = i
        else:
            duplicate_ids.add(p.id)
    if _para_scan_stats.enabled:
        _para_scan_stats.full_calls += 1
        _para_scan_stats.full_slots += len(paragraphs)
    return _ParaIndex(tuple(paragraphs), by_id, frozenset(duplicate_ids))


def _para_index(doc: Document) -> _ParaIndex:
    idx = _para_index_cache.get(doc)
    if idx is None:
        idx = _build_para_index(doc)
        _para_index_cache.set(doc, idx)
    return idx


def _materialize_para_index(idx: _ParaIndex) -> _ParaIndex:
    """Flatten an edit chain into a tuple-bearing index.

    A chain node carries only its one replaced paragraph (O(1) per edit), so
    materialization is deferred until a caller actually needs the tuple. The
    Same-id edits share the map; split overlays are materialized into a real
    current dictionary rather than reusing an ancestor's ordinals.
    """
    if idx.paragraphs is not None:
        return idx
    actions: list[_ParaIndex] = []
    node = idx
    while node.paragraphs is None:
        actions.append(node)
        parent = node.parent
        if parent is None:
            raise AssertionError("paragraph index chain has no root")
        node = parent
    paragraphs = list(node.paragraphs)
    for action in reversed(actions):
        if action.override is None:
            raise AssertionError("paragraph index chain is missing its override")
        if action.split_tail is None:
            paragraphs[action.override_index] = action.override
        else:
            paragraphs[action.override_index:action.override_index + 1] = [
                action.override, action.split_tail
            ]
    by_id = idx.by_id if isinstance(idx.by_id, dict) else dict(idx.by_id)
    return _ParaIndex(tuple(paragraphs), by_id, idx.duplicate_ids)


def _compact_para_index_if_needed(idx: _ParaIndex) -> _ParaIndex:
    """Flatten long edit chains before lookup and retained blocks grow."""
    if idx.chain_depth >= _PARA_INDEX_CHAIN_COMPACT_DEPTH:
        return _materialize_para_index(idx)
    return idx


def _inherit_para_index(
    doc: Document, new_doc: Document, old: Paragraph, new: Paragraph
) -> None:
    """Carry the paragraph index (and the loc key) across a same-id swap.

    The body is an immutable tuple per Document identity, so every keystroke
    would rebuild the whole id map (~301ms at 400k blocks) and re-walk the
    loc fingerprint (~86ms). Replacing one paragraph with a new one that keeps
    its id moves no index at all: share by_id and defer the tuple patch. The
    deferred chain is periodically flattened to bound lookup and retention.
    """
    # A stale/manual location can point at a nonparagraph despite paragraph_at's
    # annotation; its replacement changes the location index's structure.
    if not isinstance(old, Paragraph) or not isinstance(new, Paragraph) or new.id != old.id:
        return
    idx = _para_index_cache.get(doc)
    if idx is not None and new.id not in idx.duplicate_ids:
        i = idx.by_id.get(new.id)
        if i is not None:
            inherited = _ParaIndex(
                paragraphs=None,
                by_id=idx.by_id,
                duplicate_ids=idx.duplicate_ids,
                parent=idx,
                override=new,
                override_index=i,
                split_depth=idx.split_depth,
                chain_depth=idx.chain_depth + 1,
            )
            _para_index_cache.set(
                new_doc, _compact_para_index_if_needed(inherited)
            )
    key = _loc_key_cache.get(doc)
    if key is not None:
        _loc_key_cache.set(new_doc, key)
    loc_index = _loc_index_cache.get(doc)
    if loc_index is not None:
        _loc_index_cache.set(new_doc, loc_index)


def _paragraph_at_index(idx: _ParaIndex, index: int) -> Paragraph:
    """Resolve one index through an edit chain without flattening it.

    block_by_id only needs the ONE paragraph a caller asked for, so walking
    the override chain (bounded by the edit depth) keeps the per-keystroke
    lookup O(1) instead of copying the whole paragraphs tuple.
    """
    node: _ParaIndex | None = idx
    while node is not None:
        if node.split_tail is not None:
            if index == node.override_index:
                assert node.override is not None
                return node.override
            if index == node.override_index + 1:
                return node.split_tail
            if index > node.override_index + 1:
                index -= 1
            node = node.parent
            continue
        if node.override is not None:
            if node.override_index == index:
                return node.override
            node = node.parent
            continue
        if node.paragraphs is not None:
            return node.paragraphs[index]
        node = node.parent
    raise AssertionError("paragraph index chain has no root")


def paragraphs_of(doc: Document) -> tuple[Paragraph, ...]:
    idx = _para_index(doc)
    if idx.paragraphs is None:
        # A structural split shifts many ordinals. Rebuilding in document order
        # avoids resolving every key through the overlay chain and repeatedly
        # inserting into a large list. Same-id-only edits retain their fast path.
        idx = _build_para_index(doc) if idx.split_depth else _materialize_para_index(idx)
        _para_index_cache.set(doc, idx)
    return cast(tuple[Paragraph, ...], idx.paragraphs)


def iter_paragraphs(doc: Document) -> Iterator[Paragraph]:
    """Stream the same paragraphs as :func:`paragraphs_of`, without building the
    full tuple or id map. Used by the cold word-count scan so a huge open never
    materializes a 900k-entry index just to add up words."""
    yield from _iter_paragraphs_in_blocks(doc.blocks, True)
    # Bands are tiny (six containers), so materialize each through the public
    # helper: it preserves document order and the band scan statistics that
    # callers use to profile paragraph scans.
    for band in BAND_CONTAINERS:
        yield from band_paragraphs(doc, band)
    for notes in (doc.footnotes or {}).values():
        yield from (block for block in notes if isinstance(block, Paragraph))
    for notes in (doc.endnotes or {}).values():
        yield from (block for block in notes if isinstance(block, Paragraph))


def block_by_id(doc: Document, block_id: str) -> Paragraph | None:
    """The paragraph with this id in ``paragraphs_of`` order, or None."""
    idx = _para_index(doc)
    i = idx.by_id.get(block_id)
    if i is None:
        return None
    if idx.paragraphs is not None:
        return idx.paragraphs[i]
    return _paragraph_at_index(idx, i)


def block_index_of(doc: Document, block_id: str) -> int:
    """Index of this id in ``paragraphs_of`` order; -1 when unknown."""
    return _para_index(doc).by_id.get(block_id, -1)


def _paragraph_index_count(idx: _ParaIndex) -> int:
    root = idx
    while root.paragraphs is None:
        parent = root.parent
        if parent is None:
            raise AssertionError("paragraph index chain has no root")
        root = parent
    return len(root.paragraphs) + idx.split_depth


def paragraph_count(doc: Document) -> int:
    """Number of paragraph slots, including paragraphs with duplicate IDs."""
    return _paragraph_index_count(_para_index(doc))


def paragraph_at_ordinal(doc: Document, ordinal: int) -> Paragraph:
    """Read one paragraph in document order without materializing the index."""
    idx = _para_index(doc)
    if ordinal < 0 or ordinal >= _paragraph_index_count(idx):
        raise IndexError("paragraph ordinal out of range")
    return _paragraph_at_index(idx, ordinal)


_band_id_cache: Final[WeakIdentityMap[frozenset[str]]] = WeakIdentityMap()


def band_paragraph_ids(doc: Document) -> frozenset[str]:
    """Every band (header/footer + variants) paragraph id - an O(1) membership
    test instead of re-walking all six band stories per query."""
    cached = _band_id_cache.get(doc)
    if cached is None:
        built: set[str] = set()
        for band in BAND_CONTAINERS:
            for p in band_paragraphs(doc, band):
                built.add(p.id)
        cached = frozenset(built)
        _band_id_cache.set(doc, cached)
    return cached


def _collect_shape_text_ids(blocks: Sequence[Block], into: set[str]) -> None:
    for b in blocks:
        if b.kind == "shape" and b.text is not None:
            for p in b.text.blocks:
                into.add(p.id)


_shape_text_id_cache: Final[WeakIdentityMap[frozenset[str]]] = WeakIdentityMap()


def shape_text_paragraph_ids(doc: Document) -> frozenset[str]:
    """Ids of every paragraph nested in a drawing shape's text box body (these
    ARE in ``paragraphs_of`` but form a CLOSED sub-flow - body caret navigation
    skips them). Only TOP-LEVEL shape text counts: a text box nested inside a
    table cell is read-only."""
    cached = _shape_text_id_cache.get(doc)
    if cached is None:
        built: set[str] = set()
        _collect_shape_text_ids(doc.blocks, built)
        for band in BAND_CONTAINERS:
            _collect_shape_text_ids(_band_blocks(doc, band), built)
        cached = frozenset(built)
        _shape_text_id_cache.set(doc, cached)
    return cached


_nav_cache: Final[WeakIdentityMap[tuple[Paragraph, ...]]] = WeakIdentityMap()


def navigable_paragraphs(doc: Document) -> tuple[Paragraph, ...]:
    """Body navigation order: ``paragraphs_of`` minus band paragraphs (they
    belong to their own story) and hidden (w:vanish) paragraphs. Memoized per
    document identity. Treat the result as IMMUTABLE."""
    cached = _nav_cache.get(doc)
    if cached is None:
        band_ids = band_paragraph_ids(doc)
        shape_ids = shape_text_paragraph_ids(doc)
        cached = tuple(
            p
            for p in paragraphs_of(doc)
            if p.id not in band_ids and p.id not in shape_ids and not is_hidden_paragraph(p)
        )
        _nav_cache.set(doc, cached)
    return cached


def first_navigable_paragraph(doc: Document) -> Paragraph | None:
    """The first entry ``navigable_paragraphs`` would return, streamed.

    The startup caret only needs the first paragraph. Building the full
    ``paragraphs_of`` tuple and its ``by_id`` map for a 904k-block document
    costs ~15s (measured at 64k pages), long enough to freeze the event loop
    during the initial caret seed. This walks the same source order lazily and
    applies the same band/shape/hidden filters, so the result is identical
    without materializing or caching a 900k-entry index.
    """
    # Body fast path: the overwhelmingly common document has a body
    # paragraph in its first blocks. Neither a top-level paragraph nor a
    # table-cell paragraph can be a band/shape paragraph, so the two full
    # 904k-block id-set scans below are pure startup cost. Skip a shape's
    # text flow (it is a closed sub-flow) and walk only body paragraphs.
    for block in doc.blocks:
        if block.kind == "paragraph":
            if not is_hidden_paragraph(block):
                return block
        elif block.kind == "table":
            for row in block.rows:
                for cell in row.cells:
                    for p in _iter_paragraphs_in_blocks(cell.blocks, True, False):
                        if not is_hidden_paragraph(p):
                            return p
    # No navigable body paragraph: fall back to the band/note order.
    band_ids = band_paragraph_ids(doc)
    shape_ids = shape_text_paragraph_ids(doc)
    for p in iter_paragraphs(doc):
        if (
            p.id in band_ids
            or p.id in shape_ids
            or is_hidden_paragraph(p)
        ):
            continue
        return p
    return None


_nav_band_cache: Final[WeakIdentityMap[dict[BandContainer, tuple[Paragraph, ...]]]] = (
    WeakIdentityMap()
)


def navigable_band_paragraphs(doc: Document, band: BandContainer) -> tuple[Paragraph, ...]:
    """Story navigation order for ONE band container: ``band_paragraphs`` minus
    the hidden paragraphs the caret skips. Memoized per (document, band)."""
    per_doc = _nav_band_cache.get(doc)
    if per_doc is None:
        per_doc = {}
        _nav_band_cache.set(doc, per_doc)
    cached = per_doc.get(band)
    if cached is None:
        cached = tuple(p for p in band_paragraphs(doc, band) if not is_hidden_paragraph(p))
        per_doc[band] = cached
    return cached


def _collect_block_ids(blocks: Sequence[Block], into: set[str]) -> None:
    for b in blocks:
        into.add(b.id)
        if b.kind == "table":
            for row in b.rows:
                for cell in row.cells:
                    _collect_block_ids(cell.blocks, into)


def block_exists(doc: Document, block_id: str) -> bool:
    """Does a block with this id exist anywhere in the document (any kind, any
    container, including table cells)?"""
    ids: set[str] = set()
    _collect_block_ids(doc.blocks, ids)
    for band in BAND_CONTAINERS:
        _collect_block_ids(_band_blocks(doc, band), ids)
    for notes in (doc.footnotes or {}).values():
        for p in notes:
            ids.add(p.id)
    for notes in (doc.endnotes or {}).values():
        for p in notes:
            ids.add(p.id)
    return block_id in ids


# ---------------------------------------------------------------------------
# Paragraph locator - content ops work on any paragraph, wherever it lives.



@dataclass(frozen=True, slots=True, kw_only=True)
class TopLocation:

    kind: Literal["top"] = "top"
    bi: int


@dataclass(frozen=True, slots=True, kw_only=True)
class CellLocation:

    kind: Literal["cell"] = "cell"
    where: ContainerWhere
    bi: int
    ri: int
    ci: int
    pi: int


@dataclass(frozen=True, slots=True, kw_only=True)
class BandLocation:

    kind: Literal["band"] = "band"
    band: BandContainer
    bi: int


@dataclass(frozen=True, slots=True, kw_only=True)
class FootnoteLocation:

    kind: Literal["footnote"] = "footnote"
    note_id: str
    pi: int


@dataclass(frozen=True, slots=True, kw_only=True)
class EndnoteLocation:

    kind: Literal["endnote"] = "endnote"
    note_id: str
    pi: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ShapeLocation:

    kind: Literal["shape"] = "shape"
    where: ContainerWhere
    bi: int
    pi: int


ParaLocation = (
    TopLocation | CellLocation | BandLocation | FootnoteLocation | EndnoteLocation | ShapeLocation
)


def container_list_of(doc: Document, where: ContainerWhere) -> tuple[Block, ...]:
    """Top-level block list of a container ("body" or a band story)."""
    return doc.blocks if where == "body" else _band_blocks(doc, cast(BandContainer, where))


_loc_index_cache: Final[WeakIdentityMap[Mapping[str, ParaLocation | int]]] = (
    WeakIdentityMap()
)
# Structural fingerprints memoized per document identity: an in-place paragraph
# swap keeps every id, so the child document inherits the parent's key without
# an O(N) walk (see _inherit_para_index).
_loc_key_cache: Final[WeakIdentityMap[tuple[object, ...]]] = WeakIdentityMap()
# Last built index keyed by its structural fingerprint, shared across document
# identities (see _loc_key). Single-threaded UI; the dict is read-only for
# callers - locate_paragraph is its only consumer.
_loc_index_store: tuple[tuple[object, ...], dict[str, ParaLocation | int]] | None = None


_SPLIT_OVERLAY_LIMIT: Final = 32


@dataclass(frozen=True, slots=True)
class _SplitOrdinals(Mapping[str, int]):
    parent: Mapping[str, int]
    at: int
    tail_id: str

    def __getitem__(self, key: str) -> int:
        if key == self.tail_id:
            return self.at + 1
        value = self.parent[key]
        return value + 1 if value > self.at else value

    def __iter__(self) -> Iterator[str]:
        yield from self.parent
        yield self.tail_id

    def __len__(self) -> int:
        return len(self.parent) + 1


@dataclass(frozen=True, slots=True)
class _SplitLocations(Mapping[str, ParaLocation | int]):
    parent: Mapping[str, ParaLocation | int]
    bi: int
    tail_id: str
    depth: int

    def __getitem__(self, key: str) -> ParaLocation | int:
        if key == self.tail_id:
            return self.bi + 1
        loc = self.parent[key]
        if isinstance(loc, int):
            return loc + 1 if loc > self.bi else loc
        if (
            isinstance(loc, (CellLocation, ShapeLocation))
            and loc.where == "body"
            and loc.bi > self.bi
        ):
            return replace(loc, bi=loc.bi + 1)
        return loc

    def __iter__(self) -> Iterator[str]:
        yield from self.parent
        yield self.tail_id

    def __len__(self) -> int:
        return len(self.parent) + 1


def warm_top_paragraph_index(doc: Document, block_id: str) -> int | None:
    """Return a top-level body paragraph index in O(1) if the loc cache is already warm."""
    locations = _loc_index_cache.get(doc)
    if locations is None:
        return None
    hit = locations.get(block_id)
    return hit if isinstance(hit, int) else None


def _warm_split_indexes(
    doc: Document,
) -> tuple[_ParaIndex, Mapping[str, ParaLocation | int]] | None:
    """Capture only indexes already available before the operation starts."""
    paragraphs = _para_index_cache.get(doc)
    locations = _loc_index_cache.get(doc)
    if paragraphs is None or locations is None:
        return None
    return paragraphs, locations


def _inherit_split_indexes(
    doc: Document,
    new_doc: Document,
    loc: ParaLocation,
    old: Paragraph,
    head: Paragraph,
    tail: Paragraph,
    warm: tuple[_ParaIndex, Mapping[str, ParaLocation | int]] | None,
) -> None:
    """Install a bounded overlay only when both first occurrences are proven."""
    if warm is None or not isinstance(loc, TopLocation):
        return
    idx, locations = warm
    depth = locations.depth if isinstance(locations, _SplitLocations) else 0
    if idx.split_depth >= _SPLIT_OVERLAY_LIMIT or depth >= _SPLIT_OVERLAY_LIMIT:
        return
    ordinal = idx.by_id.get(old.id)
    if (
        ordinal is None
        or old.id in idx.duplicate_ids
        or locations.get(old.id) != loc.bi
        or idx.by_id.get(tail.id) is not None
        or locations.get(tail.id) is not None
        or _paragraph_at_index(idx, ordinal) is not old
        or doc.blocks[loc.bi] is not old
        or head.id != old.id
    ):
        return
    inherited = _ParaIndex(
        paragraphs=None,
        by_id=_SplitOrdinals(idx.by_id, ordinal, tail.id),
        duplicate_ids=idx.duplicate_ids,
        parent=idx,
        override=head,
        override_index=ordinal,
        split_tail=tail,
        split_depth=idx.split_depth + 1,
        chain_depth=idx.chain_depth + 1,
    )
    _para_index_cache.set(new_doc, _compact_para_index_if_needed(inherited))
    _loc_index_cache.set(new_doc, _SplitLocations(locations, loc.bi, tail.id, depth + 1))


def _replace_bookmarks_with_indexes(
    doc: Document, bookmarks: dict[str, BookmarkRange]
) -> Document:
    """Replace only bookmarks and carry the unchanged text indexes."""
    new_doc = replace(doc, bookmarks=bookmarks)
    paragraphs = _para_index_cache.get(doc)
    if paragraphs is not None:
        _para_index_cache.set(new_doc, paragraphs)
    locations = _loc_index_cache.get(doc)
    if locations is not None:
        _loc_index_cache.set(new_doc, locations)
    key = _loc_key_cache.get(doc)
    if key is not None:
        _loc_key_cache.set(new_doc, key)
    return new_doc


def _loc_key(doc: Document) -> tuple[object, ...]:
    """Structural fingerprint of every locatable block, in walk order.

    ``ParaLocation`` values are pure indices and ids (never block objects), so two documents
    with the same key produce identical location indexes - which lets a keystroke's fresh
    Document identity (dataclasses.replace) reuse the prior build instead of re-walking the
    whole body (~50ms on huge docs). Inner ids are included wherever ``_build_loc_index``
    descends one level (table cells, shape text) because inserting a block there shifts
    ``pi``.
    """
    cached = _loc_key_cache.get(doc)
    if cached is not None:
        return cached

    def collect(blocks: Sequence[Block], out: list[object]) -> None:
        for b in blocks:
            if b.kind == "paragraph":
                out.append(b.id)
            elif b.kind == "table":
                rows = tuple(
                    tuple(
                        tuple(
                            cb.id if cb.kind == "paragraph" else (cb.kind, cb.id)
                            for cb in cell.blocks
                        )
                        for cell in row.cells
                    )
                    for row in b.rows
                )
                out.append((b.kind, b.id, rows))
            elif b.kind == "shape" and b.text is not None:
                out.append((b.kind, b.id, tuple(sp.id for sp in b.text.blocks)))
            else:
                out.append((b.kind, b.id))

    body: list[object] = []
    collect(doc.blocks, body)
    band_keys: list[object] = []
    for band in BAND_CONTAINERS:
        band_out: list[object] = []
        collect(_band_blocks(doc, band), band_out)
        band_keys.append(tuple(band_out))
    key = (
        tuple(body),
        tuple(band_keys),
        tuple(
            (note_id, tuple((p.kind, p.id) for p in notes))
            for note_id, notes in (doc.footnotes or {}).items()
        ),
        tuple(
            (note_id, tuple((p.kind, p.id) for p in notes))
            for note_id, notes in (doc.endnotes or {}).items()
        ),
    )
    _loc_key_cache.set(doc, key)
    return key


def _build_loc_index(doc: Document) -> dict[str, ParaLocation | int]:
    global _loc_index_store
    key = _loc_key(doc)
    store = _loc_index_store
    if store is not None and store[0] == key:
        return store[1]
    # Body paragraphs are >99.9% of the entries (905,643 of them on the
    # 64k-page fixture), so their location is stored as the plain block index
    # and wrapped in TopLocation at lookup: building a TopLocation per block was
    # 506ms against 192ms for the same dict of ints, and a structural edit pays
    # this walk once (the first locate after the ids shift).
    index: dict[str, ParaLocation | int] = {}

    def put(block_id: str, loc: ParaLocation) -> None:
        if block_id not in index:  # first occurrence wins for a duplicate id
            index[block_id] = loc

    for bi, b in enumerate(doc.blocks):
        if b.kind == "paragraph":
            index.setdefault(b.id, bi)
            continue
        if b.kind == "table":
            for ri, row in enumerate(b.rows):
                for ci, cell in enumerate(row.cells):
                    for pi, cb in enumerate(cell.blocks):
                        # One level deep: paragraphs of nested tables stay read-only.
                        if cb.kind == "paragraph":
                            put(
                                cb.id,
                                CellLocation(
                                    where="body", bi=bi, ri=ri, ci=ci, pi=pi
                                ),
                            )
        elif b.kind == "shape" and b.text is not None:
            # Text box body: its paragraphs are editable, addressed one level deep.
            for pi, sp in enumerate(b.text.blocks):
                put(sp.id, ShapeLocation(where="body", bi=bi, pi=pi))

    def walk(blocks: Sequence[Block], where: ContainerWhere) -> None:
        for bi, b in enumerate(blocks):
            if b.kind == "paragraph":
                put(b.id, BandLocation(band=cast(BandContainer, where), bi=bi))
            elif b.kind == "table":
                for ri, row in enumerate(b.rows):
                    for ci, cell in enumerate(row.cells):
                        for pi, cb in enumerate(cell.blocks):
                            if cb.kind == "paragraph":
                                put(cb.id, CellLocation(where=where, bi=bi, ri=ri, ci=ci, pi=pi))
            elif b.kind == "shape" and b.text is not None:
                for pi, sp in enumerate(b.text.blocks):
                    put(sp.id, ShapeLocation(where=where, bi=bi, pi=pi))

    for band in BAND_CONTAINERS:
        walk(_band_blocks(doc, band), band)
    for note_id, notes in (doc.footnotes or {}).items():
        for pi, p in enumerate(notes):
            if isinstance(p, Paragraph):
                put(p.id, FootnoteLocation(note_id=note_id, pi=pi))
    for note_id, notes in (doc.endnotes or {}).items():
        for pi, p in enumerate(notes):
            if isinstance(p, Paragraph):
                put(p.id, EndnoteLocation(note_id=note_id, pi=pi))
    _loc_index_store = (key, index)
    return index


def locate_paragraph(doc: Document, block_id: str) -> ParaLocation | None:
    index = _loc_index_cache.get(doc)
    if index is None:
        index = _build_loc_index(doc)
        _loc_index_cache.set(doc, index)
    loc = index.get(block_id)
    if isinstance(loc, int):
        # Body paragraph: the index stores the block index, not a location.
        return TopLocation(bi=loc)
    return loc


def paragraph_at(doc: Document, loc: ParaLocation) -> Paragraph:
    """The paragraph this location points at (inverse of locate_paragraph)."""
    if isinstance(loc, TopLocation):
        return cast(Paragraph, doc.blocks[loc.bi])
    if isinstance(loc, BandLocation):
        return cast(Paragraph, _band_blocks(doc, loc.band)[loc.bi])
    if isinstance(loc, FootnoteLocation):
        block = (doc.footnotes or {})[loc.note_id][loc.pi]
        if not isinstance(block, Paragraph):
            raise IndexError(f"location does not point at a paragraph: {loc!r}")
        return block
    if isinstance(loc, EndnoteLocation):
        block = (doc.endnotes or {})[loc.note_id][loc.pi]
        if not isinstance(block, Paragraph):
            raise IndexError(f"location does not point at a paragraph: {loc!r}")
        return block
    if isinstance(loc, ShapeLocation):
        shape = cast(ShapeBlock, container_list_of(doc, loc.where)[loc.bi])
        if shape.text is None:
            raise IndexError(f"location points at a shape without a text box: {loc!r}")
        return shape.text.blocks[loc.pi]
    table = cast(TableBlock, container_list_of(doc, loc.where)[loc.bi])
    return cast(Paragraph, table.rows[loc.ri].cells[loc.ci].blocks[loc.pi])


def replace_paragraph_at(doc: Document, loc: ParaLocation, p: Paragraph) -> Document:
    """A NEW Document with the paragraph at ``loc`` replaced by ``p``; the input
    is never mutated. Table/shape containers get their ``revision`` bumped."""
    old = paragraph_at(doc, loc)
    if isinstance(loc, FootnoteLocation):
        notes = dict(doc.footnotes or {})
        paras = list(notes[loc.note_id])
        paras[loc.pi] = p
        notes[loc.note_id] = tuple(paras)
        new_doc = replace(doc, footnotes=notes)
    elif isinstance(loc, EndnoteLocation):
        notes = dict(doc.endnotes or {})
        paras = list(notes[loc.note_id])
        paras[loc.pi] = p
        notes[loc.note_id] = tuple(paras)
        new_doc = replace(doc, endnotes=notes)
    elif isinstance(loc, BandLocation):
        blocks = list(_band_blocks(doc, loc.band))
        blocks[loc.bi] = p
        section = _section_with_band(doc.section, loc.band, tuple(blocks))
        new_doc = replace(doc, section=section)
    elif isinstance(loc, TopLocation):
        blocks = list(doc.blocks)
        blocks[loc.bi] = p
        new_doc = replace(doc, blocks=tuple(blocks))
    elif isinstance(loc, ShapeLocation):
        blocks = list(container_list_of(doc, loc.where))
        shape = cast(ShapeBlock, blocks[loc.bi])
        if shape.text is None:
            raise IndexError(f"location points at a shape without a text box: {loc!r}")
        text_blocks = list(shape.text.blocks)
        text_blocks[loc.pi] = p
        blocks[loc.bi] = replace(
            shape,
            text=replace(shape.text, blocks=tuple(text_blocks)),
            revision=shape.revision + 1,
        )
        new_doc = _with_container(doc, loc.where, tuple(blocks))
    else:
        # Cell: clone cell → row → table (revision +1), then the container.
        blocks = list(container_list_of(doc, loc.where))
        table = cast(TableBlock, blocks[loc.bi])
        rows = list(table.rows)
        cells = list(rows[loc.ri].cells)
        cell = cells[loc.ci]
        cell_blocks = list(cell.blocks)
        cell_blocks[loc.pi] = p
        cells[loc.ci] = replace(cell, blocks=tuple(cell_blocks))
        rows[loc.ri] = replace(rows[loc.ri], cells=tuple(cells))
        blocks[loc.bi] = replace(table, rows=tuple(rows), revision=table.revision + 1)
        new_doc = _with_container(doc, loc.where, tuple(blocks))
    _inherit_para_index(doc, new_doc, old, p)
    return new_doc


def is_in_cell(doc: Document, block_id: str) -> bool:
    """Is this paragraph inside a table cell (top/band/shape answers are False)?"""
    loc = locate_paragraph(doc, block_id)
    return loc is not None and loc.kind == "cell"


# ---------------------------------------------------------------------------
# Text access + style-at-position.


def text_of_runs(runs: Sequence[Run]) -> str:
    """Concatenated run text (UTF-16 offsets stay consistent under concat)."""
    return "".join(r.text for r in runs)


def text_of_block(doc: Document, block_id: str) -> str:
    """The paragraph's text, or "" for an unknown id."""
    b = block_by_id(doc, block_id)
    return "" if b is None else text_of_runs(b.runs)


def style_at_runs(runs: Sequence[Run], offset: int) -> CharStyle | None:
    """Style of the character BEFORE ``offset`` (OOXML: typing inherits what
    precedes the caret), falling back to the first run's style; None when empty."""
    cum = 0
    for r in runs:
        n = u16_len(r.text)
        end = cum + n
        # offset-1 falls inside this run -> its style precedes the caret
        if offset > cum and offset <= end and n > 0:
            return r.style
        cum = end
    return runs[0].style if runs else None


def style_of_char_at(runs: Sequence[Run], index: int) -> CharStyle | None:
    """Style of the character AT ``index`` (the run covering it), or None when
    out of range - distinct from style_at_runs (which answers for a caret)."""
    if index < 0:
        return None
    cum = 0
    for r in runs:
        n = u16_len(r.text)
        if index >= cum and index < cum + n:
            return r.style
        cum += n
    return None


# ---------------------------------------------------------------------------
# Caret stepping over Unicode segmentation (all offsets UTF-16 units).


def prev_grapheme(text: str, offset: int) -> int:
    """Start (UTF-16 offset) of the grapheme cluster before ``offset``; 0 at the top."""
    prev = 0
    for s in graphemes.segment(text):
        if s.index >= offset:
            break
        prev = s.index
    return prev


def next_grapheme(text: str, offset: int) -> int:
    """End (UTF-16 offset) of the first grapheme cluster ending after ``offset``."""
    for s in graphemes.segment(text):
        end = s.index + u16_len(s.segment)
        if end > offset:
            return end
    return u16_len(text)


def prev_word_start(text: str, offset: int) -> int:
    """Start of the last word-like segment starting before ``offset``; 0 if none."""
    prev = 0
    for s in words.segment(text):
        if s.index >= offset:
            break
        if s.is_word_like:
            prev = s.index
    return prev


def next_word_end(text: str, offset: int) -> int:
    """End of the first word-like segment ending after ``offset``; ``len`` if none."""
    for s in words.segment(text):
        end = s.index + u16_len(s.segment)
        if s.is_word_like and end > offset:
            return end
    return u16_len(text)
