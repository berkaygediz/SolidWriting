# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Structural paragraph indexes remain lazy after a safe body split."""

from dataclasses import replace

import pytest
from e2e_helpers import doc_of

from solidwriting.editor import commands, runtime
from solidwriting.model import ops, text
from solidwriting.model.document import (
    BAND_CONTAINERS,
    BookmarkRange,
    ImageBlock,
    TableBlock,
    TableRow,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.sample_doc import cell, shape
from solidwriting.model.sections import band_attr


def test_split_overlay_warm_body_uses_current_index() -> None:
    doc = doc_of("first", "second")
    first, second = doc.blocks
    text.paragraphs_of(doc)
    text.locate_paragraph(doc, first.id)
    result = ops.apply_op(
        doc, ops.SplitParagraphOp(at=DocPosition(first.id, 2), new_block_id="split-tail")
    ).doc
    index = text._para_index_cache.get(result)
    assert index is not None and index.paragraphs is None
    assert text.block_index_of(result, second.id) == 2
    assert text.locate_paragraph(result, second.id) == text.TopLocation(bi=2)
    assert text.paragraphs_of(result) == tuple(text.iter_paragraphs(result))
    assert text.paragraphs_of(doc) == tuple(text.iter_paragraphs(doc))
    assert isinstance(text._para_index_cache.get(result).by_id, dict)
    assert text.locate_paragraph(replace(result), second.id) == text.TopLocation(bi=2)


def _paragraph(name: str):
    return replace(doc_of(name).blocks[0], id=name)


def _fixture():
    inner = TableBlock(id="inner", revision=0, rows=(TableRow(cells=(
        replace(cell("x"), blocks=(_paragraph("deep"),)),
    )),))
    table = TableBlock(id="table", revision=0, rows=(TableRow(cells=(
        replace(cell("x"), blocks=(_paragraph("cell"), inner)),
    )),))
    box = shape("rect", 10, 10, "left", text=["x"])
    box = replace(box, text=replace(box.text, blocks=(_paragraph("box"),)))
    band_table = replace(table, id="band-table", rows=(TableRow(cells=(
        replace(cell("x"), blocks=(_paragraph("band-cell"),)),
    )),))
    band_box = replace(
        box, id="band-box", text=replace(box.text, blocks=(_paragraph("band-box-p"),))
    )
    base = doc_of("base")
    return replace(
        base, blocks=(_paragraph("first"), table, _paragraph("middle"), box, _paragraph("last")),
        section=replace(base.section, header=(_paragraph("header"), band_table, band_box)),
        footnotes={"f": (_paragraph("foot"),)}, endnotes={"e": (_paragraph("end"),)},
    )


def _references(doc):
    """Independent paragraph and one-level location traversals."""
    paragraphs = []
    locations = {}

    def visit(blocks, where, with_shapes=True, locate=True):
        for bi, block in enumerate(blocks):
            if block.kind == "paragraph":
                paragraphs.append(block)
                if locate:
                    location = text.TopLocation(bi=bi) if where == "body" else text.BandLocation(
                        band=where, bi=bi
                    )
                    locations.setdefault(block.id, location)
            elif block.kind == "table":
                for ri, row in enumerate(block.rows):
                    for ci, item in enumerate(row.cells):
                        if locate:
                            for pi, cb in enumerate(item.blocks):
                                if cb.kind == "paragraph":
                                    locations.setdefault(cb.id, text.CellLocation(
                                        where=where, bi=bi, ri=ri, ci=ci, pi=pi
                                    ))
                        visit(item.blocks, where, False, False)
            elif block.kind == "shape" and with_shapes and block.text is not None:
                for pi, p in enumerate(block.text.blocks):
                    paragraphs.append(p)
                    if locate:
                        locations.setdefault(p.id, text.ShapeLocation(where=where, bi=bi, pi=pi))

    visit(doc.blocks, "body")
    for band in BAND_CONTAINERS:
        visit(getattr(doc.section, band_attr(band)) or (), band)
    for notes, location_type in ((doc.footnotes, text.FootnoteLocation),
                                 (doc.endnotes, text.EndnoteLocation)):
        for note_id, ps in (notes or {}).items():
            for pi, p in enumerate(ps):
                paragraphs.append(p)
                locations.setdefault(p.id, location_type(note_id=note_id, pi=pi))
    return paragraphs, locations


def _check(doc):
    paragraphs, locations = _references(doc)
    first = {}
    for i, p in enumerate(paragraphs):
        first.setdefault(p.id, (i, p))
    for block_id in first.keys() | locations.keys() | {"absent"}:
        assert text.locate_paragraph(doc, block_id) == locations.get(block_id)
        expected = first.get(block_id)
        assert text.block_index_of(doc, block_id) == (expected[0] if expected else -1)
        assert text.block_by_id(doc, block_id) is (expected[1] if expected else None)
    assert text.paragraphs_of(doc) == tuple(paragraphs)
    idx = text._para_index_cache.get(doc)
    assert isinstance(idx.by_id, dict)
    assert idx.by_id == {key: value[0] for key, value in first.items()}


def _warm(doc):
    text.paragraphs_of(doc)
    text.locate_paragraph(doc, "absent")


def _split(doc, target, tail, hint=None):
    return ops.apply_op(doc, ops.SplitParagraphOp(
        at=DocPosition(target, 2), new_block_id=tail, at_index=hint
    )).doc


def test_split_overlay_independent_walkers_and_snapshots():
    doc = _fixture()
    _warm(doc)
    first = _split(doc, "first", "tail-a")
    second = _split(first, "middle", "tail-b")
    branch = _split(first, "tail-a", "tail-c")
    typed = ops.apply_op(second, ops.InsertTextOp(at=DocPosition("tail-b", 0), text="X")).doc
    assert text._para_index_cache.get(typed) is not None
    assert text._loc_key_cache.get(first) is None
    for snapshot in (typed, branch, first, doc, second):
        _check(snapshot)


@pytest.mark.parametrize("which", ["cold", "paragraph", "location"])
def test_split_overlay_requires_both_prewarmed_indexes(which):
    doc = _fixture()
    if which == "paragraph":
        text.paragraphs_of(doc)
    elif which == "location":
        text.locate_paragraph(doc, "first")
    result = _split(doc, "first", "tail")
    assert text._para_index_cache.get(result) is None
    assert text._loc_index_cache.get(result) is None
    _check(result)


@pytest.mark.parametrize("case", ["duplicate", "tail-paragraph", "tail-location", "nested"])
def test_split_overlay_ambiguous_target_and_tail_fallback(case):
    doc = _fixture()
    if case == "duplicate":
        doc = replace(doc, blocks=(doc.blocks[0], *doc.blocks,))
        target, tail, hint = "first", "new", 1
    elif case == "tail-paragraph":
        target, tail, hint = "first", "deep", None
    elif case == "tail-location":
        target, tail, hint = "first", "box", None
    else:
        target, tail, hint = "cell", "new", None
    _warm(doc)
    result = _split(doc, target, tail, hint)
    assert text._para_index_cache.get(result) is None
    _check(result)


def test_split_overlay_nonparagraph_ids_do_not_create_false_collisions():
    doc = _fixture()
    image = ImageBlock(id="image", revision=0, src="", width_px=10, height_px=10, align="left")
    doc = replace(doc, blocks=(image, *doc.blocks))
    _warm(doc)
    result = _split(doc, "first", "image")
    assert text._para_index_cache.get(result) is not None
    _check(result)


def test_split_overlay_bounded_depth_falls_back_without_build(monkeypatch):
    doc = _fixture()
    _warm(doc)
    snapshots = [doc]
    for i in range(text._SPLIT_OVERLAY_LIMIT):
        doc = _split(doc, "first", f"tail-{i}")
        assert text._para_index_cache.get(doc) is not None
        snapshots.append(doc)
    def reject(_doc):
        raise AssertionError("unexpected eager index build")
    with monkeypatch.context() as patch:
        patch.setattr(text, "_build_para_index", reject)
        patch.setattr(text, "_build_loc_index", reject)
        result = _split(doc, "first", "over-limit", 0)
        assert text._para_index_cache.get(result) is None
        assert text._loc_index_cache.get(result) is None
    for snapshot in (result, snapshots[0], snapshots[4], snapshots[-1]):
        _check(snapshot)


def test_split_overlay_bookmark_runtime_undo_redo_and_typing():
    doc = _fixture()
    doc = replace(doc, bookmarks={"mark": BookmarkRange(
        start=DocPosition("first", 3), end=DocPosition("first", 4)
    )})
    _warm(doc)
    rt = runtime.EditorRuntime(doc)
    rt.selection = DocSelection(DocPosition("first", 2), DocPosition("first", 2))
    rt.dispatch(commands.split_paragraph())
    split = rt.doc
    assert text._para_index_cache.get(split) is not None
    assert text._loc_index_cache.get(split) is not None
    rt.dispatch(commands.insert_text("X"))
    typed = rt.doc
    assert text._para_index_cache.get(typed) is not None
    rt.undo()
    _check(rt.doc)
    rt.redo()
    for snapshot in (rt.doc, split, typed, doc):
        _check(snapshot)


def test_split_overlay_mapping_is_read_only_and_materializes_current_dict():
    doc = _fixture()
    _warm(doc)
    result = _split(doc, "first", "tail")
    idx = text._para_index_cache.get(result)
    locations = text._loc_index_cache.get(result)
    with pytest.raises(TypeError):
        idx.by_id["first"] = 20
    with pytest.raises(TypeError):
        locations["first"] = 20
    _check(result)
    _check(doc)


def test_split_overlay_legacy_store_and_fingerprint_never_transfer_structure():
    doc = _fixture()
    _warm(doc)
    old_key = text._loc_key_cache.get(doc)
    old_store = text._loc_index_store
    result = _split(doc, "first", "tail")
    assert text._loc_key_cache.get(result) is None
    assert text._loc_index_store is old_store
    assert text._loc_key(result) != old_key
    # A fresh identity must rebuild or reuse only the correct structure, not the old store.
    fresh = replace(result)
    _check(fresh)
    _check(doc)
    _check(result)


def test_split_overlay_interleaved_materializations_and_edits():
    doc = _fixture()
    _warm(doc)
    snapshots = [doc]
    for i in range(6):
        doc = _split(doc, "first", f"tail-{i}")
        doc = ops.apply_op(doc, ops.InsertTextOp(
            at=DocPosition(f"tail-{i}", 0), text="x"
        )).doc
        snapshots.append(doc)
        if i % 2:
            _check(doc)
    for snapshot in reversed(snapshots):
        _check(snapshot)


def test_split_overlay_duplicate_target_hidden_in_nested_table_falls_back():
    doc = _fixture()
    nested = replace(doc.blocks[1], rows=(TableRow(cells=(
        replace(cell("x"), blocks=(replace(doc.blocks[1].rows[0].cells[0].blocks[1],
            rows=(TableRow(cells=(replace(cell("x"), blocks=(_paragraph("first"),)),)),)),)),
    )),))
    doc = replace(doc, blocks=(nested, doc.blocks[0], *doc.blocks[2:]))
    _warm(doc)
    result = _split(doc, "first", "tail", 1)
    assert text._para_index_cache.get(result) is None
    _check(result)


def test_split_overlay_same_id_nonparagraph_replace_never_inherits():
    doc = _fixture()
    _warm(doc)
    image = ImageBlock(id="first", revision=0, src="", width_px=10, height_px=10, align="left")
    result = text.replace_paragraph_at(doc, text.TopLocation(bi=0), image)
    assert text._para_index_cache.get(result) is None
    assert text._loc_index_cache.get(result) is None
    assert text._loc_key_cache.get(result) is None
    _check(result)


@pytest.mark.parametrize("target", ["header", "band-cell", "band-box-p", "box", "foot", "end"])
def test_split_overlay_other_stories_fall_back(target):
    doc = _fixture()
    _warm(doc)
    result = _split(doc, target, "tail")
    assert text._para_index_cache.get(result) is None
    assert text._loc_index_cache.get(result) is None
    _check(result)


def test_split_overlay_unrelated_duplicate_first_occurrence_survives():
    doc = _fixture()
    duplicate = _paragraph("duplicate")
    doc = replace(doc, blocks=(duplicate, *doc.blocks, replace(duplicate)))
    _warm(doc)
    result = _split(doc, "first", "tail")
    assert text._para_index_cache.get(result) is not None
    assert text.block_by_id(result, "duplicate") is duplicate
    _check(result)


def test_split_overlay_metadata_changes_never_inherit_by_accident():
    doc = _fixture()
    _warm(doc)
    split = _split(doc, "first", "tail")
    altered = replace(split, footnotes={"f": (_paragraph("changed-foot"),)})
    assert text._para_index_cache.get(altered) is None
    assert text._loc_index_cache.get(altered) is None
    assert text._loc_key_cache.get(altered) is None
    _check(altered)
    _check(split)
