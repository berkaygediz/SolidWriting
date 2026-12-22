# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bounded in-memory page store: random access to laid-out pages by fingerprint.

Page breaks are flow-dependent - page N's geometry depends on every page before it, so a
window cannot be sliced out of the document without re-flowing the prefix. This store keeps
completed page records in a process-local LRU so same-process remounts and windowed mounts can
reuse them without touching the filesystem or deserializing untrusted pickle payloads.
"""

from __future__ import annotations

import hashlib
import os
import pickle
import threading
import weakref
from collections import OrderedDict
from dataclasses import dataclass
from typing import Final

from solidwriting.layout.layout_tree import Page
from solidwriting.model.document import Document, PageMargins
from solidwriting.model.sections import resolve_sections
from solidwriting.model.versioned_dict import mutation_epoch

__all__ = [
    "PAGE_STORE_MAX_ENTRIES",
    "PAGE_STORE_MAX_PAGES",
    "PageStore",
    "cached_page_fingerprint",
    "clear_page_store_cache",
    "evict_page_store",
    "page_fingerprint",
    "write_page_store",
]

#: Process-local bounds for the page-record LRU. Entries are full page tuples,
#: so both an entry cap and a page cap are enforced; oversized layouts are not
#: cached in memory rather than pinning unbounded memory.
PAGE_STORE_MAX_ENTRIES: Final[int] = 8
PAGE_STORE_MAX_PAGES: Final[int] = 4096

# Bump this when pagination semantics change without a serialized-model or
# measure-environment change. It is part of the fingerprint digest and its
# memo key, so old cache identities cannot survive a layout-algorithm change
# as a false hit.
_LAYOUT_SEMANTICS_VERSION = 1


#: Last fingerprints by document identity, environment, and layout semantics.
#: Model dictionaries advance a process-wide epoch when mutated; a memo entry
#: is reusable only at the epoch at which it was computed. Weak references do
#: not extend lifetimes.
_FINGERPRINT_MEMO: dict[
    tuple[int, str, int], tuple[weakref.ref[Document], int, str]
] = {}
_FINGERPRINT_MEMO_MAX = 32


def page_fingerprint(doc: Document, *, environment: str) -> str:
    """Hex digest of everything that decides where the pages break.

    ``environment`` is REQUIRED because it carries state that silently changes pagination and
    is not visible in the document: which measure context is seated (the font-backed context
    reproduces a word processor's ceil-ed integer-pixel advances and the Qt fallback metrics
    disagree with it - the same document paginates differently), the Qt build, the device
    pixel ratio, and the loaded font faces. Callers must build it from their real host state;
    a cache entry written under one context MUST miss under another, so an empty or stale
    """
    key = (id(doc), environment, _LAYOUT_SEMANTICS_VERSION)
    epoch = mutation_epoch()
    entry = _FINGERPRINT_MEMO.get(key)
    if entry is not None and entry[0]() is doc and entry[1] == epoch:
        return entry[2]
    digest = hashlib.sha256()
    digest.update(b"\x00layout-semantics\x00")
    digest.update(str(_LAYOUT_SEMANTICS_VERSION).encode("ascii"))
    digest.update(environment.encode("utf-8"))
    digest.update(b"\x00sections\x00")
    for resolved in resolve_sections(doc):
        # ``SectionProps`` is frozen, so repr is deterministic and gains a
        # field only by widening the fingerprint (a miss, never a wrong hit).
        digest.update(repr(resolved.props).encode("utf-8"))
        digest.update(b"\x00")
    digest.update(b"\x00blocks\x00")
    for block in doc.blocks:
        digest.update(block.id.encode("utf-8"))
        digest.update(b":")
        digest.update(str(block.revision).encode("ascii"))
        digest.update(b"\n")
    digest.update(b"\x00content\x00")
    # Hash the model's serialized byte stream through a sink instead of
    # materializing it first. Materializing the stream allocated a second copy
    # of the whole document (423 MB of XML at the user's 64k-page scale, plus
    # every object it references); the pickler's byte stream is deterministic,
    # so hashing it incrementally gives the same identity without the spike.
    # This is a one-way content walk: no pickled cache payload is ever written
    # or loaded.
    pickle.Pickler(_HashSink(digest), protocol=pickle.HIGHEST_PROTOCOL).dump(doc)
    value = digest.hexdigest()
    if len(_FINGERPRINT_MEMO) >= _FINGERPRINT_MEMO_MAX:
        _FINGERPRINT_MEMO.clear()
    final_epoch = mutation_epoch()
    if final_epoch == epoch:
        _FINGERPRINT_MEMO[key] = (weakref.ref(doc), final_epoch, value)
    else:
        _FINGERPRINT_MEMO.pop(key, None)
    return value


def cached_page_fingerprint(doc: Document, *, environment: str) -> str | None:
    """Return the memoized fingerprint of ``doc`` without re-hashing it.

    Used by explicit document-release paths: the memo is populated whenever a
    document was fingerprinted for a cache write/read, so releasing its cache
    entry costs O(1) and never re-serializes a large outgoing document. A miss
    simply means no cache identity is known for this object.
    """
    key = (id(doc), environment, _LAYOUT_SEMANTICS_VERSION)
    entry = _FINGERPRINT_MEMO.get(key)
    if entry is not None and entry[0]() is doc and entry[1] == mutation_epoch():
        return entry[2]
    return None


class _HashSink:
    """A write-only file object that feeds bytes straight into a hash."""

    __slots__ = ("_digest",)

    def __init__(self, digest: object) -> None:
        self._digest = digest

    def write(self, data: bytes) -> int:
        self._digest.update(data)  # type: ignore[attr-defined]
        return len(data)


@dataclass(frozen=True, slots=True)
class _StoredPages:
    fingerprint: str
    pages: tuple[Page, ...]


_PAGE_STORE_LRU: OrderedDict[str, _StoredPages] = OrderedDict()
_PAGE_STORE_TOTAL_PAGES = 0
_PAGE_STORE_LOCK = threading.RLock()


def clear_page_store_cache() -> None:
    """Drop every process-local page-store entry (tests and explicit resets)."""
    global _PAGE_STORE_TOTAL_PAGES
    with _PAGE_STORE_LOCK:
        _PAGE_STORE_LRU.clear()
        _PAGE_STORE_TOTAL_PAGES = 0


def evict_page_store(path: str | os.PathLike[str]) -> bool:
    """Drop one page-store entry if present; returns whether it was removed."""
    global _PAGE_STORE_TOTAL_PAGES
    key = os.fspath(path)
    with _PAGE_STORE_LOCK:
        previous = _PAGE_STORE_LRU.pop(key, None)
        if previous is None:
            return False
        _PAGE_STORE_TOTAL_PAGES -= len(previous.pages)
    return True


def write_page_store(
    path: str | os.PathLike[str], fingerprint: str, pages: tuple[Page, ...]
) -> bool:
    """Cache ``pages`` in memory under the path-shaped key and fingerprint.

    Returns whether the entry was stored. No file is written; the returned
    path from :func:`solidwriting.layout.page_cache.write_page_cache` is only a
    cache key. Bounded LRU eviction drops the least-recently-used entries.
    """
    global _PAGE_STORE_TOTAL_PAGES
    key = os.fspath(path)
    page_tuple = tuple(pages)
    max_entries = int(PAGE_STORE_MAX_ENTRIES)
    max_pages = int(PAGE_STORE_MAX_PAGES)
    if max_entries <= 0 or max_pages <= 0 or len(page_tuple) > max_pages:
        return False
    with _PAGE_STORE_LOCK:
        previous = _PAGE_STORE_LRU.pop(key, None)
        if previous is not None:
            _PAGE_STORE_TOTAL_PAGES -= len(previous.pages)
        _PAGE_STORE_LRU[key] = _StoredPages(fingerprint, page_tuple)
        _PAGE_STORE_TOTAL_PAGES += len(page_tuple)
        while (
            len(_PAGE_STORE_LRU) > max_entries
            or _PAGE_STORE_TOTAL_PAGES > max_pages
        ) and len(_PAGE_STORE_LRU) > 1:
            _, evicted = _PAGE_STORE_LRU.popitem(last=False)
            _PAGE_STORE_TOTAL_PAGES -= len(evicted.pages)
    return True


class PageStore:
    """Random access to cached pages; ``None`` from :meth:`open` means MISS."""

    __slots__ = ("_fingerprint", "_count", "_pages", "_cum_y")

    def __init__(self, pages: tuple[Page, ...], fingerprint: str) -> None:
        self._fingerprint = fingerprint
        self._count = len(pages)
        self._pages: tuple[Page, ...] | None = pages
        cumulative = [0.0]
        total = 0.0
        for page in pages:
            total += page.height_px
            cumulative.append(total)
        self._cum_y = tuple(cumulative)

    @classmethod
    def open(cls, path: str | os.PathLike[str], fingerprint: str) -> PageStore | None:
        """Look up ``path``'s cache entry if it matches ``fingerprint``.

        A miss covers a wrong fingerprint, an evicted entry and an unwritten
        key - callers fall back to re-flowing rather than painting geometry
        that may be wrong.
        """
        key = os.fspath(path)
        with _PAGE_STORE_LOCK:
            record = _PAGE_STORE_LRU.get(key)
            if record is None or record.fingerprint != fingerprint:
                return None
            _PAGE_STORE_LRU.move_to_end(key)
            pages = record.pages
        return cls(pages, fingerprint)

    # --- properties --------------------------------------------------------
    @property
    def count(self) -> int:
        """Number of stored pages."""
        return self._count

    @property
    def fingerprint(self) -> str:
        return self._fingerprint

    def cum_y(self, index: int) -> float:
        """Height of every page before ``index`` (no inter-page gap)."""
        return self._cum_y[index]

    def height_px(self, index: int) -> float:
        pages = self._pages
        if pages is None or not 0 <= index < self._count:
            return 0.0
        return pages[index].height_px

    def placeholder_page(self, index: int) -> Page | None:
        """Return an empty page with the stored page's exact indexed geometry.

        Content and paint-only details remain in the stored page and are
        materialized by :meth:`page` when the page enters the visible window.
        """
        pages = self._pages
        if pages is None or not 0 <= index < self._count:
            return None
        page = pages[index]
        return Page(
            index=index,
            number=page.number,
            blocks=(),
            width_px=page.width_px,
            height_px=page.height_px,
            margin_px=PageMargins(
                top=page.margin_px.top,
                right=page.margin_px.right,
                bottom=page.margin_px.bottom,
                left=page.margin_px.left,
            ),
            content_top_px=page.content_top_px,
            content_bottom_px=page.content_bottom_px,
        )

    def page_top(self, index: int, gap: float = 0.0) -> float:
        """Scene ``y`` of page ``index``, matching the paint layer's rule."""
        return gap * (index + 1) + self.cum_y(index)

    # --- reads -------------------------------------------------------------
    def page(self, index: int) -> Page | None:
        """Return cached page ``index``; ``None`` when closed or out of range."""
        pages = self._pages
        if pages is None or not 0 <= index < self._count:
            return None
        return pages[index]

    def read_range(self, lo: int, hi: int) -> tuple[Page | None, ...]:
        """Pages ``[lo, hi)`` (a jump window); ``None`` entries are misses."""
        lo = max(0, lo)
        hi = min(hi, self._count)
        return tuple(self.page(i) for i in range(lo, hi))

    def close(self) -> None:
        self._pages = None

    def __enter__(self) -> PageStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
