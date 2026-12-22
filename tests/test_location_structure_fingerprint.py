# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A location-cache fingerprint must preserve the structure it indexes."""

from dataclasses import replace

import pytest
from e2e_helpers import doc_of

from solidwriting.model import text
from solidwriting.model.document import ImageBlock, TableBlock, TableRow
from solidwriting.model.sample_doc import cell


def test_location_fingerprint_preserves_table_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(text, "_loc_index_store", None)
    first, second = cell("first"), cell("second")
    table = TableBlock(
        id="table", revision=0, rows=(TableRow(cells=(first,)), TableRow(cells=(second,)))
    )
    original = replace(doc_of("body"), blocks=(table,))
    moved = replace(original, blocks=(replace(table, rows=(TableRow(cells=(first, second)),)),))
    block_id = second.blocks[0].id

    assert text.locate_paragraph(original, block_id) == text.CellLocation(
        where="body", bi=0, ri=1, ci=0, pi=0
    )
    assert text.locate_paragraph(moved, block_id) == text.CellLocation(
        where="body", bi=0, ri=0, ci=1, pi=0
    )


@pytest.mark.parametrize("in_cell", [False, True])
def test_location_fingerprint_distinguishes_block_kinds(
    monkeypatch: pytest.MonkeyPatch, in_cell: bool
) -> None:
    monkeypatch.setattr(text, "_loc_index_store", None)
    paragraph = doc_of("text").blocks[0]
    image = ImageBlock(
        id=paragraph.id, revision=0, src="", width_px=10, height_px=10, align="left"
    )
    base = doc_of("body")
    if in_cell:
        first = replace(cell("first"), blocks=(paragraph,))
        second = replace(first, blocks=(image,))
        table = TableBlock(id="table", revision=0, rows=(TableRow(cells=(first,)),))
        original = replace(base, blocks=(table,))
        changed = replace(base, blocks=(replace(table, rows=(TableRow(cells=(second,)),)),))
    else:
        original = replace(base, blocks=(paragraph,))
        changed = replace(base, blocks=(image,))

    assert text.locate_paragraph(original, paragraph.id) is not None
    assert text.locate_paragraph(changed, paragraph.id) is None
