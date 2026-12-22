# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Windowed cache mounts: read a window up front, fill the rest on demand.

A cache-hit mount would unpickle EVERY stored page before the window could open (measured on
the 707-page schema document: 2762ms of the 4305ms hit remount). The windowed mount reads only
the first ``PAGE_CACHE_MOUNT_WINDOW`` pages and lays the rest out as placeholders carrying the
store's exact geometry; scrolling materializes them through the page provider (~1ms per page).
The contracts pinned here:
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import char_key, doc_of, place_caret, send

from solidwriting.layout.page_store import PageStore
from solidwriting.model.document import PageMargins, SectionBreak, SectionPatch
from solidwriting.model.position import DocPosition
from solidwriting.ui import main_window

#: The daemon writers spawned by ``_persist_page_cache``/``_persist_engine_cache``.
_WRITERS = frozenset({"page-store-write", "engine-cache-write"})


def _join_cache_writers(timeout: float = 60.0) -> None:
    """Wait until no cache writer thread is alive (they are daemon threads)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        alive = [t for t in threading.enumerate() if t.name in _WRITERS and t.is_alive()]
        if not alive:
            return
        for worker in alive:
            worker.join(timeout=1.0)
    raise AssertionError("cache writer threads did not finish in time")


def _pump_until(qapp: Any, predicate: Any, limit: int = 100_000) -> bool:
    for _ in range(limit):
        qapp.processEvents()
        if predicate():
            return True
    return False


def _persist_by_opening_once(build: Any, qapp: Any, doc: Any) -> None:
    """Cold-open ``doc`` to completion so its page entry lands in memory."""
    first = build(doc=doc)
    assert _pump_until(qapp, lambda: first._layout_complete), "cold pass must finish"
    _join_cache_writers()
    first.destroy()


def test_a_hit_mount_reads_a_window_and_fills_the_rest_on_demand(
    build: Any,
    qapp: Any,
) -> None:
    """The windowed shape, on-demand fills, block jumps, and the warm end."""
    doc = doc_of(*(["hello world"] * 900))
    _persist_by_opening_once(build, qapp, doc)

    editor = build(doc=doc)
    assert editor._cache_tree_installed, "the persisted store must HIT"
    assert editor._page_store is not None, "the windowed mount keeps its store open"
    pages = editor.tree.pages
    total = len(pages)
    assert total > main_window.PAGE_CACHE_MOUNT_WINDOW + 2, "the tail must be deferred"
    assert pages[0].blocks, "the window pages are real"
    assert pages[-1].blocks == (), "the tail page is a placeholder"
    # The exact scene the window tree lays out - computed, not sampled: the
    # warm pass may already have published its first partial (a 16ms timer
    # racing the fixture's pumps), and the contract is that fills and the
    # warm completion never move a pixel against the WINDOW tree's geometry.
    window_height = sum(p.height_px for p in pages) + editor.view.layer.gap * (
        total + 1
    )

    # A scroll into the tail mounts the page through the provider chain
    # (layer._mount -> host.materialize_page -> page_provider -> store).
    # Signals stay connected: the view scrolls its viewport from the same
    # valueChanged the test drives.
    editor.view.verticalScrollBar().setValue(editor.view.verticalScrollBar().maximum())
    editor.view.layer.refresh_mounts()
    assert editor.view.layer._filled, "the mounted tail page must be adopted"
    assert pages[-1].blocks == (), "the TREE keeps the placeholder until replaced"
    assert editor.tree.pages[-1].blocks, "the editor tree carries the filled page"

    # Direct fill: idempotent, adopted into the tree exactly once.
    mid = total - 3
    filled = editor._materialize_page(mid)
    assert filled is not None and filled.blocks
    assert editor.tree.pages[mid] is filled
    assert editor._materialize_page(mid) is filled, "a filled page is not re-read"

    # A jump to a block on a page NOBODY filled yet materializes it lazily.
    far = editor._page_store.page(total - 5)
    assert far is not None and far.blocks
    target = far.blocks[0].block_id
    caret = editor._caret_of(DocPosition(block_id=target, offset=0))
    assert caret is not None, "the caret must resolve on a lazily filled page"
    assert editor.tree.pages[total - 5].blocks, "that page is now filled in the tree"

    # Fills never move geometry: placeholder heights came from the store index,
    # so the final all-real extent is pixel-identical to the window tree's.
    # Sampled from the VIEW's scene rect - the scrollbar-driving property
    # set_scene_rect maintains - not the scene's own rect, which lazily
    # reflects only the currently-mounted page items.
    assert _pump_until(qapp, lambda: editor._layout_complete), "warm pass must finish"
    assert editor.view.sceneRect().height() == window_height
    assert editor._page_store is None, "the installed final tree releases the store"
    assert editor.view.layer._filled == {}, "adopted fills are dropped at install"
    assert all(page.blocks for page in editor.tree.pages), "the final tree is all-real"


def test_windowed_cache_placeholders_preserve_per_page_geometry_and_numbers(
    build: Any,
    qapp: Any,
) -> None:
    """A cache window must keep the real paper and numbering across sections."""
    doc = doc_of(*(["hello world"] * 900))
    boundary_index = 700
    boundary = doc.blocks[boundary_index]
    boundary = replace(
        boundary,
        style=replace(
            boundary.style,
            section_break=SectionBreak(
                type="nextPage",
                props=SectionPatch(
                    page_width_px=740,
                    page_height_px=520,
                    margin_px=PageMargins(top=32, right=40, bottom=48, left=64),
                ),
            ),
        ),
    )
    doc = replace(
        doc,
        blocks=(*doc.blocks[:boundary_index], boundary, *doc.blocks[boundary_index + 1 :]),
        section=replace(
            doc.section,
            page_width_px=610,
            page_height_px=520,
            margin_px=PageMargins(top=44, right=36, bottom=52, left=42),
            page_number_start=7,
        ),
    )

    cold = build(doc=doc)
    assert _pump_until(qapp, lambda: cold._layout_complete), "cold pass must finish"
    expected_pages = cold.tree.pages
    expected_boxes = tuple(cold.view.layer._geometry)
    assert len(expected_pages) > main_window.PAGE_CACHE_MOUNT_WINDOW + 2
    _join_cache_writers()
    cold.destroy()

    cached = build(doc=doc)
    assert cached._cache_tree_installed, "the persisted page store must HIT"
    assert cached._page_store is not None
    pages = cached.tree.pages
    assert len(pages) == len(expected_pages)

    for index in range(main_window.PAGE_CACHE_MOUNT_WINDOW, len(pages)):
        placeholder = pages[index]
        expected = expected_pages[index]
        assert placeholder.blocks == (), "the tail remains windowed"
        assert (
            placeholder.number,
            placeholder.width_px,
            placeholder.height_px,
            placeholder.margin_px,
            placeholder.content_top_px,
            placeholder.content_bottom_px,
        ) == (
            expected.number,
            expected.width_px,
            expected.height_px,
            expected.margin_px,
            expected.content_top_px,
            expected.content_bottom_px,
        )
        geometry = cached.view.layer._geometry[index]
        assert geometry[1:] == expected_boxes[index][1:]
        container_width, _ = cached.view.layer._host.container_client_size()
        left_of_page = container_width / cached.view.layer._zoom
        expected_left = (
            0.0
            if placeholder.width_px > left_of_page
            else (left_of_page - placeholder.width_px) / 2
        )
        assert geometry[0] == pytest.approx(expected_left)

    target = next(
        index
        for index in range(main_window.PAGE_CACHE_MOUNT_WINDOW, len(pages))
        if expected_pages[index].width_px != doc.section.page_width_px
        or expected_pages[index].number != index + 1
    )
    filled = cached._materialize_page(target)
    assert filled == expected_pages[target]
    assert cached.view.layer._geometry[target][1:] == expected_boxes[target][1:]


def test_a_store_whose_last_page_is_unreadable_is_rejected_at_mount(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The truncation sentinel: a hole at the far end refuses the whole store."""
    doc = doc_of(*(["hello world"] * 600))
    _persist_by_opening_once(build, qapp, doc)

    original = PageStore.page

    def _hole_at_the_end(self: PageStore, index: int) -> Any:
        if index == self.count - 1:
            return None
        return original(self, index)

    monkeypatch.setattr(PageStore, "page", _hole_at_the_end)
    editor = build(doc=doc)
    assert not editor._cache_tree_installed, "a truncated store must MISS"
    assert editor._page_store is None, "no store stays open behind a MISS"
    assert not editor._layout_complete, "a MISS falls back to the progressive path"
    assert editor.tree.pages[0].blocks, "the prefix is laid out, not stored"
    assert _pump_until(qapp, lambda: editor._layout_complete), "prefix must complete"


def test_an_edit_during_a_hit_mount_closes_the_store(
    build: Any,
    qapp: Any,
) -> None:
    """An edit makes the tree stop describing the stored document: fills end."""
    doc = doc_of(*(["hello world"] * 600))
    _persist_by_opening_once(build, qapp, doc)

    editor = build(doc=doc)
    assert editor._cache_tree_installed and editor._page_store is not None

    place_caret(editor, "p0", 0)
    send(editor, char_key("Z"))
    qapp.processEvents()
    assert editor._page_store is None, "the edit path releases the store"
    # An edit during a warm cache-hit mount re-flows in the background
    # (the windowed tree stays on screen) instead of a full sync layout
    # that froze the window for 1-4 seconds on the 707-page document.
    assert editor._async_reflow is True, "the edit started a background re-flow"
    assert editor._layout_complete is False, "no full sync layout ran inline"
    assert _pump_until(
        qapp, lambda: editor._layout_complete and not editor._async_reflow
    ), "the background re-flow must finish"
    assert all(page.blocks for page in editor.tree.pages)
