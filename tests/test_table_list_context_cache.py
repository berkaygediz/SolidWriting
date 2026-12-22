# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table measurements must follow list context outside table revisions."""

from copy import deepcopy
from dataclasses import replace

import pytest
from test_engine import cell_markers, doc_of, list_cell, para, table

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.page_cache import install_engine_cache
from solidwriting.model.document import ParaListRef
from solidwriting.model.lists import default_list_definition


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("mode", [None, "autofitContents", "autofitWindow"])
def test_table_cache_tracks_cell_list_context(nested: bool, mode: str | None) -> None:
    inner = replace(table(((list_cell("x " * 110),),)), width_mode=mode)
    if nested:
        from solidwriting.model.document import TableCell

        outer = table(((TableCell(id="outer-cell", blocks=(inner,)),),))
    else:
        outer = inner
    definition = default_list_definition("decimal")
    level = definition.levels[0]
    original = replace(doc_of(outer), lists={"numbers": definition})
    altered_definition = replace(
        definition, levels=(replace(level, indent_left_px=200), *definition.levels[1:])
    )
    changed = replace(original, lists={"numbers": altered_definition})
    engine = create_layout_engine()
    before = engine.layout(original)
    expected = create_layout_engine().layout(changed)
    assert before != expected
    assert engine.layout(changed) == expected
    assert engine.layout(original) == create_layout_engine().layout(original)


def test_table_cache_tracks_preceding_numbering() -> None:
    item = table(((list_cell("word " * 50),),))
    prefix = tuple(
        para(f"item {i}", {"list": ParaListRef(list_id="numbers", level=0)})
        for i in range(9)
    )
    definition = default_list_definition("decimal")
    original = replace(doc_of(*prefix[:8], item), lists={"numbers": definition})
    changed = replace(original, blocks=(*prefix, item))
    engine = create_layout_engine()
    before = engine.layout(original)
    expected = create_layout_engine().layout(changed)
    assert cell_markers(before, item.id) == ["9."]
    assert cell_markers(expected, item.id) == ["10."]
    assert engine.layout(changed) == expected
    assert engine.layout(original) == create_layout_engine().layout(original)


def test_table_cache_preserves_unrelated_context() -> None:
    item = table(((list_cell("item"),),))
    definition = default_list_definition("decimal")
    doc = replace(doc_of(item), lists={"numbers": definition})
    engine = create_layout_engine()
    engine.layout(doc)
    measured = engine._table_cache[item.id][2]
    changed = replace(doc, lists={"numbers": definition, "other": definition})
    assert engine.layout(changed) == create_layout_engine().layout(changed)
    assert engine._table_cache[item.id][2] is measured


def test_table_context_after_restored_tier() -> None:
    item = table(((list_cell("x " * 110),),))
    definition = default_list_definition("decimal")
    original = replace(doc_of(item), lists={"numbers": definition})
    changed = replace(original, lists={"numbers": replace(
        definition, levels=(replace(definition.levels[0], indent_left_px=200),)
    )})
    engine = create_layout_engine()
    engine.layout(original)
    # A restored tier carries a measurement but no trusted in-memory context.
    install_engine_cache(engine, {"_table_cache": deepcopy(engine._table_cache)})
    engine.drop_flow_cache()
    assert engine.layout(changed) == create_layout_engine().layout(changed)


def test_table_context_after_cancelled_pass() -> None:
    item = table(((list_cell("x " * 110),),))
    definition = default_list_definition("decimal")
    original = replace(doc_of(item), lists={"numbers": definition})
    changed = replace(original, lists={"numbers": replace(
        definition, levels=(replace(definition.levels[0], indent_left_px=200),)
    )})
    engine = create_layout_engine()
    engine.layout(original)
    old_measure = engine._table_cache[item.id][2]
    stream = engine.layout_progressive(changed, slice_s=1e-9)
    try:
        for _ in stream:
            if engine._table_cache[item.id][2] is not old_measure:
                break
        assert engine._table_cache[item.id][2] is not old_measure
    finally:
        stream.close()
    assert engine.layout(original) == create_layout_engine().layout(original)
