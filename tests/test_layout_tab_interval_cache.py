# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Changing document tab spacing invalidates reusable layout measurements."""

from dataclasses import replace

import pytest
from test_layout_default_tab_stop import tabbed_doc

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import TableBlock, TableCell, TableRow


@pytest.mark.parametrize("location", ["body", "table", "header"])
def test_tab_interval_change_invalidates_layout_caches(location: str) -> None:
    doc = tabbed_doc(48.0)
    paragraph = doc.blocks[0]
    if location == "table":
        table = TableBlock(
            id="table",
            revision=0,
            rows=(TableRow(cells=(TableCell(id="cell", blocks=(paragraph,)),)),),
        )
        doc = replace(doc, blocks=(table,))
    elif location == "header":
        doc = replace(doc, section=replace(doc.section, header=(paragraph,)), blocks=())

    changed = replace(doc, default_tab_stop_px=96.0)
    engine = create_layout_engine()
    old = engine.layout(doc)
    expected = create_layout_engine().layout(changed)
    assert old.pages != expected.pages
    assert engine.layout(changed).pages == expected.pages


def test_tab_interval_fallback_matches_default_on_reuse() -> None:
    doc = tabbed_doc(96.0)
    changed = replace(doc, default_tab_stop_px=None)
    engine = create_layout_engine()
    engine.layout(doc)
    assert engine.layout(changed).pages == create_layout_engine().layout(changed).pages
