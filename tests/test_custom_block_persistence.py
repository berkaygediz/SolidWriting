# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Custom block handlers are not stable identities for cross-session caches."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from solidwriting.layout import page_cache
from solidwriting.layout.block_registry import (
    CustomBlockMeasureCtx,
    CustomBlockSize,
    CustomBlockType,
    _clear_block_types,
    register_block_type,
)
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.layout.page_cache import (
    measure_environment,
    open_page_cache,
    read_engine_cache,
    write_engine_cache,
    write_page_cache,
)
from solidwriting.model.document import (
    CharStyle,
    CustomBlock,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)

ENVIRONMENT = measure_environment("custom-block-persistence-test")
SECTION_STORIES = (
    "header",
    "footer",
    "header_first",
    "header_even",
    "footer_first",
    "footer_even",
)

CHAR_STYLE = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA_STYLE = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


@pytest.fixture(autouse=True)
def _clear_custom_block_registry():
    _clear_block_types()
    yield
    _clear_block_types()


def _paragraph(text: str = "ordinary content") -> Paragraph:
    return Paragraph(
        id="paragraph",
        revision=0,
        runs=(Run(text=text, style=CHAR_STYLE),),
        style=PARA_STYLE,
    )


def _custom_block() -> CustomBlock:
    return CustomBlock(
        id="custom",
        revision=0,
        custom_type="cache-probe",
        data={},
    )


def _table(blocks: tuple[Any, ...], *, id: str = "table") -> TableBlock:
    return TableBlock(
        id=id,
        revision=0,
        rows=(
            TableRow(cells=(TableCell(id=f"{id}-cell", blocks=blocks),)),
        ),
    )


def _custom_document(location: str) -> Document:
    custom = _custom_block()
    if location == "body":
        return Document(section=SECTION, blocks=(custom,))
    if location == "nested_table":
        inner_table = _table((custom,), id="inner-table")
        outer_table = _table((inner_table,), id="outer-table")
        return Document(section=SECTION, blocks=(outer_table,))
    if location == "section_stories":
        section = replace(
            SECTION,
            **{story: (custom,) for story in SECTION_STORIES},
        )
        return Document(section=section, blocks=(_paragraph(),))
    if location == "section_break_stories":
        props = SectionPatch(**{story: (custom,) for story in SECTION_STORIES})
        paragraph = replace(
            _paragraph(),
            style=replace(
                PARA_STYLE,
                section_break=SectionBreak(type="nextPage", props=props),
            ),
        )
        return Document(section=SECTION, blocks=(paragraph,))
    if location in {"footnote", "endnote"}:
        note_blocks = cast(Any, {"note": (custom,)})
        return Document(
            section=SECTION,
            blocks=(_paragraph(),),
            **{f"{location}s": note_blocks},
        )
    raise AssertionError(f"unknown custom block location: {location}")


def _ordinary_document() -> Document:
    # A built-in table and its nested paragraph must not be mistaken for a
    # custom block.
    return Document(
        section=SECTION,
        blocks=(_paragraph(), _table((_paragraph("table content"),))),
    )


@pytest.fixture
def _temporary_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    monkeypatch.setattr(page_cache, "cache_directory", lambda: tmp_path)
    return tmp_path


def test_ordinary_document_still_hits_memory_page_and_engine_caches(
    _temporary_cache: Path,
) -> None:
    doc = _ordinary_document()
    engine = create_layout_engine()
    tree = engine.layout(doc)

    page_path = write_page_cache(doc, environment=ENVIRONMENT, pages=tree.pages)
    engine_path = write_engine_cache(doc, environment=ENVIRONMENT, engine=engine)
    assert page_path is not None and not page_path.exists()
    assert engine_path is not None and not engine_path.exists()
    assert list(_temporary_cache.iterdir()) == []

    store = open_page_cache(doc, environment=ENVIRONMENT)
    assert store is not None
    try:
        assert store.count == len(tree.pages)
        assert store.page(0) == tree.pages[0]
    finally:
        store.close()
    assert read_engine_cache(doc, environment=ENVIRONMENT) is not None


@pytest.mark.parametrize(
    "location",
    (
        "body",
        "nested_table",
        "section_stories",
        "section_break_stories",
        "footnote",
        "endnote",
    ),
)
def test_custom_block_documents_skip_cache_fingerprinting_and_persistence(
    location: str,
    _temporary_cache: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = _custom_document(location)
    calls: list[str] = []

    def fingerprint_must_not_run(*_args: Any, **_kwargs: Any) -> str:
        calls.append("fingerprint")
        raise AssertionError("custom block documents must bypass fingerprinting")

    monkeypatch.setattr(page_cache, "page_fingerprint", fingerprint_must_not_run)
    pages = create_layout_engine().layout(_ordinary_document()).pages
    engine = SimpleNamespace(
        _lines_cache={"cached": "line"},
        _table_cache={},
        _band_layout_cache={},
    )

    assert write_page_cache(doc, environment=ENVIRONMENT, pages=pages) is None
    assert open_page_cache(doc, environment=ENVIRONMENT) is None
    assert write_engine_cache(doc, environment=ENVIRONMENT, engine=engine) is None
    assert read_engine_cache(doc, environment=ENVIRONMENT) is None
    assert calls == []
    assert list(_temporary_cache.iterdir()) == []


def _custom_height(tree: LayoutTree) -> float:
    for page in tree.pages:
        for placed in page.blocks:
            if placed.block_id == "custom":
                assert placed.custom is not None
                return placed.custom.height
    raise AssertionError("custom block was not placed")


def _custom_handler(height: float) -> CustomBlockType:
    def measure(_data: Any, _ctx: CustomBlockMeasureCtx) -> CustomBlockSize:
        return CustomBlockSize(height=height)

    return CustomBlockType(
        type="cache-probe",
        measure=measure,
        paint=lambda _ctx, _box, _data: None,
    )


def test_overwritten_custom_handler_cannot_reuse_legacy_persisted_values(
    _temporary_cache: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = Document(
        section=SECTION,
        blocks=(_custom_block(), _paragraph("cache tiers have content")),
    )
    dispose_original = register_block_type(_custom_handler(100))
    original_engine = create_layout_engine()
    original_tree = original_engine.layout(doc)
    assert _custom_height(original_tree) == 100

    # Seed valid files as if written by an earlier version before the
    # conservative custom-block policy existed.
    with monkeypatch.context() as legacy_writer:
        legacy_writer.setattr(page_cache, "_document_has_custom_blocks", lambda _doc: False)
        assert write_page_cache(
            doc, environment=ENVIRONMENT, pages=original_tree.pages
        ) is not None
        assert write_engine_cache(
            doc, environment=ENVIRONMENT, engine=original_engine
        ) is not None

    with pytest.warns(UserWarning, match="overwriting existing block type"):
        dispose_replacement = register_block_type(_custom_handler(250))
    replacement_tree = create_layout_engine().layout(doc)
    assert _custom_height(replacement_tree) == 250
    assert open_page_cache(doc, environment=ENVIRONMENT) is None
    assert read_engine_cache(doc, environment=ENVIRONMENT) is None

    dispose_replacement()
    unregistered_tree = create_layout_engine().layout(doc)
    assert _custom_height(unregistered_tree) != 100
    assert open_page_cache(doc, environment=ENVIRONMENT) is None
    assert read_engine_cache(doc, environment=ENVIRONMENT) is None
    dispose_original()
