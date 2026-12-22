# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Where a finished pagination is stored in memory, and when it is safe to reuse it.

The bounded in-memory page store is covered by ``test_page_store``; this covers
the policy layer the editor talks to: which cache key a document maps to, when
a lookup is a MISS (the cold path, never an error), and the guarantee that a
cache which cannot be stored degrades to "always recompute" instead of
breaking layout. Nothing here writes cache files to disk."""

from __future__ import annotations

import ast
import inspect
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from solidwriting.layout import page_cache, page_store
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree, Page
from solidwriting.layout.page_cache import (
    ENGINE_CACHE_TIERS,
    cache_path,
    engine_cache_path,
    install_engine_cache,
    measure_environment,
    open_page_cache,
    read_engine_cache,
    write_engine_cache,
    write_page_cache,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=4,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

ENV_A = measure_environment("ctx.A", qt_version="1.0", device_pixel_ratio=1.0)
ENV_B = measure_environment("ctx.B", qt_version="1.0", device_pixel_ratio=1.0)


def doc_of(count: int = 45) -> Document:
    blocks = tuple(
        Paragraph(
            id=f"p{i}",
            revision=0,
            runs=(Run(text=f"paragraph {i} " + "x" * 100, style=CHAR),),
            style=PARA,
        )
        for i in range(count)
    )
    return Document(section=SECTION, blocks=blocks)


def pages_of(doc: Document) -> tuple[Page, ...]:
    return create_layout_engine().layout(doc).pages


def tree_of(doc: Document) -> LayoutTree:
    return create_layout_engine().layout(doc)


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Give every test its own in-memory cache-key namespace.

    The process-local LRU is keyed by cache paths under the system temp; a
    unique namespace per test keeps one test's HIT from poisoning another's
    cold-path assertions.
    """
    monkeypatch.setattr(page_cache, "cache_directory", lambda: tmp_path)
    return tmp_path


def test_environment_names_every_layout_affecting_input() -> None:
    assert "ctx.A" in ENV_A
    assert "qt=1.0" in ENV_A
    assert "dpr=1" in ENV_A
    # A different measure context must not share geometry with another.
    assert ENV_A != ENV_B
    assert ENV_A != measure_environment("ctx.A", qt_version="2.0")
    assert ENV_A != measure_environment("ctx.A", qt_version="1.0", device_pixel_ratio=2.0)
    # faces are optional - absent until the caller supplies them.
    assert "faces=" not in ENV_A
    assert "faces=bundled" in measure_environment("ctx.A", faces="bundled")


def test_cache_path_is_the_fingerprint_and_tracks_both_inputs() -> None:
    doc = doc_of()
    base = cache_path(doc, environment=ENV_A)
    assert base.name.endswith(".swpg")
    # Same content + same environment -> same file.
    assert cache_path(doc_of(), environment=ENV_A) == base
    # Different environment -> different file (never a stale reuse).
    assert cache_path(doc, environment=ENV_B) != base
    # A single block revision change -> different file.
    touched = replace(doc, blocks=(replace(doc.blocks[0], revision=1), *doc.blocks[1:]))
    assert cache_path(touched, environment=ENV_A) != base


def test_write_then_open_is_a_hit_and_reads_the_engine_pages() -> None:
    doc = doc_of()
    pages = pages_of(doc)
    path = write_page_cache(doc, environment=ENV_A, pages=pages)
    assert path is not None and not path.exists()

    store = open_page_cache(doc, environment=ENV_A)
    assert store is not None
    try:
        assert store.count == len(pages)
        assert store.page(len(pages) // 2) == pages[len(pages) // 2]
        assert store.page(0) == pages[0]
    finally:
        store.close()


def test_open_misses_when_nothing_was_written() -> None:
    # Nothing cached for this environment: the caller just lays out again.
    assert open_page_cache(doc_of(3), environment=ENV_A) is None


def test_open_misses_after_the_document_changes() -> None:
    doc = doc_of()
    assert write_page_cache(doc, environment=ENV_A, pages=pages_of(doc)) is not None
    touched = replace(doc, blocks=(replace(doc.blocks[0], revision=1), *doc.blocks[1:]))
    assert open_page_cache(touched, environment=ENV_A) is None
    # ... and the original still hits (the edit did not invalidate it).
    assert open_page_cache(doc, environment=ENV_A) is not None


def test_write_refuses_an_empty_pagination() -> None:
    assert write_page_cache(doc_of(), environment=ENV_A, pages=()) is None


def test_write_never_raises_when_the_cache_cannot_be_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A broken cache degrades to a MISS - layout must not see an exception."""
    doc = doc_of()
    pages = pages_of(doc)

    def _nowhere():
        raise OSError("read-only location")

    monkeypatch.setattr(page_cache, "cache_directory", _nowhere)
    assert write_page_cache(doc, environment=ENV_A, pages=pages) is None
    assert open_page_cache(doc, environment=ENV_A) is None


def test_read_back_tree_matches_the_engine_tree() -> None:
    """The whole point: a reopened tree is byte-identical to a laid-out one."""
    doc = doc_of()
    tree = tree_of(doc)
    assert write_page_cache(doc, environment=ENV_A, pages=tree.pages) is not None

    store = open_page_cache(doc, environment=ENV_A)
    assert store is not None
    try:
        read = store.read_range(0, store.count)
    finally:
        store.close()
    assert all(p is not None for p in read)
    restored = LayoutTree(
        pages=tuple(p for p in read if p is not None),
        page_width_px=doc.section.page_width_px,
        page_height_px=doc.section.page_height_px,
        margin_px=doc.section.margin_px,
    )
    assert restored == tree


# --- persisted engine caches (the first-keystroke cache) ---------------------


def _warm_engine(doc: Document):
    engine = create_layout_engine()
    engine.layout(doc)
    return engine


def test_engine_cache_round_trip_reproduces_a_cold_layout() -> None:
    """Restored caches must buy speed without buying a different geometry."""
    doc = doc_of(120)
    reference = tree_of(doc)
    warm = _warm_engine(doc)
    assert write_engine_cache(doc, environment=ENV_A, engine=warm) is not None

    tiers = read_engine_cache(doc, environment=ENV_A)
    assert tiers is not None
    assert set(tiers) == set(ENGINE_CACHE_TIERS)
    # The prepared-segment tier is deliberately absent: measured at 23.4MB it
    # is the largest file to load and it does not by itself shorten a layout.
    assert "_prep" not in ENGINE_CACHE_TIERS
    for name in ENGINE_CACHE_TIERS:
        assert getattr(warm, name) == tiers[name]

    fresh = create_layout_engine()
    install_engine_cache(fresh, tiers)
    assert fresh.layout(doc) == reference


def test_engine_cache_misses_when_the_document_or_environment_changes() -> None:
    doc = doc_of()
    assert write_engine_cache(doc, environment=ENV_A, engine=_warm_engine(doc)) is not None
    touched = replace(doc, blocks=(replace(doc.blocks[0], revision=1), *doc.blocks[1:]))
    assert read_engine_cache(touched, environment=ENV_A) is None
    assert read_engine_cache(doc, environment=ENV_B) is None
    # ... and the untouched document still hits.
    assert read_engine_cache(doc, environment=ENV_A) is not None


def test_engine_cache_entries_are_isolated_by_fingerprint() -> None:
    """Different fingerprints never share or overwrite one another's tiers."""
    doc_a, doc_b = doc_of(60), doc_of(61)
    warm_a, warm_b = _warm_engine(doc_a), _warm_engine(doc_b)
    assert write_engine_cache(doc_a, environment=ENV_A, engine=warm_a) is not None
    assert write_engine_cache(doc_b, environment=ENV_A, engine=warm_b) is not None
    path_a = engine_cache_path(doc_a, environment=ENV_A)
    path_b = engine_cache_path(doc_b, environment=ENV_A)
    assert path_a != path_b
    assert not path_a.exists() and not path_b.exists()
    tiers_a = read_engine_cache(doc_a, environment=ENV_A)
    tiers_b = read_engine_cache(doc_b, environment=ENV_A)
    assert tiers_a == {name: getattr(warm_a, name) for name in ENGINE_CACHE_TIERS}
    assert tiers_b == {name: getattr(warm_b, name) for name in ENGINE_CACHE_TIERS}
    assert tiers_a != tiers_b


def test_engine_cache_misses_without_an_entry() -> None:
    """Every absent cache is a MISS and never creates a file."""
    doc = doc_of()
    assert read_engine_cache(doc, environment=ENV_A) is None
    path = write_engine_cache(doc, environment=ENV_A, engine=_warm_engine(doc))
    assert path is not None
    assert not path.exists()
    assert read_engine_cache(doc, environment=ENV_A) is not None


def test_engine_cache_install_replaces_exactly_the_persisted_tiers() -> None:
    doc = doc_of()
    warm = _warm_engine(doc)
    assert write_engine_cache(doc, environment=ENV_A, engine=warm) is not None
    tiers = read_engine_cache(doc, environment=ENV_A)
    assert tiers is not None

    fresh = create_layout_engine()
    install_engine_cache(fresh, tiers)
    for name in ENGINE_CACHE_TIERS:
        assert getattr(fresh, name) is tiers[name]


def test_engine_cache_never_writes_an_empty_payload() -> None:
    """An engine that never measured anything has nothing worth storing."""
    doc = doc_of()
    assert write_engine_cache(doc, environment=ENV_A, engine=create_layout_engine()) is None
    assert engine_cache_path(doc, environment=ENV_A).exists() is False


def test_engine_cache_never_raises_when_it_cannot_be_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As with pages: a broken cache location degrades to a MISS."""
    doc = doc_of()
    warm = _warm_engine(doc)

    def _nowhere():
        raise OSError("read-only location")

    monkeypatch.setattr(page_cache, "cache_directory", _nowhere)
    assert write_engine_cache(doc, environment=ENV_A, engine=warm) is None
    assert read_engine_cache(doc, environment=ENV_A) is None


def test_memory_page_cache_does_not_write_disk_or_use_pickle_loads(
    _isolated_cache: Path,
) -> None:
    doc = doc_of()
    pages = pages_of(doc)
    path = write_page_cache(doc, environment=ENV_A, pages=pages)
    assert path is not None
    assert not path.exists()
    assert list(_isolated_cache.iterdir()) == []
    store = open_page_cache(doc, environment=ENV_A)
    assert store is not None
    try:
        assert store.page(0) == pages[0]
    finally:
        store.close()

    engine = _warm_engine(doc)
    engine_path = write_engine_cache(doc, environment=ENV_A, engine=engine)
    assert engine_path is not None
    assert not engine_path.exists()
    assert list(_isolated_cache.iterdir()) == []
    assert read_engine_cache(doc, environment=ENV_A) is not None

    for module in (page_cache, page_store):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(
                node.value, ast.Name
            ):
                assert not (
                    node.value.id == "pickle"
                    and node.attr in {"load", "loads", "dump", "dumps"}
                )
            if isinstance(node, ast.ImportFrom) and node.module == "pickle":
                assert not {alias.name for alias in node.names} & {
                    "load",
                    "loads",
                    "dump",
                    "dumps",
                }


def test_memory_page_and_engine_cache_lru_is_bounded(
    _isolated_cache: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(page_store, "PAGE_STORE_MAX_ENTRIES", 2)
    monkeypatch.setattr(page_cache, "ENGINE_CACHE_MAX_ENTRIES", 2)
    docs = [doc_of(count) for count in (11, 12, 13)]
    for doc in docs:
        assert write_page_cache(
            doc, environment=ENV_A, pages=pages_of(doc)
        ) is not None
    assert open_page_cache(docs[0], environment=ENV_A) is None
    assert open_page_cache(docs[1], environment=ENV_A) is not None
    assert open_page_cache(docs[2], environment=ENV_A) is not None

    for index, doc in enumerate(docs):
        engine = SimpleNamespace(
            _lines_cache={"value": index},
            _table_cache={},
            _band_layout_cache={},
        )
        assert write_engine_cache(doc, environment=ENV_A, engine=engine) is not None
    assert read_engine_cache(docs[0], environment=ENV_A) is None
    assert read_engine_cache(docs[1], environment=ENV_A) == {
        "_lines_cache": {"value": 1},
        "_table_cache": {},
        "_band_layout_cache": {},
    }
    assert read_engine_cache(docs[2], environment=ENV_A) == {
        "_lines_cache": {"value": 2},
        "_table_cache": {},
        "_band_layout_cache": {},
    }
    assert list(_isolated_cache.iterdir()) == []
