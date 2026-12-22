# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Cached layouts from before pagination semantics changes must miss."""

from pathlib import Path

from e2e_helpers import doc_of

from solidwriting.layout import page_cache, page_store
from solidwriting.layout.engine import create_layout_engine


def test_layout_semantics_version_change_misses_cached_entries(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(page_cache, "cache_directory", lambda: tmp_path)
    doc = doc_of("same text", "same text")
    engine = create_layout_engine()
    pages = engine.layout(doc).pages
    with monkeypatch.context() as old:
        old.setattr(
            page_store,
            "_LAYOUT_SEMANTICS_VERSION",
            page_store._LAYOUT_SEMANTICS_VERSION + 1,
        )
        old_page_key = page_cache.write_page_cache(
            doc, environment="test", pages=pages
        )
        old_engine_key = page_cache.write_engine_cache(
            doc, environment="test", engine=engine
        )
    assert old_page_key is not None and old_engine_key is not None
    assert not old_page_key.exists() and not old_engine_key.exists()
    assert page_cache.open_page_cache(doc, environment="test") is None
    assert page_cache.read_engine_cache(doc, environment="test") is None

    assert page_cache.write_page_cache(
        doc, environment="test", pages=pages
    ) is not None
    assert page_cache.write_engine_cache(
        doc, environment="test", engine=engine
    ) is not None
    store = page_cache.open_page_cache(doc, environment="test")
    assert store is not None
    try:
        assert store.page(0) == pages[0]
    finally:
        store.close()
    assert page_cache.read_engine_cache(doc, environment="test") is not None
    assert list(tmp_path.iterdir()) == []
