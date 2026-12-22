# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Body navigation preserves the old order without flattening split indexes."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from e2e_helpers import CHAR, doc_of
from e2e_helpers import build as build
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from solidwriting.input import selection_controller
from solidwriting.input.selection_controller import SelectionController
from solidwriting.model import ops, text
from solidwriting.model.document import BAND_CONTAINERS, Run, TableBlock, TableRow
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.sample_doc import cell, shape
from solidwriting.model.sections import band_attr


def _p(name: str, *, hidden: bool = False):
    p = replace(doc_of(name).blocks[0], id=name)
    return replace(p, runs=(Run(text=name, style=replace(CHAR, hidden=True)),)) if hidden else p


def _table(name: str, *blocks: Any):
    return TableBlock(id=name, revision=0, rows=(TableRow(cells=(
        replace(cell("x"), blocks=blocks),
    )),))


def _shape(name: str, *paragraphs: Any):
    box = shape("rect", 10, 10, "left", text=["x"])
    return replace(box, id=name, text=replace(box.text, blocks=paragraphs))


def _fixture():
    base = doc_of("base")
    return replace(
        base,
        blocks=(
            _p("start"), _p("dup"), _p("hidden", hidden=True),
            _table("outer", _p("cell"), _table("inner", _p("deep")),
                   _shape("cell-shape", _p("not-indexed"))),
            _p("band-collision"), _p("shape-collision"),
            _shape("body-shape", _p("shape-text"), _p("shape-collision")),
            _p("dup"), _p("end"),
        ),
        section=replace(base.section, header=(
            _p("header"), _table("header-table", _p("band-cell")),
            _shape("header-shape", _p("band-shape")), _p("band-collision"),
        )),
        footnotes={"f": (_p("foot"),)},
        endnotes={"e": (_p("endnote"),)},
    )


def _walk(blocks: Any, shapes: bool = True):
    """Independent legacy document-order walk, including nested table cells."""
    for block in blocks:
        if block.kind == "paragraph":
            yield block
        elif block.kind == "table":
            for row in block.rows:
                for item in row.cells:
                    yield from _walk(item.blocks, False)
        elif shapes and block.kind == "shape" and block.text is not None:
            yield from block.text.blocks


def _expected_result(doc: Any, block_id: str, direction: int):
    bands = [getattr(doc.section, band_attr(band)) or () for band in BAND_CONTAINERS]
    paragraphs = list(_walk(doc.blocks))
    for blocks in bands:
        paragraphs.extend(_walk(blocks))
    for notes in (doc.footnotes or {}, doc.endnotes or {}):
        for contents in notes.values():
            paragraphs.extend(contents)
    band_ids = {p.id for blocks in bands for p in _walk(blocks)}
    shape_ids = {
        p.id for blocks in [doc.blocks, *bands] for block in blocks
        if block.kind == "shape" and block.text is not None for p in block.text.blocks
    }

    def navigable(p: Any) -> bool:
        hidden = (all(not r.text or r.style.hidden is True for r in p.runs)
                  if any(r.text for r in p.runs) else p.style.mark_hidden is True)
        return p.id not in band_ids and p.id not in shape_ids and not hidden

    index = next((i for i, p in enumerate(paragraphs) if p.id == block_id), -1)
    if index == -1 and direction == -1:
        return None
    index += direction
    while 0 <= index < len(paragraphs):
        if navigable(paragraphs[index]):
            return paragraphs[index]
        index += direction
    return None


def _controller(doc: Any):
    controller = SelectionController.__new__(SelectionController)
    controller._deps = SimpleNamespace(get_doc=lambda: doc)
    return controller


@pytest.mark.parametrize("direction", [-1, 1])
def test_navigation_ordinal_expected_result_complex_stories(direction: int) -> None:
    doc = _fixture()
    controller = _controller(doc)
    ids = [p.id for p in _walk(doc.blocks)] + [
        "header", "band-cell", "band-shape", "foot", "endnote", "unknown", "outer",
        "not-indexed",
    ]
    for block_id in ids:
        assert controller._adjacent_body_paragraph(block_id, direction) is _expected_result(
            doc, block_id, direction
        ), (block_id, direction)


def test_navigation_ordinal_overlay_split_without_materialization(monkeypatch: Any) -> None:
    doc = _fixture()
    text.paragraphs_of(doc)
    text.locate_paragraph(doc, "start")
    split = ops.apply_op(doc, ops.SplitParagraphOp(
        at=DocPosition("start", 2), new_block_id="tail"
    )).doc
    split = ops.apply_op(split, ops.SplitParagraphOp(
        at=DocPosition("tail", 1), new_block_id="tail2"
    )).doc
    split = ops.apply_op(split, ops.InsertTextOp(at=DocPosition("tail2", 0), text="X")).doc
    index = text._para_index_cache.get(split)
    assert index is not None and index.paragraphs is None
    controller = _controller(split)
    expected = list(_walk(split.blocks))
    for band in BAND_CONTAINERS:
        expected.extend(_walk(getattr(split.section, band_attr(band)) or ()))
    expected.extend(split.footnotes["f"])
    expected.extend(split.endnotes["e"])

    def reject(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("navigation rebuilt or materialized the paragraph index")

    monkeypatch.setattr(text, "_build_para_index", reject)
    monkeypatch.setattr(text, "_materialize_para_index", reject)
    assert text.paragraph_count(split) == len(expected)
    for i, paragraph in enumerate(expected):
        assert text.paragraph_at_ordinal(split, i) is paragraph
    # A cold shape-id scan is expected for the new snapshot; do not prohibit it.
    for block_id, direction in (
        ("start", -1), ("start", 1), ("tail", -1), ("tail", 1),
        ("tail2", -1), ("tail2", 1), ("dup", -1), ("dup", 1),
        ("deep", -1), ("end", -1), ("unknown", -1), ("unknown", 1),
    ):
        assert controller._adjacent_body_paragraph(block_id, direction) is _expected_result(
            split, block_id, direction
        )
    assert text._para_index_cache.get(split).paragraphs is None


def _filtered_split(hidden_count: int, *, mixed: bool = False):
    base = doc_of("base")
    filtered = [_p(f"hidden-{i}", hidden=True) for i in range(hidden_count)]
    if mixed:
        filtered.extend((_p("band-collision"), _shape("box", _p("shape-text"))))
    doc = replace(
        base,
        blocks=(_p("left"), *filtered, _p("right")),
        section=replace(base.section, header=(_p("band-collision"),) if mixed else ()),
    )
    text.paragraphs_of(doc)
    text.locate_paragraph(doc, "left")
    split = ops.apply_op(doc, ops.SplitParagraphOp(
        at=DocPosition("left", 2), new_block_id="tail"
    )).doc
    assert text._para_index_cache.get(split).paragraphs is None
    return split


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("candidates", [1, 2, 3, 4])
@pytest.mark.parametrize("exhausted", [False, True])
def test_navigation_ordinal_short_filtered_no_materialization(
    direction: int, candidates: int, exhausted: bool, monkeypatch: Any
) -> None:
    if exhausted:
        hidden = tuple(_p(f"hidden-{i}", hidden=True) for i in range(candidates))
        blocks = (_p("left"), *hidden) if direction == 1 else (*hidden, _p("left"))
        parent = replace(doc_of("base"), blocks=blocks)
        text.paragraphs_of(parent)
        text.locate_paragraph(parent, "left")
        doc = ops.apply_op(parent, ops.SplitParagraphOp(
            at=DocPosition("left", 2), new_block_id="tail"
        )).doc
        start, target = ("tail" if direction == 1 else "left"), None
    else:
        doc = _filtered_split(candidates - 1)
        start, target = ("tail", "right") if direction == 1 else ("right", "tail")

    def reject(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("short navigation must not flatten the index")

    monkeypatch.setattr(selection_controller, "paragraphs_of", reject)
    monkeypatch.setattr(text, "_build_para_index", reject)
    monkeypatch.setattr(text, "_materialize_para_index", reject)
    result = _controller(doc)._adjacent_body_paragraph(start, direction)
    assert result is _expected_result(doc, start, direction)
    assert (result.id if result is not None else None) == target
    assert text._para_index_cache.get(doc).paragraphs is None


@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("hidden_count", [5, 9])
def test_navigation_ordinal_long_filtered_fallback_once(
    direction: int, hidden_count: int, monkeypatch: Any
) -> None:
    doc = _filtered_split(hidden_count, mixed=True)
    start, target = ("tail", "right") if direction == 1 else ("right", "tail")
    expected = _expected_result(doc, start, direction)
    calls = {"fallback": 0, "ordinal": 0}
    original_fallback = selection_controller.paragraphs_of
    original_ordinal = selection_controller.paragraph_at_ordinal

    def fallback(snapshot: Any) -> Any:
        assert snapshot is doc
        calls["fallback"] += 1
        return original_fallback(snapshot)

    def ordinal(snapshot: Any, index: int) -> Any:
        calls["ordinal"] += 1
        return original_ordinal(snapshot, index)

    monkeypatch.setattr(selection_controller, "paragraphs_of", fallback)
    monkeypatch.setattr(selection_controller, "paragraph_at_ordinal", ordinal)
    result = _controller(doc)._adjacent_body_paragraph(start, direction)
    assert result is expected
    assert result is not None and result.id == target
    assert calls == {"fallback": 1, "ordinal": 4}
    assert text._para_index_cache.get(doc).paragraphs is not None


def test_navigation_ordinal_bounds_and_duplicate_snapshot() -> None:
    doc = _fixture()
    before = list(_walk(doc.blocks))
    for band in BAND_CONTAINERS:
        before.extend(_walk(getattr(doc.section, band_attr(band)) or ()))
    before.extend(doc.footnotes["f"])
    before.extend(doc.endnotes["e"])
    text.paragraphs_of(doc)
    text.locate_paragraph(doc, "start")
    split = ops.apply_op(doc, ops.SplitParagraphOp(
        at=DocPosition("start", 2), new_block_id="tail"
    )).doc
    after = [split.blocks[0], split.blocks[1], *before[1:]]
    for snapshot, expected in ((split, after), (doc, before)):
        assert text.paragraph_count(snapshot) == len(expected)
        assert sum(p.id == "dup" for p in expected) == 2
        for i, p in enumerate(expected):
            assert text.paragraph_at_ordinal(snapshot, i) is p
        for i in (-1, -len(expected), len(expected), len(expected) + 1):
            with pytest.raises(IndexError):
                text.paragraph_at_ordinal(snapshot, i)
    assert text.block_index_of(split, "dup") == next(
        i for i, p in enumerate(after) if p.id == "dup"
    )


def test_navigation_ordinal_keyboard_after_split(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of("alpha", "bravo", "charlie"))
    editor.window.show()
    start = DocPosition("p0", 2)
    editor.set_selection(DocSelection(anchor=start, focus=start))
    editor.view.setFocus()
    qapp.processEvents()
    original = editor.runtime.doc
    text.paragraphs_of(original)
    text.locate_paragraph(original, "p0")
    QTest.keyClick(editor.view, Qt.Key.Key_Return)
    tail = editor.runtime.selection.focus.block_id
    assert tail != "p0"
    QTest.keyClick(editor.view, Qt.Key.Key_Left)
    assert editor.runtime.selection.focus == DocPosition("p0", 2)
    QTest.keyClick(editor.view, Qt.Key.Key_Right)
    assert editor.runtime.selection.focus == DocPosition(tail, 0)
