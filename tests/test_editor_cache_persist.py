# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""When an edited document's caches are refreshed in the memory LRU.

An edit changes the fingerprint, and the completed-pass hook is the only code that stores the
page and engine entries - a keystroke-driven sync re-layout never reaches it. Without this
debounce, every reopened edited document paid the full cold layout again even though it had
just been laid out perfectly. The contract:
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import char_key, doc_of, place_caret, send

from solidwriting.layout import page_cache
from solidwriting.layout.page_cache import open_page_cache
from solidwriting.layout.page_store import page_fingerprint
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


def _type_one_char(editor: Any, qapp: Any) -> None:
    """A single real keystroke through the event filter, then one turn."""
    place_caret(editor, "p0", 0)
    send(editor, char_key("Z"))
    qapp.processEvents()


def _settle_debounce(editor: Any, qapp: Any) -> None:
    """Pump until the trailing timer has fired (or nothing is armed)."""
    for _ in range(50):
        qapp.processEvents()
        timer = editor._persist_timer
        if timer is None or not timer.isActive():
            break
    _join_cache_writers()


def test_an_edit_arms_one_debounced_repersist_per_burst(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A keystroke arms the timer and writes NOTHING while the burst runs."""
    monkeypatch.setattr(main_window, "CACHE_PERSIST_DEBOUNCE_MS", 60_000)
    editor = build(doc=doc_of("hello world"))
    assert list(page_cache.cache_directory().iterdir()) == []

    _type_one_char(editor, qapp)

    timer = editor._persist_timer
    assert timer is not None, "the edit must arm the debounced re-persist"
    assert timer.isActive(), "the write waits for the burst to settle"
    # The debounce window is still open: no file may exist yet.
    assert list(page_cache.cache_directory().iterdir()) == []
    # Teardown (below, in the fixture) flushes the pending write; the isolated
    # temp dir makes that harmless for every other test.


def test_the_debounced_repersist_writes_both_caches_for_the_edited_fingerprint(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After the burst, BOTH caches exist for the edited document - only there."""
    monkeypatch.setattr(main_window, "CACHE_PERSIST_DEBOUNCE_MS", 0)
    doc = doc_of("hello world")
    editor = build(doc=doc)
    env = editor._page_cache_environment()
    original_fp = page_fingerprint(doc, environment=env)

    _type_one_char(editor, qapp)
    _settle_debounce(editor, qapp)

    edited_fp = page_fingerprint(editor.runtime.doc, environment=env)
    assert edited_fp != original_fp, "the edit must change the fingerprint"

    directory = page_cache.cache_directory()
    assert list(directory.iterdir()) == []
    assert open_page_cache(editor.runtime.doc, environment=env) is not None
    assert page_cache.read_engine_cache(editor.runtime.doc, environment=env) is not None
    assert open_page_cache(doc, environment=env) is None, "stale store would mis-serve"
    assert page_cache.read_engine_cache(doc, environment=env) is None
    assert not (directory / f"{edited_fp}.swpg").exists()
    assert not (directory / f"{edited_fp}.swc").exists()
    # The environment must be a stable string for this editor: it is what both
    # the persist and any later lookup hash into the fingerprint.
    assert editor._page_cache_environment() == editor._cache_env


def test_destroy_flushes_a_pending_repersist(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closing the window starts a pending write instead of dropping it."""
    monkeypatch.setattr(main_window, "CACHE_PERSIST_DEBOUNCE_MS", 60_000)
    doc = doc_of("hello world")
    editor = build(doc=doc)
    env = editor._page_cache_environment()
    original_fp = page_fingerprint(doc, environment=env)

    _type_one_char(editor, qapp)
    timer = editor._persist_timer
    assert timer is not None and timer.isActive(), "still pending when closing"
    edited_fp = page_fingerprint(editor.runtime.doc, environment=env)

    started = time.perf_counter()
    editor.destroy()
    # The flush must not have waited for the writes - only started them.
    assert time.perf_counter() - started < 5.0, "destroy must not block on writers"
    _join_cache_writers()

    directory = page_cache.cache_directory()
    assert list(directory.iterdir()) == []
    assert open_page_cache(editor.runtime.doc, environment=env) is not None
    assert page_cache.read_engine_cache(editor.runtime.doc, environment=env) is not None
    assert open_page_cache(doc, environment=env) is None
    assert page_cache.read_engine_cache(doc, environment=env) is None
    assert not (directory / f"{edited_fp}.swpg").exists()
    assert not (directory / f"{edited_fp}.swc").exists()
    assert edited_fp != original_fp


def test_destroy_without_an_edit_writes_nothing(build: Any) -> None:
    """An untouched editor leaves the cache directory exactly as it found it."""
    editor = build(doc=doc_of("hello world"))
    assert list(page_cache.cache_directory().iterdir()) == []

    editor.destroy()
    _join_cache_writers()

    assert list(page_cache.cache_directory().iterdir()) == []


def test_the_engine_cache_write_reads_a_snapshot_not_the_live_engine(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A keystroke's prune racing the dump must not abort the write.

    The daemon would pickle straight off the live engine: a layout pass
    pruning the tier dicts mid-dump aborts the serialisation and the session
    ends with no engine cache at all (the next open pays the cold measure
    again). The writer must receive a UI-thread snapshot instead, so the
    simulated prune below changes nothing the file is built from.
    """
    editor = build(doc=doc_of("hello world"))
    qapp.processEvents()
    expected = {
        name: dict(getattr(editor.engine, name)) for name in page_cache.ENGINE_CACHE_TIERS
    }
    assert any(expected.values()), "mount's layout must have warmed the tiers"

    seen: dict[str, Any] = {}
    real = main_window.write_engine_cache

    def spy(*, doc: Any, environment: Any, engine: Any) -> Any:
        seen["engine"] = engine
        # A concurrent prune lands exactly between arming and pickling.
        for name in page_cache.ENGINE_CACHE_TIERS:
            getattr(editor.engine, name).clear()
        return real(doc=doc, environment=environment, engine=engine)

    monkeypatch.setattr(main_window, "write_engine_cache", spy)
    editor._persist_engine_cache()
    _join_cache_writers()

    snapshot = seen.get("engine")
    assert snapshot is not None, "the persist must have reached the writer"
    assert snapshot is not editor.engine, "the daemon must not see the live engine"
    tiers = page_cache.read_engine_cache(editor.runtime.doc, environment=editor._cache_env)
    assert tiers is not None, "the snapshot keeps the dump alive through the prune"
    assert tiers == expected, "the file holds exactly the pre-prune tiers"


def test_a_persist_never_runs_while_a_layout_pass_is_in_flight(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Partial prefix pages are never paired with the full model fingerprint.

    A document replace inside another burst's debounce window leaves a
    suspended progressive pass: ``editor.tree`` holds only that document's
    prefix, and writing it under the full model's fingerprint would leave a
    store the completeness check must reject on the next open. The pass's own
    completion hook writes the real pair, so skipping here loses nothing.
    """
    editor = build(doc=doc_of("hello world"))
    qapp.processEvents()
    state: dict[str, Any] = {"progress": None}
    # ``load_progress`` is a property on the engine, so the stand-in must be
    # one too: a plain function would read as an always-present bound method.
    monkeypatch.setattr(
        type(editor.engine),
        "load_progress",
        property(lambda self: state["progress"]),
    )

    # A suspended pass: even a fire-ready timer must store nothing.
    state["progress"] = (10, 100, 1)
    editor._run_cache_persist()
    _join_cache_writers()
    assert list(page_cache.cache_directory().iterdir()) == []
    assert (
        open_page_cache(editor.runtime.doc, environment=editor._cache_env) is None
    )
    assert (
        page_cache.read_engine_cache(editor.runtime.doc, environment=editor._cache_env)
        is None
    )

    # No pass in flight: the normal path stores the pair in memory.
    state["progress"] = None
    editor._run_cache_persist()
    _join_cache_writers()
    assert list(page_cache.cache_directory().iterdir()) == []
    assert (
        open_page_cache(editor.runtime.doc, environment=editor._cache_env) is not None
    )
    assert (
        page_cache.read_engine_cache(editor.runtime.doc, environment=editor._cache_env)
        is not None
    )
