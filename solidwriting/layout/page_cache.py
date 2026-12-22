# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bounded in-memory caches for completed pagination and engine measure tiers.

Nothing in this module writes cache files to disk or deserializes pickle
payloads. A completed pagination and its reusable engine caches live in
process-local LRUs keyed by the document's layout fingerprint and the
host/font environment, so same-process remounts reuse them safely while the
cache cannot outlive the process or accumulate unbounded files or memory.
"""

from __future__ import annotations

import tempfile
import threading
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from solidwriting.layout.page_store import (
    PageStore,
    cached_page_fingerprint,
    clear_page_store_cache,
    evict_page_store,
    page_fingerprint,
    write_page_store,
)
from solidwriting.model.document import (
    CustomBlock,
    Document,
    Paragraph,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    TableBlock,
)

if TYPE_CHECKING:
    from solidwriting.layout.layout_tree import Page

__all__ = [
    "ENGINE_CACHE_MAX_ENTRIES",
    "ENGINE_CACHE_TIERS",
    "cache_directory",
    "cache_path",
    "clear_memory_caches",
    "engine_cache_path",
    "install_engine_cache",
    "measure_environment",
    "open_page_cache",
    "read_engine_cache",
    "release_document_caches",
    "write_engine_cache",
    "write_page_cache",
]

#: Virtual namespace for the process-local caches. No directory is created or
#: read; retaining the temp-dir path gives tests and hosts a stable key scope
#: that can be monkeypatched without touching user data locations.
_CACHE_DIRNAME = "solidwriting-pages"


_SECTION_STORY_ATTRS = (
    "header",
    "footer",
    "header_first",
    "header_even",
    "footer_first",
    "footer_even",
)


def _blocks_have_custom_blocks(blocks: object) -> bool:
    """Whether a block sequence contains an extensible block anywhere within it."""
    if not isinstance(blocks, (tuple, list)):
        return False
    return any(_block_has_custom_block(block) for block in blocks)


def _block_has_custom_block(block: object) -> bool:
    """Check known nested block containers without inspecting arbitrary payloads."""
    if isinstance(block, CustomBlock):
        return True
    if isinstance(block, TableBlock):
        return any(
            _blocks_have_custom_blocks(cell.blocks)
            for row in block.rows
            for cell in row.cells
        )
    if isinstance(block, Paragraph):
        section_break = block.style.section_break
        return (
            section_break is not None
            and _section_stories_have_custom_blocks(section_break.props)
        )
    if isinstance(block, ShapeBlock):
        if block.text is not None and _blocks_have_custom_blocks(block.text.blocks):
            return True
        return block.group is not None and any(
            _block_has_custom_block(child.shape) for child in block.group.children
        )
    return False


def _section_stories_have_custom_blocks(
    section: SectionPatch | SectionProps,
) -> bool:
    """Check all header/footer variants carried by a section or section patch."""
    return any(
        _blocks_have_custom_blocks(getattr(section, attr))
        for attr in _SECTION_STORY_ATTRS
    )


def _document_has_custom_blocks(doc: Document) -> bool:
    """Custom measure handlers have no stable cache identity."""
    if (
        _blocks_have_custom_blocks(doc.blocks)
        or _section_stories_have_custom_blocks(doc.section)
    ):
        return True
    # The current NoteBlock alias is narrower than Block, but checking note
    # records too keeps the policy safe if their model type is widened later.
    for notes in (doc.footnotes, doc.endnotes):
        if notes is not None and any(
            _blocks_have_custom_blocks(note_blocks) for note_blocks in notes.values()
        ):
            return True
    return False


def measure_environment(
    context_name: str,
    *,
    qt_version: str = "",
    device_pixel_ratio: float = 1.0,
    faces: str = "",
) -> str:
    """Identity of everything that can move a line break between sessions.

    ``context_name`` is the dotted class name of the installed measure context
    (the font-backed host context and the deterministic shim break paragraphs
    differently, so a store written under one must miss under the other). Qt
    version, device pixel ratio and the loaded face set are appended because
    each can change advances without changing a single byte of the document.
    """
    parts = [f"context={context_name}", f"qt={qt_version}", f"dpr={device_pixel_ratio:g}"]
    if faces:
        parts.append(f"faces={faces}")
    return "|".join(parts)


def cache_directory() -> Path:
    """Virtual key namespace for the process-local pagination cache.

    The directory is never created or accessed; the path-shaped key lets hosts
    and tests isolate cache namespaces the same way they did for the former
    disk cache.
    """
    return Path(tempfile.gettempdir()) / _CACHE_DIRNAME


def _location(doc: Document, *, environment: str) -> tuple[str, Path]:
    """Fingerprint and cache key, computed once (the hash walks every block)."""
    fingerprint = page_fingerprint(doc, environment=environment)
    return fingerprint, cache_directory() / f"{fingerprint}.swpg"


def cache_path(doc: Document, *, environment: str) -> Path:
    """The in-memory cache key a pagination for ``doc`` would occupy.

    This is a key, not a file: nothing is written to disk. The fingerprint is
    the name, so a hit is a key match and a changed document/section/font
    environment resolves to a different entry instead of invalidating an
    unrelated one.
    """
    return _location(doc, environment=environment)[1]


def open_page_cache(doc: Document, *, environment: str) -> PageStore | None:
    """Open this document's cached pagination, or ``None`` on any miss.

    A miss is the normal cold path: the caller lays out from scratch. It is
    never an error condition and never raises.
    """
    if _document_has_custom_blocks(doc):
        return None
    try:
        fingerprint, path = _location(doc, environment=environment)
        return PageStore.open(path, fingerprint)
    except (OSError, ValueError):
        return None


def write_page_cache(
    doc: Document,
    *,
    environment: str,
    pages: tuple[Page, ...],
) -> Path | None:
    """Store a finished pagination in the bounded in-memory LRU, best-effort.

    Returns the cache key, or ``None`` when the entry was refused (empty
    pagination, custom blocks, oversized layout or an unavailable cache
    namespace). No file is written, so a failed cache never interrupts layout.
    """
    if not pages:
        return None
    if _document_has_custom_blocks(doc):
        return None
    try:
        fingerprint, path = _location(doc, environment=environment)
        stored = write_page_store(path, fingerprint, pages)
    except (OSError, ValueError, TypeError):
        return None
    return path if stored else None


# --- in-memory engine caches ------------------------------------------------
# Restoring these three tiers is what removes the first-keystroke freeze.
# Measured on a 707-page schema document (cold layout 33.5s):
# - line/table/band caches only: restore 2.7s + layout 1.6s = 4.4s,
# byte-identical to the cold result;
# - prepared segments only (23.4MB): restore 5.6s + layout 11.2s - the
# biggest entry buys the least, so it is deliberately NOT kept;
# - all four tiers: restore 8.1s + layout 2.0s - slower overall.
#: Engine cache tiers carried between same-process mounts (document order is
#: irrelevant; see the block comment above for why prepared segments are excluded).
ENGINE_CACHE_TIERS: tuple[str, ...] = (
    "_lines_cache",
    "_table_cache",
    "_band_layout_cache",
)

#: Process-local engine-tier LRU bound. Each entry is a small snapshot of the
#: three tier mappings, not a page tree.
ENGINE_CACHE_MAX_ENTRIES: Final[int] = 4
#: Aggregate entry bound across every engine-cache entry. A handful of large
#: documents would otherwise be able to pin millions of cached line records
#: across replacements even though the LRU holds only four documents.
ENGINE_CACHE_MAX_TOTAL_ENTRIES: Final[int] = 65_536


@dataclass(frozen=True, slots=True)
class _EngineCacheEntry:
    fingerprint: str
    tiers: dict[str, Any]


_ENGINE_CACHE_LRU: OrderedDict[str, _EngineCacheEntry] = OrderedDict()
_ENGINE_CACHE_LOCK = threading.RLock()


def clear_memory_caches() -> None:
    """Drop every process-local page and engine cache entry."""
    with _ENGINE_CACHE_LOCK:
        _ENGINE_CACHE_LRU.clear()
    clear_page_store_cache()


def release_document_caches(
    doc: Document, *, environment: str
) -> bool:
    """Evict the page-store and engine-cache entries of ``doc``, if known.

    Explicit document replacement drops the outgoing document's cached pages
    and measured line tiers instead of waiting for LRU pressure; a miss (no
    memoized fingerprint) is a no-op and never re-hashes the model.
    """
    fingerprint = cached_page_fingerprint(doc, environment=environment)
    if fingerprint is None:
        return False
    directory = cache_directory()
    released = evict_page_store(directory / f"{fingerprint}.swpg")
    key = str(directory / f"{fingerprint}.swc")
    with _ENGINE_CACHE_LOCK:
        if _ENGINE_CACHE_LRU.pop(key, None) is not None:
            released = True
    return released


def _engine_cache_file(doc: Document, *, environment: str) -> tuple[str, Path]:
    """Fingerprint and cache key - the same identity as the page store."""
    fingerprint = page_fingerprint(doc, environment=environment)
    return fingerprint, cache_directory() / f"{fingerprint}.swc"


def engine_cache_path(doc: Document, *, environment: str) -> Path:
    """The in-memory cache key this document's engine caches would occupy."""
    return _engine_cache_file(doc, environment=environment)[1]


def _snapshot_tiers(tiers: Mapping[str, Any]) -> dict[str, Any]:
    """Copy tier mappings so cache storage and callers cannot alias mutations."""
    snapshot: dict[str, Any] = {}
    for name in ENGINE_CACHE_TIERS:
        value = tiers.get(name)
        snapshot[name] = dict(value) if isinstance(value, dict) else value
    return snapshot


def _tier_entry_count(tiers: Mapping[str, Any]) -> int:
    """Number of cached records across the engine tiers of one entry."""
    total = 0
    for name in ENGINE_CACHE_TIERS:
        value = tiers.get(name)
        if isinstance(value, Mapping):
            total += len(value)
    return total


def write_engine_cache(
    doc: Document,
    *,
    environment: str,
    engine: object,
) -> Path | None:
    """Snapshot the engine's reusable line caches into the in-memory LRU.

    ``engine`` may be the live engine OR a snapshot object exposing the tier
    names (what the editor passes) - the caller-side snapshot keeps the copy
    from racing a concurrent prune of the live dicts. Entries are bounded and
    never serialized to disk; any failure is a MISS on the next lookup.
    """
    if _document_has_custom_blocks(doc):
        return None
    try:
        fingerprint, path = _engine_cache_file(doc, environment=environment)
        raw = {name: getattr(engine, name) for name in ENGINE_CACHE_TIERS}
        if not any(raw.values()):
            # Nothing was ever measured (a never-laid-out engine): an empty
            # entry would buy the next mount nothing, so it is simply not stored.
            return None
        tiers = _snapshot_tiers(raw)
        max_entries = int(ENGINE_CACHE_MAX_ENTRIES)
        max_total = int(ENGINE_CACHE_MAX_TOTAL_ENTRIES)
        entry_count = _tier_entry_count(tiers)
        if max_entries <= 0 or max_total <= 0 or entry_count > max_total:
            return None
        key = str(path)
        with _ENGINE_CACHE_LOCK:
            _ENGINE_CACHE_LRU.pop(key, None)
            _ENGINE_CACHE_LRU[key] = _EngineCacheEntry(fingerprint, tiers)
            while len(_ENGINE_CACHE_LRU) > max_entries or (
                len(_ENGINE_CACHE_LRU) > 1
                and sum(
                    _tier_entry_count(entry.tiers)
                    for entry in _ENGINE_CACHE_LRU.values()
                )
                > max_total
            ):
                _ENGINE_CACHE_LRU.popitem(last=False)
    except Exception:  # a cache that cannot be stored is one that always misses
        return None
    return path


def read_engine_cache(doc: Document, *, environment: str) -> dict[str, Any] | None:
    """Return a copy of this document's cached engine tiers, or ``None``.

    Lookup validates the environment-derived fingerprint and returns fresh
    mappings so a caller mutating its engine cannot poison the LRU. Safe to
    call from a worker thread: it touches neither the engine nor Qt.
    """
    if _document_has_custom_blocks(doc):
        return None
    try:
        fingerprint, path = _engine_cache_file(doc, environment=environment)
        key = str(path)
        with _ENGINE_CACHE_LOCK:
            entry = _ENGINE_CACHE_LRU.get(key)
            if entry is None or entry.fingerprint != fingerprint:
                return None
            _ENGINE_CACHE_LRU.move_to_end(key)
            tiers = entry.tiers
        if set(tiers) != set(ENGINE_CACHE_TIERS):
            return None
        return _snapshot_tiers(tiers)
    except Exception:  # an unavailable entry is a miss, never an error
        return None


def install_engine_cache(engine: object, tiers: Mapping[str, Any]) -> None:
    """Adopt earlier-read tiers into ``engine``.

    A dict lookup goes through the engine attribute on every hit, so swapping
    the whole mapping is enough. The caller guarantees no layout pass is in
    flight (the engine is single-pass), which makes this an atomic hand-over
    as far as the engine itself is concerned.
    """
    for name in ENGINE_CACHE_TIERS:
        value = tiers.get(name)
        if value is not None:
            setattr(engine, name, value)
