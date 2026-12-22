# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Engine-cache reads must not leak across document replacements."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import char_key, doc_of, place_caret, send

from solidwriting.ui import main_window


def test_cache_reader_never_crosses_document_replacement(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = doc_of("OLD ORIGINAL")
    new = doc_of("NEW TEXT")
    editor = build(doc=old)
    tiers = {
        name: dict(getattr(editor.engine, name))
        for name in ("_lines_cache", "_table_cache", "_band_layout_cache")
    }
    assert tiers["_lines_cache"]
    monkeypatch.setattr(main_window, "read_engine_cache", lambda doc, *, environment: tiers)
    editor._start_engine_cache_read()
    worker = editor._engine_cache_load
    assert worker is not None
    worker.join(timeout=5)
    assert not worker.is_alive()

    editor.replace_document(new)

    text = "".join(
        fragment.text
        for page in editor.tree.pages
        for block in page.blocks
        for line in block.lines
        for fragment in line.fragments
    )
    assert text == "NEW TEXT"


def test_cache_reader_late_result_does_not_override_newer_generation(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = doc_of("OLD ORIGINAL")
    new = doc_of("NEW TEXT")
    editor = build(doc=old)
    old_tiers = {
        name: dict(getattr(editor.engine, name))
        for name in ("_lines_cache", "_table_cache", "_band_layout_cache")
    }
    entered = threading.Event()
    release = threading.Event()

    def read(doc: Any, *, environment: str) -> dict[str, Any]:
        if doc is old:
            entered.set()
            assert release.wait(5)
            return old_tiers
        return {name: dict(getattr(editor.engine, name)) for name in old_tiers}

    monkeypatch.setattr(main_window, "read_engine_cache", read)
    editor._start_engine_cache_read()
    old_worker = editor._engine_cache_load
    assert old_worker is not None
    try:
        assert entered.wait(5)
        editor.replace_document(new)
        editor._start_engine_cache_read()
        new_worker = editor._engine_cache_load
        assert new_worker is not None and new_worker is not old_worker
        new_worker.join(timeout=5)
        assert not new_worker.is_alive()
        release.set()
        old_worker.join(timeout=5)
        assert not old_worker.is_alive()
        editor._install_engine_cache()
        assert editor._engine_cache_from_disk
        lines = editor.engine._get_lines(new.blocks[0], 624.0)
        assert "".join(f.text for line in lines for f in line.fragments) == "NEW TEXT"
    finally:
        release.set()
        old_worker.join(timeout=5)


def test_cache_reader_does_not_mark_edited_document_as_persisted(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = build(doc=doc_of("hello world"))
    tiers = {
        name: dict(getattr(editor.engine, name))
        for name in ("_lines_cache", "_table_cache", "_band_layout_cache")
    }
    monkeypatch.setattr(main_window, "read_engine_cache", lambda doc, *, environment: tiers)
    editor._start_engine_cache_read()
    worker = editor._engine_cache_load
    assert worker is not None
    worker.join(timeout=5)
    assert not worker.is_alive()

    place_caret(editor, "p0", 0)
    send(editor, char_key("Z"))

    assert editor.runtime.doc.blocks[0].runs[0].text == "Zhello world"
    assert not editor._engine_cache_from_disk
