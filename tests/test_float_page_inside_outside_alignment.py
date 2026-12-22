# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Page-relative floating table alignment on alternating page sides."""

from dataclasses import replace

import pytest
from test_docx_floating_table_layout import _doc, _p, _table, _table_block

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import SectionBreak, SectionPatch, TableFloat


@pytest.mark.parametrize("page_number", [1, 2])
@pytest.mark.parametrize("alignment", ["inside", "outside"])
@pytest.mark.parametrize("frame", ["page", "margin", "text"])
@pytest.mark.parametrize("number_start", [None, 2])
def test_float_page_inside_outside_alignment(
    page_number: int, alignment: str, frame: str, number_start: int | None
) -> None:
    def placement(spec: str, engine=None):
        anchor = TableFloat(
            horz_anchor=frame,
            vert_anchor="text",
            left_align=spec,
            left_offset_px=123,
        )
        prefix = [_p("first", 0)]
        if page_number == 2:
            second = _p("second", 1)
            prefix.append(replace(second, style=replace(second.style, page_break_before=True)))
        doc = _doc([*prefix, _table("table", anchor)])
        doc = replace(doc, section=replace(doc.section, page_number_start=number_start))
        tree = (engine or create_layout_engine()).layout(doc)
        page, block = _table_block(tree)
        assert tree.pages.index(page) == page_number - 1
        return doc, block.x

    displayed_number = (number_start or 1) + page_number - 1
    edge = "left" if (alignment == "inside") == (displayed_number % 2 == 1) else "right"
    _, expected = placement(edge)
    engine = create_layout_engine()
    doc, actual = placement(alignment, engine)
    assert actual == pytest.approx(expected)
    assert _table_block(engine.layout(doc))[1].x == pytest.approx(expected)


def test_float_alignment_page_restart_change_matches_fresh() -> None:
    anchor = TableFloat(horz_anchor="page", vert_anchor="text", left_align="inside")
    doc = _doc([_p("first", 0), _table("table", anchor)])
    restarted = replace(doc, section=replace(doc.section, page_number_start=2))
    engine = create_layout_engine()
    original_x = _table_block(engine.layout(doc))[1].x
    updated_x = _table_block(engine.layout(restarted))[1].x
    assert updated_x == pytest.approx(_table_block(create_layout_engine().layout(restarted))[1].x)
    assert updated_x != pytest.approx(original_x)
    assert _table_block(engine.layout(doc))[1].x == pytest.approx(original_x)


def test_float_alignment_section_boundary_reflow_matches_fresh() -> None:
    anchor = TableFloat(horz_anchor="page", vert_anchor="text", left_align="inside")
    first = _p("first", 0)
    boundary = _p("boundary", 1)
    boundary = replace(
        boundary,
        style=replace(
            boundary.style,
            section_break=SectionBreak(type="nextPage", props=SectionPatch(page_number_start=4)),
        ),
    )
    extra = _p("extra", 2)
    table = _table("table", anchor)
    original = _doc([first, boundary, extra, table])
    moved = replace(
        original,
        blocks=(
            first,
            replace(boundary, style=replace(boundary.style, page_break_before=True)),
            extra,
            table,
        ),
    )
    engine = create_layout_engine()
    placements = []
    for document in (original, moved, original):
        reused = engine.layout(document)
        fresh = create_layout_engine().layout(document)
        reused_page, reused_table = _table_block(reused)
        fresh_page, fresh_table = _table_block(fresh)
        assert [page.number for page in reused.pages] == [page.number for page in fresh.pages]
        assert reused.pages.index(reused_page) == fresh.pages.index(fresh_page)
        assert reused_table.x == pytest.approx(fresh_table.x)
        placements.append((reused.pages.index(reused_page), reused_table.x))
    assert placements[0] == placements[2]
    assert placements[0][0] != placements[1][0]
    assert placements[0][1] != pytest.approx(placements[1][1])
