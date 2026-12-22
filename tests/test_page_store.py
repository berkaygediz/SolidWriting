# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""In-memory bounded page store: round-trip stability, scene positioning, and MISS.

A far jump to page N reads pages a previous pass produced instead of re-flowing
``0..N``. That is only safe if a stored page is exactly what the engine laid
out, and if ANY layout-affecting difference makes the reader miss (never paint)
- a font-metric or section-geometry change re-breaks lines, and reusing the old
geometry would silently disagree with the rest of the document.

Miss paths under test: wrong content (block revision, or text/style that
keeps ids+revisions identical), wrong section geometry, wrong environment
string (measure context / Qt / DPI), missing or evicted store key, closed
store, out-of-range index, and oversized entries refused by the LRU bounds."""

from __future__ import annotations

import builtins
import pickle
import weakref
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from solidwriting.layout import page_store
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.page_store import (
    PageStore,
    page_fingerprint,
    write_page_store,
)
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
)
from solidwriting.model.lists import ListDefinition, ListLevel
from solidwriting.model.position import DocPosition
from solidwriting.model.stylesheet import NamedStyle, Stylesheet
from solidwriting.model.table_styles import TableCondProps, TableStyle
from solidwriting.model.versioned_dict import VersionedDict, mutation_epoch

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
#: The paint layer's inter-page gap (``PaintLayer.gap``) - scene top only.
GAP = 9.0


def doc_of(count: int = 45) -> Document:
    """~3 pages of paragraphs, so a jump has somewhere to go."""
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


def layout_pages(doc: Document):
    return create_layout_engine().layout(doc).pages


def write_store(tmp_path: Path, doc: Document, environment: str = "env-a") -> tuple[str, str]:
    """Lay ``doc`` out and persist it; returns (path, fingerprint)."""
    path = str(tmp_path / "store.bin")
    write_page_store(path, page_fingerprint(doc, environment=environment), layout_pages(doc))
    return path, page_fingerprint(doc, environment=environment)


def open_store(path: str, fingerprint: str) -> PageStore:
    store = PageStore.open(path, fingerprint)
    assert store is not None, "expected a hit"
    return store


def test_round_trip_returns_the_laid_out_pages(tmp_path: Path) -> None:
    doc = doc_of()
    pages = layout_pages(doc)
    assert len(pages) >= 2, "the fixture must span pages for a far jump to mean anything"
    path, fingerprint = write_store(tmp_path, doc)
    store = open_store(path, fingerprint)
    try:
        assert store.count == len(pages)
        for index, page in enumerate(pages):
            assert store.page(index) == page
    finally:
        store.close()


def test_a_fresh_engine_agrees_with_the_stored_pages(tmp_path: Path) -> None:
    """A later session's layout is byte-identical to what was persisted."""
    doc = doc_of()
    path, fingerprint = write_store(tmp_path, doc)
    store = open_store(path, fingerprint)
    try:
        for index, page in enumerate(layout_pages(doc)):
            stored = store.page(index)
            assert stored is not None
            assert stored == page
    finally:
        store.close()


def test_page_top_matches_the_paint_accumulation(tmp_path: Path) -> None:
    """Scene ``y`` follows ``PaintLayer.refresh_layout``: ``gap*(i+1) + Σ heights``."""
    doc = doc_of()
    pages = layout_pages(doc)
    path, fingerprint = write_store(tmp_path, doc)
    store = open_store(path, fingerprint)
    try:
        for index in range(len(pages)):
            cum_height = sum(p.height_px for p in pages[:index])
            assert store.cum_y(index) == pytest.approx(cum_height)
            assert store.page_top(index, GAP) == pytest.approx(GAP * (index + 1) + cum_height)
    finally:
        store.close()


def test_environment_is_required_and_changes_the_fingerprint(tmp_path: Path) -> None:
    """The measure context / Qt / DPI are not in the document - force them in."""
    doc = doc_of()
    with pytest.raises(TypeError):
        page_fingerprint(doc)  # type: ignore[call-arg]
    font_backed = page_fingerprint(doc, environment="measure=font-backed|qt=6.12")
    qt_metrics = page_fingerprint(doc, environment="measure=qt|qt=6.12")
    assert font_backed != qt_metrics

    path = str(tmp_path / "store.bin")
    write_page_store(path, font_backed, layout_pages(doc))
    assert PageStore.open(path, qt_metrics) is None, "a differing environment must miss"


def test_block_edit_changes_the_fingerprint(tmp_path: Path) -> None:
    doc = doc_of()
    edited = replace(
        doc,
        blocks=tuple(
            replace(block, revision=block.revision + 1) if index == 3 else block
            for index, block in enumerate(doc.blocks)
        ),
    )
    assert page_fingerprint(doc, environment="e") != page_fingerprint(edited, environment="e")

    path = str(tmp_path / "store.bin")
    write_page_store(path, page_fingerprint(doc, environment="e"), layout_pages(doc))
    assert PageStore.open(path, page_fingerprint(edited, environment="e")) is None


def test_section_geometry_change_changes_the_fingerprint(tmp_path: Path) -> None:
    """Page height decides where a page break lands - a different box must miss."""
    doc = doc_of()
    taller = replace(doc, section=replace(SECTION, page_height_px=SECTION.page_height_px + 1))
    assert page_fingerprint(doc, environment="e") != page_fingerprint(taller, environment="e")

    path = str(tmp_path / "store.bin")
    write_page_store(path, page_fingerprint(doc, environment="e"), layout_pages(doc))
    assert PageStore.open(path, page_fingerprint(taller, environment="e")) is None


def test_fingerprint_separates_equal_shaped_documents_with_different_text() -> None:
    """The stale-hit vector: same ids, same revisions, same section - other text.

    Block ids are positional (``i0, i1, ...`` in mapping order) and every
    revision resets to 0 on import, so two documents built from two DIFFERENT
    saved files land in exactly this shape. Before content entered the
    fingerprint these two hashed the same and the second open was served the
    first file's pages.
    """
    doc = doc_of(8)
    head = doc.blocks[0]
    assert isinstance(head, Paragraph)
    other = replace(
        doc,
        blocks=(
            replace(head, runs=(Run(text="A DIFFERENT BODY", style=CHAR),)),
            *doc.blocks[1:],
        ),
    )
    # The id/revision sequence - the old whole fingerprint - is identical:
    assert [block.id for block in other.blocks] == [block.id for block in doc.blocks]
    assert [block.revision for block in other.blocks] == [
        block.revision for block in doc.blocks
    ]
    assert page_fingerprint(doc, environment="e") != page_fingerprint(other, environment="e")


def test_a_style_only_change_alone_changes_the_fingerprint() -> None:
    """A font swap re-breaks every line yet touches neither ids nor revisions."""
    doc = doc_of(4)
    head = doc.blocks[0]
    assert isinstance(head, Paragraph)
    run = head.runs[0]
    restyled = replace(
        doc,
        blocks=(
            replace(
                head,
                runs=(replace(run, style=replace(run.style, font_family="Impact, sans-serif")),),
            ),
            *doc.blocks[1:],
        ),
    )
    # No revision bump is doing the work here - only the style bytes:
    assert restyled.blocks[0].revision == doc.blocks[0].revision
    assert page_fingerprint(doc, environment="e") != page_fingerprint(restyled, environment="e")


def test_fingerprint_is_stable_across_a_model_graph_copy() -> None:
    """The content component is a batch pickle: same graph -> same bytes -> same fp.

    Cross-process, cross-run determinism is what lets a store written in one
    session be found in the next; this pins the in-process half of that
    contract (the probe runs pin the rest).
    """
    doc = doc_of()
    clone = pickle.loads(pickle.dumps(doc, protocol=pickle.HIGHEST_PROTOCOL))
    assert page_fingerprint(doc, environment="e") == page_fingerprint(clone, environment="e")


def test_a_repeat_fingerprint_reuses_the_pickle_of_the_same_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Opening a document asks for its fingerprint more than once - hash once.

    The model's tracked mappings have not changed, so a second question about
    the same object has the same answer; only the first pays the batch pickle.
    """
    doc = doc_of()
    passes = 0
    real_pickler = pickle.Pickler

    def counting_pickler(*args: Any, **kwargs: Any) -> Any:
        nonlocal passes
        passes += 1
        return real_pickler(*args, **kwargs)

    monkeypatch.setattr(page_store.pickle, "Pickler", counting_pickler)
    first = page_fingerprint(doc, environment="e")
    assert page_fingerprint(doc, environment="e") == first
    assert passes == 1, "the same model must not be pickled twice"

    # A copy is a different object with the same bytes: it hashes the same but
    # cannot be answered from the identity memo.
    clone = pickle.loads(pickle.dumps(doc, protocol=pickle.HIGHEST_PROTOCOL))
    assert page_fingerprint(clone, environment="e") == first
    assert passes == 2

    # A different environment is a different key.
    assert page_fingerprint(doc, environment="other") != first
    assert passes == 3


def test_persisted_layout_cache_identity_tracks_semantics_epoch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pagination algorithm update must not reuse an older layout cache."""
    doc = doc_of()
    first = page_fingerprint(doc, environment="stable-environment")

    monkeypatch.setattr(
        page_store,
        "_LAYOUT_SEMANTICS_VERSION",
        page_store._LAYOUT_SEMANTICS_VERSION + 1,
    )

    assert page_fingerprint(doc, environment="stable-environment") != first


def test_page_fingerprint_changes_after_document_mapping_mutation() -> None:
    doc = replace(doc_of(), bookmarks={})
    first = page_fingerprint(doc, environment="e")
    assert isinstance(doc.bookmarks, VersionedDict)

    position = DocPosition(block_id=doc.blocks[0].id, offset=0)
    doc.bookmarks["anchor"] = BookmarkRange(start=position, end=position)

    assert page_fingerprint(doc, environment="e") != first


def test_page_fingerprint_changes_after_nested_style_mapping_mutation() -> None:
    style = NamedStyle(
        id="Normal",
        name="Normal",
        char={"font_size_px": 16.0},
        para={},
    )
    doc = replace(
        doc_of(),
        stylesheet=Stylesheet(styles=(style,), default_style_id="Normal"),
    )
    first = page_fingerprint(doc, environment="e")

    style.char["font_size_px"] = 17.0

    assert page_fingerprint(doc, environment="e") != first


def test_page_fingerprint_changes_after_nested_table_style_mapping_mutation() -> None:
    conditional = TableCondProps(char={"font_size_px": 12.0})
    table_style = TableStyle(
        id="TableStyle",
        name="Table style",
        conds={"wholeTable": conditional},
    )
    doc = replace(doc_of(), table_styles={"TableStyle": table_style})
    first = page_fingerprint(doc, environment="e")

    assert conditional.char is not None
    conditional.char["font_size_px"] = 13.0

    assert page_fingerprint(doc, environment="e") != first


def test_page_fingerprint_changes_after_nested_list_marker_mutation() -> None:
    level = ListLevel(
        format="decimal",
        text="%1.",
        indent_left_px=24.0,
        hanging_px=12.0,
        start=1,
        marker_style={"bold": False},
    )
    doc = replace(
        doc_of(),
        lists={"List1": ListDefinition(id="List1", levels=(level,))},
    )
    first = page_fingerprint(doc, environment="e")

    assert level.marker_style is not None
    level.marker_style["bold"] = True

    assert page_fingerprint(doc, environment="e") != first


def test_page_fingerprint_changes_after_shape_geometry_adjust_mutation() -> None:
    shape = ShapeBlock(
        id="shape",
        revision=0,
        geometry=ShapeGeometry(preset="rect", adjust={"adj": 10000.0}),
        width_px=80.0,
        height_px=40.0,
        align="left",
    )
    doc = doc_of()
    doc = replace(doc, blocks=(*doc.blocks, shape))
    first = page_fingerprint(doc, environment="e")

    assert shape.geometry.adjust is not None
    shape.geometry.adjust["adj"] = 12000.0

    assert page_fingerprint(doc, environment="e") != first


def test_versioned_dict_mutating_methods_advance_the_epoch() -> None:
    values = VersionedDict({"start": 0})

    epoch = mutation_epoch()
    values["set"] = 1
    assert mutation_epoch() > epoch

    epoch = mutation_epoch()
    values.update({"update": 2})
    assert mutation_epoch() > epoch

    epoch = mutation_epoch()
    values.setdefault("default", 3)
    assert mutation_epoch() > epoch

    epoch = mutation_epoch()
    values.pop("default")
    assert mutation_epoch() > epoch

    epoch = mutation_epoch()
    del values["set"]
    assert mutation_epoch() > epoch

    epoch = mutation_epoch()
    values |= {"ior": 4}
    assert mutation_epoch() > epoch

    epoch = mutation_epoch()
    values.clear()
    assert mutation_epoch() > epoch


def test_the_fingerprint_memo_answers_only_for_the_object_it_hashed() -> None:
    """A recycled ``id`` must never inherit another model's digest."""
    doc = doc_of()
    other = doc_of()
    page_fingerprint(other, environment="e")
    # Simulate a recycled identity: another live model's weakref filed under this
    # document's key. The identity check rejects it and hashes afresh.
    page_store._FINGERPRINT_MEMO[
        (id(doc), "e", page_store._LAYOUT_SEMANTICS_VERSION)
    ] = (
        weakref.ref(other),
        mutation_epoch(),
        "stale-digest",
    )
    assert page_fingerprint(doc, environment="e") != "stale-digest"


def test_unwritten_store_key_is_a_miss(tmp_path: Path) -> None:
    path = tmp_path / "garbage.bin"
    path.write_bytes(b"not a page store at all")
    assert PageStore.open(str(path), "whatever") is None
    assert PageStore.open(str(tmp_path / "missing.bin"), "whatever") is None


def test_store_key_is_isolated_by_path(tmp_path: Path) -> None:
    doc = doc_of()
    path, fingerprint = write_store(tmp_path, doc)
    other = tmp_path / "future.bin"
    assert PageStore.open(str(other), fingerprint) is None
    assert PageStore.open(str(path), fingerprint) is not None


def test_memory_page_store_lru_evicts_oldest_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_store, "PAGE_STORE_MAX_ENTRIES", 2)
    entries = [write_store(tmp_path / f"doc{i}", doc_of(40 + i)) for i in range(3)]
    (path0, fp0), (path1, fp1), (path2, fp2) = entries
    assert PageStore.open(path0, fp0) is None
    assert PageStore.open(path1, fp1) is not None
    assert PageStore.open(path2, fp2) is not None


def test_closed_store_reads_as_a_miss(tmp_path: Path) -> None:
    doc = doc_of()
    path, fingerprint = write_store(tmp_path, doc)
    store = open_store(path, fingerprint)
    store.close()
    assert store.page(0) is None
    assert store.placeholder_page(0) is None
    assert all(page is None for page in store.read_range(0, store.count))


def test_out_of_range_index_reads_as_a_miss(tmp_path: Path) -> None:
    doc = doc_of()
    path, fingerprint = write_store(tmp_path, doc)
    store = open_store(path, fingerprint)
    try:
        assert store.page(-1) is None
        assert store.page(store.count) is None
        assert store.read_range(0, 10_000)[-1] is None or store.count <= 10_000
    finally:
        store.close()


def test_memory_write_leaves_no_files_or_temp_behind(tmp_path: Path) -> None:
    doc = doc_of()
    path, fingerprint = write_store(tmp_path, doc)
    assert list(tmp_path.iterdir()) == []
    store = open_store(path, fingerprint)
    store.close()


def test_lookup_miss_does_not_touch_the_filesystem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cache MISS is pure memory lookup; no descriptor or file is opened."""
    def _forbidden_open(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("page store must not open files")

    monkeypatch.setattr(builtins, "open", _forbidden_open)
    assert PageStore.open(str(tmp_path / "missing.bin"), "wrong") is None


def test_oversized_page_store_is_not_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_store, "PAGE_STORE_MAX_PAGES", 1)
    doc = doc_of()
    pages = layout_pages(doc)
    assert len(pages) > 1
    path = tmp_path / "oversized.bin"
    fingerprint = page_fingerprint(doc, environment="memory-only")
    assert page_store.write_page_store(path, fingerprint, pages) is False
    assert PageStore.open(str(path), fingerprint) is None
    assert list(tmp_path.iterdir()) == []


def test_memory_page_store_roundtrip_does_not_touch_disk(tmp_path: Path) -> None:
    doc = doc_of()
    pages = layout_pages(doc)
    path = tmp_path / "pages.bin"
    fingerprint = page_fingerprint(doc, environment="memory-only")
    write_page_store(path, fingerprint, pages)
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []
    store = PageStore.open(path, fingerprint)
    assert store is not None
    try:
        assert store.count == len(pages)
        assert store.page(0) == pages[0]
        placeholder = store.placeholder_page(0)
        assert placeholder is not None
        assert placeholder.blocks == ()
        assert placeholder.height_px == pages[0].height_px
    finally:
        store.close()
    assert PageStore.open(path, "wrong-fingerprint") is None
