# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Collapsed hidden text must not consume trailing-space caret width."""

from dataclasses import replace
from pathlib import Path

import pytest
from test_input_caret_skip import CHAR, SECTION, para, probe

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import caret_rect, caret_rect_for_lines
from solidwriting.layout.page_store import PageStore, page_fingerprint, write_page_store
from solidwriting.model.document import Document, Run
from solidwriting.model.position import DocPosition


def test_hidden_tail_caret_skips_only_invisible_offsets() -> None:
    runs = (
        Run(text="ab", style=CHAR),
        Run(text="😀", style=replace(CHAR, hidden=True)),
        Run(text=" ", style=CHAR),
        Run(text="z", style=replace(CHAR, hidden=True)),
    )
    p = probe(runs)
    assert p.x(2) == pytest.approx(p.x(3))  # surrogate half, still hidden
    assert p.x(2) == pytest.approx(p.x(4))
    assert p.x(5) > p.x(4)  # the visible space must still move the caret
    assert p.x(6) == pytest.approx(p.x(5))


def test_caret_hidden_suffix_roundtrips_page_store(tmp_path: Path) -> None:
    runs = (Run(text="ab", style=CHAR), Run(text="hidden", style=replace(CHAR, hidden=True)))
    doc = Document(section=SECTION, blocks=(para(runs),))
    tree = create_layout_engine().layout(doc)
    pb = tree.pages[0].blocks[0]
    assert pb.hidden_ranges == ((2, 8),)
    preview = caret_rect_for_lines(
        DocPosition("p0", 8), page_index=0, origin_x=pb.x, origin_y=pb.y,
        lines=pb.lines, text_len=pb.text_len, hidden_ranges=pb.hidden_ranges,
    )
    assert preview == caret_rect(tree, DocPosition("p0", 2))
    path = tmp_path / "pages.bin"
    fingerprint = page_fingerprint(doc, environment="hidden-tail-test")
    write_page_store(path, fingerprint, tree.pages)
    store = PageStore.open(path, fingerprint)
    assert store is not None
    try:
        page = store.page(0)
        assert page is not None
        restored = replace(tree, pages=(page,))
        assert caret_rect(restored, DocPosition("p0", 8)) == caret_rect(
            restored, DocPosition("p0", 2)
        )
    finally:
        store.close()
