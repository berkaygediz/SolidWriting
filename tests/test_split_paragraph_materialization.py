# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Full paragraph reads rebuild structural overlays in a single document walk."""

from dataclasses import replace

import pytest
from e2e_helpers import doc_of

from solidwriting.model import ops, text
from solidwriting.model.position import DocPosition


@pytest.mark.parametrize("depth", [1, 4, 8])
def test_split_full_paragraphs_rebuild_once_without_overlay_materialization(
    depth: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = doc_of("alpha", "duplicate", "other")
    duplicate = replace(original.blocks[1], runs=original.blocks[2].runs)
    original = replace(original, blocks=(*original.blocks, duplicate))
    text.paragraphs_of(original)
    text.locate_paragraph(original, "p0")
    doc = original
    for i in range(depth):
        doc = ops.apply_op(doc, ops.SplitParagraphOp(
            at=DocPosition("p0", 1), new_block_id=f"tail-{i}", at_index=0
        )).doc
    edited = ops.apply_op(doc, ops.InsertTextOp(at=DocPosition("tail-0", 0), text="x")).doc
    expected = tuple(text.iter_paragraphs(edited))
    previous = text._para_index_cache.get(edited)
    assert previous is not None and previous.split_depth == depth
    builder = text._build_para_index
    calls = []

    def build_once(candidate):
        calls.append(candidate)
        return builder(candidate)

    def no_overlay_materialization(_index):
        raise AssertionError("structural overlay must not be flattened per key")

    monkeypatch.setattr(text, "_build_para_index", build_once)
    monkeypatch.setattr(text, "_materialize_para_index", no_overlay_materialization)
    actual = text.paragraphs_of(edited)
    assert len(calls) == 1 and calls[0] is edited
    assert len(actual) == len(expected)
    assert all(a is b for a, b in zip(actual, expected, strict=True))
    assert text.block_by_id(edited, "p1") is expected[depth + 1]
    assert text.block_index_of(edited, "p1") == depth + 1
    assert text.block_by_id(original, "p0") is original.blocks[0]
    assert text.paragraphs_of(original) == tuple(text.iter_paragraphs(original))


def test_same_id_full_paragraphs_keeps_existing_materialization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = doc_of("alpha", "beta")
    text.paragraphs_of(doc)
    edited = ops.apply_op(doc, ops.InsertTextOp(at=DocPosition("p0", 0), text="x")).doc
    assert text._para_index_cache.get(edited) is not None

    def no_build(_doc):
        raise AssertionError("same-id edits keep the existing materialization path")

    monkeypatch.setattr(text, "_build_para_index", no_build)
    assert text.paragraphs_of(edited) == tuple(text.iter_paragraphs(edited))
